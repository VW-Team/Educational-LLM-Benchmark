"""从盲测输入、原始输出和逐题得分复算汇总。无须评分键或模型。"""

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path


ANOMALIES = {"missing_prediction", "not_attempted", "request_failed", "parse_error", "invalid_format"}
MULTI_ERRORS = {"missing_options", "extra_options", "missing_and_extra_options"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def index(rows, name):
    result = {row["id"]: row for row in rows}
    require(len(result) == len(rows), f"{name} 存在重复 ID")
    return result


def trace(question, row, raw, meta):
    qid, kind = question["id"], question["question_type"]
    score, reason, answer = row["score"], row["loss_reason"], row["prediction"]
    if score is None:
        require(reason in ANOMALIES and answer is None, f"{qid} 异常记录字段冲突")
    else:
        allowed = {"incorrect"} | (MULTI_ERRORS if kind == "multiple_choice" else set())
        require(type(score) is int and score in (0, 1), f"{qid} 得分只能为 0、1 或 null")
        require(reason is None if score else reason in allowed, f"{qid} 得分和原因冲突")

    if raw is None:
        require(reason == "not_attempted", f"{qid} 缺少原始输出记录")
        return
    for field in ("run_id", "split"):
        if field in raw:
            require(raw[field] == meta[field], f"{qid} 原始记录跨轮次或划分")
    if "question_type" in raw:
        require(raw["question_type"] == kind, f"{qid} 题型与原题不一致")
    if "branch" in raw:
        branch = "fill" if kind == "fill_blank" else "choice"
        require(raw["branch"] == branch, f"{qid} 模型分派与题型不一致")

    text = raw.get("raw")
    if raw.get("status") in {"request_failed", "not_attempted"}:
        require(reason == raw["status"], f"{qid} 原始状态不符")
    elif text is None or (isinstance(text, str) and not text.strip()):
        require(reason == "missing_prediction", f"{qid} 空输出未标记漏答")
    elif not isinstance(text, str):
        require(reason == "invalid_format", f"{qid} 非字符串输出仍被计分")
    else:
        # 保留对象键的出现次数，避免重复的 prediction 在解码时被覆盖。
        try:
            obj = json.loads(text, object_pairs_hook=tuple)
        except json.JSONDecodeError:
            require(reason == "parse_error", f"{qid} 非 JSON 未标记解析异常")
            return
        if isinstance(obj, tuple) and len(dict(obj)) != len(obj):
            require(reason == "parse_error", f"{qid} 重复 JSON 键未标记解析异常")
            return
        values = obj[0][1] if isinstance(obj, tuple) and len(obj) == 1 and obj[0][0] == "prediction" else None
        valid = isinstance(values, list) and bool(values) and all(isinstance(x, str) and x.strip() for x in values)
        if valid and kind == "fill_blank":
            valid = len(values) == question["blank_count"]
        elif valid:
            options = question["prompt"].rsplit("选项：\n", 1)[-1].splitlines()
            valid = (kind == "multiple_choice" or len(values) == 1) and len(set(values)) == len(values)
            valid = valid and all(len(x) == 1 and "A" <= x <= "Z"
                                  and any(line.startswith(x + ". ") for line in options) for x in values)
        if valid:
            require(score is not None and answer == values, f"{qid} 预测与原始答卷不一致")
        else:
            require(reason == "invalid_format", f"{qid} 不合规预测仍被计分")


def recount(rows):
    n = len(rows)
    scores = Counter(row["score"] for row in rows)
    valid = scores[0] + scores[1]
    return {
        "expected": n,
        "attempted": sum(row["loss_reason"] != "not_attempted" for row in rows),
        "valid": valid,
        "correct": scores[1],
        "incorrect": scores[0],
        "anomalies": scores[None],
        "accuracy": scores[1] / valid if valid else None,
        "coverage": valid / n,
        "anomaly_rate": scores[None] / n,
        "anomaly_by_reason": dict(Counter(r["loss_reason"] for r in rows if r["score"] is None)),
    }


def compare(actual, recomputed, name):
    for key, value in recomputed.items():
        if name != "summary" and key in ("coverage", "anomaly_rate", "anomaly_by_reason") and key not in actual:
            continue
        got = actual[key]
        if key == "anomaly_by_reason":
            close = got.keys() <= ANOMALIES and Counter(got) == Counter(value)
        elif isinstance(value, float):
            close = type(got) in (int, float) and 0 <= got <= 1 and math.isclose(got, value, abs_tol=1e-6)
        else:
            close = type(got) is type(value) and got == value
        require(close, f"{name}.{key} 应为 {value}，实际为 {got}")


def verify(data, raw_path, pred_path):
    meta = json.loads(pred_path.read_bytes())
    split = meta["split"]
    require(split in ("train", "dev", "test"), "未知数据划分")
    for field in ("model_id", "model_version", "run_id", "config"):
        require(meta[field], f"缺少 {field}")
    source = data / f"{split}.json"
    manifest = data / "预处理统计.json"
    counts = json.loads(manifest.read_bytes())["划分"][split]
    questions = index(json.loads(source.read_bytes()), "题库")
    raw = index([json.loads(line) for line in raw_path.read_bytes().splitlines() if line.strip()], "原始输出")
    preds = index(meta["predictions"], "提交答卷")
    require(questions.keys() == preds.keys(), "答卷 ID 集合与题库不一致")
    require(raw.keys() <= questions.keys(), "原始输出中有跨划分 ID")
    kinds = Counter(q["question_type"] for q in questions.values())
    require(len(questions) == counts["可用"] and kinds == counts["题型"], "题量与发放包不一致")
    if split == "test":
        require(all(q.keys() <= {"id", "question_type", "prompt", "blank_count"} for q in questions.values()),
                "盲测输入含计划外字段")
    groups = {key: [] for key in kinds}
    for qid, q in questions.items():
        trace(q, preds[qid], raw.get(qid), meta)
        groups[q["question_type"]].append(preds[qid])

    given = meta["summary"]
    require(given["by_type"].keys() == kinds.keys(), "汇总题型与原始划分不符")
    by_type = {key: recount(rows) for key, rows in groups.items()}
    for key, stats in by_type.items():
        compare(given["by_type"][key], stats, key)
    rates = [stats["accuracy"] for stats in by_type.values()]
    overall = recount(preds.values())
    overall["macro_by_type"] = None if None in rates else math.fsum(rates) / len(rates)
    overall["choice_accuracy"] = recount(groups["single_choice"] + groups["multiple_choice"])["accuracy"]
    compare(given, overall, "summary")
    for metric in ("strict_em", "bleu1"):
        value = given["by_type"]["fill_blank"][metric]
        require((isinstance(value, (int, float)) and 0 <= value <= 1)
                if by_type["fill_blank"]["valid"] else value is None, f"填空 {metric} 缺失或越界")
    return {
        "passed": True,
        "scope": "复算逐题状态、原始输出对应关系和汇总。未读取评分键，未复判单题正误。严格 EM 和 BLEU-1 仅检查取值范围。",
        "split": split, "run_id": meta["run_id"], "model_id": meta["model_id"],
        "raw_records": len(raw),
        "raw_fields_checked": {k: sum(k in r for r in raw.values())
                               for k in ("run_id", "split", "question_type", "branch")},
        "missing_group_stats": [k for k in ("by_stage", "by_subject") if given.get(k) is None],
        "recomputed": {**overall, "by_type": by_type},
        "sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in (manifest, source, raw_path, pred_path, Path(__file__))},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("data", "raw", "pred", "out"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = verify(args.data, args.raw, args.pred)
    except (KeyError, ValueError, TypeError) as exc:
        report = {"passed": False, "error": str(exc)}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not report["passed"]:
        raise SystemExit(report["error"])
    print(report["run_id"], report["split"], "通过", report["recomputed"]["expected"], "题")


if __name__ == "__main__":
    main()
