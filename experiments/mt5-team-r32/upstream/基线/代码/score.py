"""按课程文字题库规则对已生成的答卷离线评分。"""

import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re


TYPES = ("single_choice", "multiple_choice", "fill_blank")
ANOMALIES = ("missing_prediction", "not_attempted", "request_failed", "parse_error", "invalid_format")
# 只折叠全角 ASCII 和全角空格，保留上标、圈号等数学符号。
WIDTH = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)} | {0x3000: 0x20}


def indexed(rows, name):
    result = {r["id"]: r for r in rows}
    if len(rows) != len(result):
        raise ValueError(f"{name}存在重复 ID")
    return result


def unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("JSON 对象存在重复字段")
    return obj


def parse_answer(question, row):
    if row is None or row.get("status") == "not_attempted":
        return None, "not_attempted"
    if row.get("status") == "request_failed":
        return None, "request_failed"
    raw = row["raw"]
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None, "missing_prediction"
    if not isinstance(raw, str):
        return None, "invalid_format"
    try:
        result = json.loads(raw, object_pairs_hook=unique_fields)
    except ValueError:
        return None, "parse_error"
    if not isinstance(result, dict) or set(result) != {"prediction"}:
        return None, "invalid_format"
    answer = result["prediction"]
    if not isinstance(answer, list) or not answer or any(not isinstance(a, str) or not a.strip() for a in answer):
        return None, "invalid_format"
    kind = question["question_type"]
    if kind == "fill_blank":
        valid = len(answer) == question["blank_count"]
    else:
        options = question["prompt"].rsplit("选项：\n", 1)[-1]
        choices = set(re.findall(r"^([A-Z])\. ", options, re.MULTILINE))
        valid = (kind == "multiple_choice" or len(answer) == 1) and len(set(answer)) == len(answer)
        valid = valid and set(answer) <= choices
    return (answer, None) if valid else (None, "invalid_format")


def normalize(text):
    return text.translate(WIDTH).strip()


def grade(kind, answer, key):
    if kind == "fill_blank":
        correct = all(normalize(a) in {normalize(s) for s in refs}
                      for a, refs in zip(answer, key["accepted_per_blank"], strict=True))
        return (1, None) if correct else (0, "incorrect")
    expected = set(key["canonical_prediction"])
    selected = set(answer)
    if expected == selected:
        return 1, None
    if kind == "single_choice":
        return 0, "incorrect"
    if selected < expected:
        return 0, "missing_options"
    if selected > expected:
        return 0, "extra_options"
    return 0, "missing_and_extra_options"


def fill_metrics(pairs):
    if not pairs:
        return {"strict_em": None, "bleu1": None}
    exact = hits = candidate_length = reference_length = 0
    for answer, references in pairs:
        exact += all(a in refs for a, refs in zip(answer, references, strict=True))
        for a, refs in zip(answer, references):
            text = a.strip()
            alternatives = [r.strip() for r in refs]
            limit = Counter()
            for ref in alternatives:
                limit |= Counter(ref)
            hits += (Counter(text) & limit).total()
            candidate_length += len(text)
            reference_length += min(map(len, alternatives), key=lambda n: (abs(n - len(text)), n))
    penalty = math.exp(min(0, 1 - reference_length / candidate_length))
    return {"strict_em": exact / len(pairs), "bleu1": penalty * hits / candidate_length}


def counts(records):
    expected = len(records)
    correct = sum(r["score"] == 1 for r in records)
    valid = sum(r["score"] is not None for r in records)
    reasons = Counter(r["loss_reason"] for r in records if r["score"] is None)
    return {
        "expected": expected,
        "attempted": expected - reasons["not_attempted"],
        "valid": valid,
        "correct": correct,
        "incorrect": valid - correct,
        "anomalies": expected - valid,
        "accuracy": correct / valid if valid else None,
        "coverage": valid / expected if expected else None,
        "anomaly_rate": (expected - valid) / expected if expected else None,
        "anomaly_by_reason": {name: reasons[name] for name in ANOMALIES},
    }


def by_group(inputs, predictions, field):
    if not any(q.get(field) for q in inputs):
        return None
    groups = defaultdict(list)
    for question, record in zip(inputs, predictions):
        groups[question.get(field) or "unknown"].append(record)
    return {name: counts(rows) for name, rows in groups.items()}


