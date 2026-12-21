# -*- coding: utf-8 -*-
"""校验提交 JSON 是否符合《文字题库模型评测要求》的格式与统计一致性。

用法:
  python scripts/validate_submission.py --model qwen38-flash --split test --run-id run-01
"""
import argparse
import os

from common import ANOMALY_REASONS, QUESTION_TYPES, ROOT, load_json, load_split


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--split", default="test", choices=["dev", "test"])
    ap.add_argument("--run-id", default="run-01")
    ap.add_argument("--output-dir", default=os.path.join(ROOT, "output"))
    args = ap.parse_args()

    fname = f"Predictions_{args.model}_{args.run_id}.json" if args.split == "test" else f"DevSummary_{args.model}_{args.run_id}.json"
    path = os.path.join(args.output_dir, fname)
    doc = load_json(path)
    mt5, keys, meta = load_split(args.split)
    expected_ids = [x["id"] for x in mt5]
    preds = doc.get("predictions", [])

    errors = []
    if len(preds) != len(expected_ids):
        errors.append(f"predictions 数量 {len(preds)} != 应测数 {len(expected_ids)}")
    ids = [p.get("id") for p in preds]
    if len(set(ids)) != len(ids):
        errors.append("id 存在重复")
    missing = set(expected_ids) - set(ids)
    extra = set(ids) - set(expected_ids)
    if missing:
        errors.append(f"缺少 {len(missing)} 个 id，例如 {list(missing)[:3]}")
    if extra:
        errors.append(f"多出 {len(extra)} 个 id，例如 {list(extra)[:3]}")

    valid_reasons = {None} | set(ANOMALY_REASONS) | {"incorrect", "missing_options", "extra_options", "missing_and_extra_options"}
    for p in preds[:]:
        if p.get("loss_reason") not in valid_reasons:
            errors.append(f"非法 loss_reason: {p.get('id')} {p.get('loss_reason')}")
            break
        if p.get("score") not in (0, 1, None):
            errors.append(f"非法 score: {p.get('id')} {p.get('score')}")
            break
        if p.get("score") == 1 and p.get("loss_reason") is not None:
            errors.append(f"score=1 但 loss_reason 非 null: {p.get('id')}")
            break

    # 统计一致性
    s = doc.get("summary", {})
    correct = sum(1 for p in preds if p.get("score") == 1)
    valid = sum(1 for p in preds if p.get("score") in (0, 1))
    anomalies = len(preds) - valid
    checks = {
        "expected": len(preds),
        "valid": valid,
        "correct": correct,
        "anomalies": anomalies,
        "incorrect": valid - correct,
    }
    for k, v in checks.items():
        if s.get(k) != v:
            errors.append(f"summary.{k}={s.get(k)} 与逐题统计 {v} 不一致")

    # 各题型统计
    qtypes = {x["id"]: x["question_type"] for x in mt5}
    for t in QUESTION_TYPES:
        sub = [p for p in preds if qtypes.get(p["id"]) == t]
        t_valid = sum(1 for p in sub if p.get("score") in (0, 1))
        t_correct = sum(1 for p in sub if p.get("score") == 1)
        bt = (s.get("by_type") or {}).get(t) or {}
        if bt.get("expected") != len(sub):
            errors.append(f"by_type.{t}.expected 不一致")
        if bt.get("valid") != t_valid:
            errors.append(f"by_type.{t}.valid 不一致")
        if bt.get("correct") != t_correct:
            errors.append(f"by_type.{t}.correct 不一致")

    if errors:
        print("校验失败:")
        for e in errors:
            print(" -", e)
    else:
        print(f"校验通过: {fname}（{len(preds)} 条，valid={valid}, correct={correct}, anomalies={anomalies}）")


if __name__ == "__main__":
    main()
