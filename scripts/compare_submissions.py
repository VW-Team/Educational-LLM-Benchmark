# -*- coding: utf-8 -*-
"""合并/对比任意数量的评测提交文件（可包含其他小组/其他模型的 Predictions_*.json）。

用法:
  # 扫描目录中所有 Predictions_*.json
  python scripts/compare_submissions.py --dirs output other_outputs --out-dir 分析汇报/other_compare
  # 显式指定文件
  python scripts/compare_submissions.py --files output/Predictions_qwen4-max_run-01.json other/xxx.json
"""
import argparse
import csv
import json
import os
from collections import Counter, defaultdict

from common import ROOT, QUESTION_TYPES, load_split


def load_submission(path):
    doc = json.load(open(path, encoding="utf-8"))
    return doc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dirs", nargs="*", default=None)
    ap.add_argument("--files", nargs="*", default=None)
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "分析汇报", "other_compare"))
    ap.add_argument("--split", default="test", choices=["dev", "test"])
    args = ap.parse_args()

    paths = []
    for f in (args.files or []):
        if os.path.exists(f):
            paths.append(f)
    for d in (args.dirs or []):
        if not os.path.isdir(d):
            print("跳过不存在目录:", d)
            continue
        for name in sorted(os.listdir(d)):
            if name.startswith("Predictions_") and name.endswith(".json"):
                paths.append(os.path.join(d, name))
    # 去重（按绝对路径）
    seen = set()
    paths = [p for p in paths if not (os.path.abspath(p) in seen or seen.add(os.path.abspath(p)))]
    if not paths:
        raise SystemExit("没有找到提交文件（Predictions_*.json）。")

    mt5, keys, meta = load_split(args.split)
    expected_ids = [x["id"] for x in mt5]
    qtype = {x["id"]: x["question_type"] for x in mt5}
    expected_set = set(expected_ids)

    entries = []
    warnings = []
    for p in paths:
        try:
            doc = load_submission(p)
        except Exception as e:
            warnings.append(f"{os.path.basename(p)}: 读取失败 {e}")
            continue
        preds = doc.get("predictions")
        if not isinstance(preds, list):
            warnings.append(f"{os.path.basename(p)}: 缺少 predictions 列表")
            continue
        label = str(doc.get("model_id") or doc.get("model_version") or os.path.basename(p))
        if doc.get("run_id"):
            label = f"{label} [{doc.get('run_id')}]"
        # 若重名，加上文件名区分
        if any(e["label"] == label for e in entries):
            label = f"{label} ({os.path.basename(p)})"
        id_counts = Counter(x.get("id") for x in preds)
        dups = [k for k, v in id_counts.items() if v > 1]
        ids_in_file = set(id_counts)
        missing = expected_set - ids_in_file
        extra = ids_in_file - expected_set
        if dups:
            warnings.append(f"{label}: {len(dups)} 个重复 id")
        if missing:
            warnings.append(f"{label}: 缺少 {len(missing)} 个应测 id（不完整）")
        if extra:
            warnings.append(f"{label}: 多出 {len(extra)} 个 id")
        if doc.get("split") and doc.get("split") != args.split:
            warnings.append(f"{label}: split={doc.get('split')} 与请求 {args.split} 不一致")

        # 同 id 取最后一条
        by_id = {x.get("id"): x for x in preds if x.get("id") is not None}
        recs = []
        for qid in expected_ids:
            r = by_id.get(qid)
            if r is None:
                recs.append({"id": qid, "score": None, "loss_reason": "not_attempted", "prediction": None})
            else:
                recs.append({
                    "id": qid,
                    "score": r.get("score") if r.get("score") in (0, 1, None) else None,
                    "loss_reason": r.get("loss_reason"),
                    "prediction": r.get("prediction"),
                })
        entries.append({
            "path": p, "label": label, "doc": doc, "recs": recs,
            "complete_ids": len(missing) == 0 and len(dups) == 0 and len(extra) == 0,
        })

    if not entries:
        raise SystemExit("没有可用的提交文件。")

    # 共同有效样本（所有被比较模型都有效）
    score_maps = [{r["id"]: r["score"] for r in e["recs"]} for e in entries]
    common_ids = [i for i in expected_ids if all(sm.get(i) in (0, 1) for sm in score_maps)]
    common_n = len(common_ids)

    # 逐模型指标
    results = []
    for e, sm in zip(entries, score_maps):
        def stats(subset):
            vals = [sm.get(i) for i in subset]
            valid = [v for v in vals if v in (0, 1)]
            correct = sum(1 for v in valid if v == 1)
            return len(subset), len(valid), correct, (correct / len(valid) if valid else None)

        exp, val, cor, acc = stats(expected_ids)
        anomalies = exp - val
        by_type = {}
        for t in QUESTION_TYPES:
            sub = [i for i in expected_ids if qtype[i] == t]
            se, sv, sc, sa = stats(sub)
            by_type[t] = {"expected": se, "valid": sv, "correct": sc, "anomalies": se - sv, "accuracy": sa}
        accs = [by_type[t]["accuracy"] for t in QUESTION_TYPES]
        macro = sum(accs) / 3 if all(a is not None for a in accs) else None
        _, cval, ccor, cacc = stats(common_ids)

        by_stage = defaultdict(lambda: [0, 0, 0])
        by_subject = defaultdict(lambda: [0, 0, 0])
        anom_reason = Counter()
        for r in e["recs"]:
            qid = r["id"]; m = meta.get(qid, {})
            st = m.get("school_stage") or "未知"; subj = m.get("subject") or "未知"
            for bucket in (by_stage[st], by_subject[subj]):
                bucket[0] += 1
                if r["score"] in (0, 1):
                    bucket[1] += 1
                    if r["score"] == 1:
                        bucket[2] += 1
            if r["score"] is None:
                anom_reason[r["loss_reason"] or "unknown"] += 1

        results.append({
            "label": e["label"],
            "file": os.path.basename(e["path"]),
            "complete_ids": e["complete_ids"],
            "expected": exp, "valid": val, "correct": cor, "anomalies": anomalies,
            "coverage": val / exp if exp else None,
            "anomaly_rate": anomalies / exp if exp else None,
            "accuracy": acc,
            "macro_by_type": macro,
            "by_type": by_type,
            "common_n": common_n,
            "common_valid": cval,
            "common_correct": ccor,
            "common_accuracy": cacc,
            "common_missing": exp - cval,
            "anomaly_by_reason": dict(anom_reason),
            "by_stage": {k: {"expected": v[0], "valid": v[1], "correct": v[2],
                             "accuracy": v[2] / v[1] if v[1] else None} for k, v in sorted(by_stage.items())},
            "by_subject": {k: {"expected": v[0], "valid": v[1], "correct": v[2],
                               "accuracy": v[2] / v[1] if v[1] else None} for k, v in sorted(by_subject.items())},
        })

    os.makedirs(args.out_dir, exist_ok=True)
    out_json = os.path.join(args.out_dir, f"comparison_{args.split}.json")
    json.dump({"split": args.split, "common_n": common_n, "models": results, "warnings": warnings},
              open(out_json, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    csv_path = os.path.join(args.out_dir, f"comparison_{args.split}.csv")
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["模型", "文件", "应测", "有效", "覆盖率", "异常数", "异常率", "总体准确率", "题型宏平均",
                    "单选", "多选", "填空", "共同样本量", "共同样本准确率", "共同样本缺失数", "id完整"])
        for r in results:
            w.writerow([r["label"], r["file"], r["expected"], r["valid"],
                        round(r["coverage"], 6) if r["coverage"] is not None else None,
                        r["anomalies"], round(r["anomaly_rate"], 6) if r["anomaly_rate"] is not None else None,
                        round(r["accuracy"], 6) if r["accuracy"] is not None else None,
                        round(r["macro_by_type"], 6) if r["macro_by_type"] is not None else None,
                        round(r["by_type"]["single_choice"]["accuracy"], 6) if r["by_type"]["single_choice"]["accuracy"] is not None else None,
                        round(r["by_type"]["multiple_choice"]["accuracy"], 6) if r["by_type"]["multiple_choice"]["accuracy"] is not None else None,
                        round(r["by_type"]["fill_blank"]["accuracy"], 6) if r["by_type"]["fill_blank"]["accuracy"] is not None else None,
                        r["common_n"], round(r["common_accuracy"], 6) if r["common_accuracy"] is not None else None,
                        r["common_missing"], r["complete_ids"]])

    lines = [f"# 多组提交文件对比（{args.split}，共同有效样本 {common_n} 题）\n",
             "| 模型 | id完整 | 有效/应测 | 覆盖率 | 总体准确率 | 题型宏平均 | 单选 | 多选 | 填空 | 共同样本准确率 | 共同样本缺失 |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    def fp(x):
        return "-" if x is None else f"{x*100:.2f}%"
    for r in results:
        lines.append(f"| {r['label']} | {'是' if r['complete_ids'] else '否'} | {r['valid']}/{r['expected']} | "
                     f"{fp(r['coverage'])} | {fp(r['accuracy'])} | {fp(r['macro_by_type'])} | "
                     f"{fp(r['by_type']['single_choice']['accuracy'])} | {fp(r['by_type']['multiple_choice']['accuracy'])} | "
                     f"{fp(r['by_type']['fill_blank']['accuracy'])} | {fp(r['common_accuracy'])} | {r['common_missing']} |")
    if warnings:
        lines.append("\n## 警告\n")
        lines += [f"- {w}" for w in warnings]
    md_path = os.path.join(args.out_dir, f"comparison_{args.split}.md")
    open(md_path, "w", encoding="utf-8").write("\n".join(lines) + "\n")

    print("\n".join(lines[:2 + len(results)]))
    print("\n输出文件:")
    print(" ", md_path)
    print(" ", csv_path)
    print(" ", out_json)
    if warnings:
        print("\n警告:")
        for w in warnings:
            print(" -", w)


if __name__ == "__main__":
    main()
