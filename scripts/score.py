# -*- coding: utf-8 -*-
"""对原始推理结果评分，生成符合《文字题库模型评测要求》的提交 JSON。

用法:
  python scripts/score.py --model qwen38-flash --split dev --run-id run-01
  python scripts/score.py --model qwen38-flash --split test --run-id run-01
"""
import argparse
import json
import os
from collections import Counter, defaultdict

from common import (
    ANOMALY_REASONS,
    QUESTION_TYPES,
    ROOT,
    evaluate_record,
    load_json,
    load_jsonl,
    load_split,
)


def select_final_records(rows):
    """每题选一条最终记录：优先最后一次成功，其次最后一次失败。"""
    ok_by_id = {}
    fail_by_id = {}
    attempted_ids = set()
    for r in rows:
        qid = r.get("id")
        if qid is None:
            continue
        attempted_ids.add(qid)
        if r.get("ok"):
            ok_by_id[qid] = r
        elif qid not in ok_by_id:
            fail_by_id[qid] = r
    final = {}
    for qid in attempted_ids:
        if qid in ok_by_id:
            final[qid] = ok_by_id[qid]
        elif qid in fail_by_id:
            final[qid] = fail_by_id[qid]
    return final, attempted_ids


def make_summary(eval_rows, mt5_items, meta_map, attempted_ids):
    """eval_rows: list of {id, prediction, score, loss_reason, _status} 按应测顺序。"""
    total = len(mt5_items)

    def blank_counts():
        return {
            "expected": 0,
            "attempted": 0,
            "valid": 0,
            "correct": 0,
            "incorrect": 0,
            "anomalies": 0,
        }

    by_type = {t: blank_counts() for t in QUESTION_TYPES}
    by_type_anom = {t: Counter() for t in QUESTION_TYPES}
    by_stage = defaultdict(blank_counts)
    by_subject = defaultdict(blank_counts)
    anomaly_by_reason = Counter()

    total_attempted = 0
    total_valid = 0
    total_correct = 0
    total_incorrect = 0
    total_anomalies = 0

    for item, row in zip(mt5_items, eval_rows):
        qid = item["id"]
        qtype = item["question_type"]
        meta = meta_map.get(qid, {})
        stage = meta.get("school_stage") or "未知"
        subject = meta.get("subject") or "未知"

        attempted = qid in attempted_ids
        valid = row["_status"] == "valid"
        correct = row.get("score") == 1
        incorrect = valid and not correct
        anomaly = not valid

        bt = by_type.setdefault(qtype, blank_counts())
        bt["expected"] += 1
        if attempted:
            bt["attempted"] += 1
            total_attempted += 1
        if valid:
            bt["valid"] += 1
            total_valid += 1
        if correct:
            bt["correct"] += 1
            total_correct += 1
        if incorrect:
            bt["incorrect"] += 1
            total_incorrect += 1
        if anomaly:
            bt["anomalies"] += 1
            total_anomalies += 1
            reason = row["loss_reason"]
            anomaly_by_reason[reason] += 1
            by_type_anom[qtype][reason] += 1

        for bucket in (by_stage[stage], by_subject[subject]):
            bucket["expected"] += 1
            if attempted:
                bucket["attempted"] += 1
            if valid:
                bucket["valid"] += 1
            if correct:
                bucket["correct"] += 1
            if incorrect:
                bucket["incorrect"] += 1
            if anomaly:
                bucket["anomalies"] += 1

    def finalize_counts(c):
        c = dict(c)
        c["coverage"] = round(c["valid"] / c["expected"], 6) if c["expected"] else None
        c["anomaly_rate"] = round(c["anomalies"] / c["expected"], 6) if c["expected"] else None
        c["accuracy"] = round(c["correct"] / c["valid"], 6) if c["valid"] else None
        return c

    by_type_out = {}
    for t in QUESTION_TYPES:
        out = finalize_counts(by_type.get(t, blank_counts()))
        out["anomaly_by_reason"] = {r: by_type_anom[t].get(r, 0) for r in ANOMALY_REASONS}
        by_type_out[t] = out

    type_accs = [by_type_out[t]["accuracy"] for t in QUESTION_TYPES if t in by_type_out]
    # 只要某题型没有有效作答，该轮宏平均按规则填 null
    if any(a is None for a in type_accs) or not type_accs:
        macro = None
    else:
        macro = round(sum(type_accs) / len(type_accs), 6)

    summary = {
        "expected": total,
        "attempted": total_attempted,
        "valid": total_valid,
        "correct": total_correct,
        "incorrect": total_incorrect,
        "anomalies": total_anomalies,
        "coverage": round(total_valid / total, 6) if total else None,
        "anomaly_rate": round(total_anomalies / total, 6) if total else None,
        "accuracy": round(total_correct / total_valid, 6) if total_valid else None,
        "macro_by_type": macro,
        "by_type": by_type_out,
        "anomaly_by_reason": {r: anomaly_by_reason.get(r, 0) for r in ANOMALY_REASONS},
        "by_stage": {k: finalize_counts(v) for k, v in sorted(by_stage.items())},
        "by_subject": {k: finalize_counts(v) for k, v in sorted(by_subject.items())},
    }
    return summary, total_attempted


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, help="configs/models.json 中的 slug")
    ap.add_argument("--split", default="test", choices=["dev", "test"])
    ap.add_argument("--run-id", default="run-01")
    ap.add_argument("--config", default=os.path.join(ROOT, "configs", "models.json"))
    ap.add_argument("--runs-dir", default=os.path.join(ROOT, "runs"))
    ap.add_argument("--output-dir", default=os.path.join(ROOT, "output"))
    args = ap.parse_args()

    cfg = load_json(args.config)
    model_cfg = next((m for m in cfg["models"] if m["slug"] == args.model), None)
    if model_cfg is None:
        raise SystemExit(f"未在配置中找到模型 slug: {args.model}")

    mt5_items, key_map, meta_map = load_split(args.split)
    raw_path = os.path.join(args.runs_dir, args.model, f"{args.split}.jsonl")
    rows = load_jsonl(raw_path)
    final_raw, attempted_ids = select_final_records(rows)

    eval_rows = []
    model_returned_counter = Counter()
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    for item in mt5_items:
        qid = item["id"]
        raw = final_raw.get(qid)
        if raw is not None:
            ret = raw.get("model_returned")
            if ret:
                model_returned_counter[ret] += 1
            u = raw.get("usage") or {}
            for k in usage:
                if isinstance(u.get(k), (int, float)):
                    usage[k] += int(u[k])
        row = evaluate_record(
            record=None,
            mt5_item=item,
            key_item=key_map[qid],
            meta_item=meta_map.get(qid, {}),
            raw_record=raw,
        )
        eval_rows.append(row)

    summary, _ = make_summary(eval_rows, mt5_items, meta_map, attempted_ids)

    model_version = (
        model_returned_counter.most_common(1)[0][0]
        if model_returned_counter
        else model_cfg.get("model_id")
    )

    out_doc = {
        "model_id": model_cfg.get("model_id", args.model),
        "model_version": model_version,
        "run_id": args.run_id,
        "split": args.split,
        "config": {
            "prompt_version": cfg.get("prompt_version", "mt5-prompt-v1"),
            "decoding": "temperature=0" if model_cfg.get("temperature", 0) == 0 else str(model_cfg.get("temperature")),
            "temperature": model_cfg.get("temperature", 0),
            "provider": model_cfg.get("provider"),
            "model_id": model_cfg.get("model_id"),
            "extra_body": model_cfg.get("extra_body", {}),
            "max_tokens": model_cfg.get("max_tokens"),
        },
        "summary": summary,
        "predictions": [
            {
                "id": r["id"],
                "prediction": r["prediction"],
                "score": r["score"],
                "loss_reason": r["loss_reason"],
            }
            for r in eval_rows
        ],
    }

    os.makedirs(args.output_dir, exist_ok=True)
    out_name = f"Predictions_{args.model}_{args.run_id}.json" if args.split == "test" else f"DevSummary_{args.model}_{args.run_id}.json"
    out_path = os.path.join(args.output_dir, out_name)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out_doc, f, ensure_ascii=False, indent=2)

    # 费用估算（按 config 里的参考单价，单位：元/百万 token）
    prices = model_cfg.get("prices_cny_per_m") or {}
    cost = None
    if prices:
        pin = prices.get("input")
        pout = prices.get("output")
        if pin is not None and pout is not None:
            cost = usage["prompt_tokens"] / 1e6 * pin + usage["completion_tokens"] / 1e6 * pout

    print(f"[{args.model}] split={args.split} 输出文件: {out_path}")
    print(f"应测 {summary['expected']} | 已尝试 {summary['attempted']} | 有效 {summary['valid']} | "
          f"正确 {summary['correct']} | 异常 {summary['anomalies']}")
    print(f"覆盖率 {summary['coverage']} | 异常率 {summary['anomaly_rate']} | "
          f"总体准确率 {summary['accuracy']} | 题型宏平均 {summary['macro_by_type']}")
    for t in QUESTION_TYPES:
        bt = summary["by_type"][t]
        print(f"  - {t:16s} expected={bt['expected']:5d} valid={bt['valid']:5d} "
              f"correct={bt['correct']:5d} acc={bt['accuracy']} anomalies={bt['anomalies']}")
    print("异常原因:", {k: v for k, v in summary["anomaly_by_reason"].items() if v})
    print(f"token 用量: {usage}")
    if cost is not None:
        print(f"预估费用(按配置单价): 约 ¥{cost:.2f}")


if __name__ == "__main__":
    main()