def score_records(inputs, keys, raws):
    questions = indexed(inputs, "题库")
    answers = indexed(keys, "评分键")
    outputs = indexed(raws, "原始预测")
    if not (outputs.keys() <= questions.keys() <= answers.keys()):
        raise ValueError("原始预测存在未知 ID，或评分键未覆盖应测 ID")
    predictions = []
    by_type = {kind: [] for kind in TYPES}
    fills = []
    for qid, question in questions.items():
        kind = question["question_type"]
        key = answers[qid]
        if key["question_type"] != kind:
            raise ValueError(f"{qid} 题型与评分键不一致")
        answer, reason = parse_answer(question, outputs.get(qid))
        score = None
        if answer is not None:
            score, reason = grade(kind, answer, key)
            if kind == "fill_blank":
                fills.append((answer, key["accepted_per_blank"]))
        result = {"id": qid, "prediction": answer, "score": score, "loss_reason": reason}
        predictions.append(result)
        by_type[kind].append(result)

    summary = counts(predictions)
    scores = {kind: counts(rows) for kind, rows in by_type.items()}
    scores["fill_blank"].update(fill_metrics(fills))
    rates = [v["accuracy"] for v in scores.values()]
    summary["by_type"] = scores
    summary["macro_by_type"] = sum(rates) / 3 if None not in rates else None
    summary["choice_accuracy"] = counts(by_type["single_choice"] + by_type["multiple_choice"])["accuracy"]
    summary["by_stage"] = by_group(inputs, predictions, "stage")
    summary["by_subject"] = by_group(inputs, predictions, "subject")
    summary["scoring"] = {
        "version": "mt5-text-v1",
        "fill_rule": "accepted_per_blank, width FF01-FF5E/3000, strip",
        "math_equivalence": "pending_course_rules",
        "bleu1": "character corpus, strip, per blank, multiple references, brevity penalty",
        "missing_group_fields": [f for f in ("stage", "subject") if not summary[f"by_{f}"]],
    }
    return summary, predictions


def compare_runs(inputs, runs):
    """在同一批题的共同有效 ID 上重算各轮得分。"""
    groups = defaultdict(set)
    for q in inputs:
        groups[q["question_type"]].add(q["id"])
    expected = {q["id"] for q in inputs}
    valid = {}
    for name, records in runs.items():
        rows = indexed(records, name)
        if rows.keys() != expected:
            raise ValueError(f"{name} 的应测 ID 与输入不一致")
        valid[name] = {qid: r for qid, r in rows.items() if r["score"] is not None}
    common = expected.intersection(*valid.values())
    result = {}
    for name, rows in valid.items():
        metrics = counts([rows[qid] for qid in common])
        metrics["missing"] = len(expected) - len(rows)
        metrics["by_type"] = {kind: counts([rows[qid] for qid in common & ids])
                              for kind, ids in groups.items()}
        rates = [v["accuracy"] for v in metrics["by_type"].values()]
        metrics["macro_by_type"] = sum(rates) / 3 if len(rates) == 3 and None not in rates else None
        result[name] = metrics
    return {"expected": len(expected), "common_valid": len(common), "runs": result}


def load_submission(args):
    filename = args.split + ".json"
    config = json.loads(args.config.read_bytes())
    if config["split"] != args.split:
        raise ValueError("配置中的 split 与命令行参数不一致")
    inputs = json.loads((args.data / filename).read_bytes())
    if args.metadata:
        groups = indexed(json.loads(args.metadata.read_bytes()), "分组映射")
        for q in inputs:
            group = groups.get(q["id"], {})
            for field in ("stage", "subject"):
                q[field] = group.get(field)
    with args.raw.open(encoding="utf-8-sig") as f:
        raws = [json.loads(line) for line in f if line.strip()]
    keys = json.loads((args.data / "评分键" / filename).read_bytes())
    if len(keys) != len(inputs):
        raise ValueError("评分键与当前划分的题数不一致")
    summary, predictions = score_records(inputs, keys, raws)
    result = {field: config[field] for field in ("model_id", "model_version", "run_id", "split", "config")}
    return {**result, "summary": summary, "predictions": predictions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--split", required=True, choices=["dev", "test"])
    parser.add_argument("--raw", required=True, type=Path)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--metadata", type=Path, help="可选的 id、stage、subject 映射数组")
    parser.add_argument("--verify", action="store_true", help="复算并核对已有提交文件，不写文件")
    args = parser.parse_args()
    result = load_submission(args)
    if args.verify:
        if json.loads(args.out.read_bytes()) != result:
            raise SystemExit("复算不一致")
        print("复算一致")
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    summary = result["summary"]
    print({key: summary[key] for key in ("expected", "valid", "correct", "macro_by_type", "accuracy")})


if __name__ == "__main__":
    main()

