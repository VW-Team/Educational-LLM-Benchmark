# -*- coding: utf-8 -*-
"""
主流程：加载推理结果 + 评分键，逐题判分，生成符合文档格式的
Predictions_<模型标识>_<轮次标识>.json

用法：
    python build_submission.py \
        --model_id qwen2.5-7b --model_version v1 --run_id run-01 \
        --raw out/raw_predictions_qwen2.5-7b_run-01.jsonl \
        --answer_key data/评分键/test.json \
        --meta data/test.json \
        --output out/Predictions_qwen2.5-7b_run-01.json

需要：test.json 含 school_stage/subject 元信息。盲测 test.json（mT5版）不含这些字段时，
从「测试版.zip」的 test.json 按 id 合并元信息；若都没有，则 stage/subject 填 "未知"。
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scorer import (
    load_answer_key, load_test_input, build_summary,
    SINGLE, MULTI, BLANK, multiple_choice_f1,
)


def load_meta(path):
    """尝试从原始题版（含 school_stage/subject）加载元信息。
    返回 {id: {question_type, school_stage, subject, grade}}，若文件无这些字段返回空。"""
    if not path or not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    meta = {}
    for x in data:
        if "school_stage" in x or "subject" in x:
            meta[x["id"]] = {
                "question_type": x.get("question_type"),
                "school_stage": x.get("school_stage"),
                "subject": x.get("subject"),
                "grade": x.get("grade"),
            }
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model_id", required=True)
    ap.add_argument("--model_version", required=True)
    ap.add_argument("--run_id", required=True)
    ap.add_argument("--split", default="test")
    ap.add_argument("--raw", required=True, help="推理输出 JSONL")
    ap.add_argument("--answer_key", required=True)
    ap.add_argument("--test_input", required=True, help="盲测输入 test.json")
    ap.add_argument("--meta_file", default="", help="含 school_stage/subject 的原始题版 json（可选）")
    ap.add_argument("--prompt_version", default="v1")
    ap.add_argument("--decoding", default="greedy")
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    # 1. 加载盲测输入（确定应测 id 顺序与题型）
    test_data = load_test_input(args.test_input)
    expected_ids = [x["id"] for x in test_data]
    qtype_map = {x["id"]: x["question_type"] for x in test_data}

    # 2. 加载评分键
    key_map = load_answer_key(args.answer_key)

    # 3. 加载元信息（学段/学科）
    meta_file = args.meta_file or args.test_input
    meta = load_meta(meta_file)
    if not meta:
        # 用 test_input 里可能有的字段兜底
        for x in test_data:
            meta[x["id"]] = {
                "question_type": x.get("question_type"),
                "school_stage": x.get("school_stage", "未知"),
                "subject": x.get("subject", "未知"),
                "grade": x.get("grade"),
            }

    # 4. 加载推理结果
    raw_map = {}
    with open(args.raw, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            raw_map[rec["id"]] = rec

    # 5. 逐题判分
    results = {}
    mc_preds, mc_golds = [], []
    for qid in expected_ids:
        qt = qtype_map[qid]
        key = key_map.get(qid)
        r = raw_map.get(qid)

        if r is None:
            # 未尝试
            results[qid] = {"prediction": None, "score": None, "loss_reason": "not_attempted"}
            continue

        pred = r.get("prediction")
        status = r.get("status", "ok")

        if pred is None:
            # 解析失败或请求失败
            reason = "request_failed" if status == "request_failed" else (
                "parse_error" if status == "parse_error" else "invalid_format"
            )
            results[qid] = {"prediction": None, "score": None, "loss_reason": reason}
            continue

        if key is None:
            # 无评分键（理论上不应发生）
            results[qid] = {"prediction": pred, "score": None, "loss_reason": "invalid_format"}
            continue

        from scorer import score_one
        score, reason = score_one(qt, pred, key)
        results[qid] = {"prediction": pred, "score": score, "loss_reason": reason}

        if qt == MULTI:
            mc_preds.append(pred)
            mc_golds.append(key.get("canonical_prediction", []))

    # 6. 组装 meta（给 build_summary 用）
    full_meta = {}
    for qid in expected_ids:
        m = meta.get(qid, {})
        full_meta[qid] = {
            "question_type": qtype_map[qid],
            "school_stage": m.get("school_stage", "未知"),
            "subject": m.get("subject", "未知"),
            "grade": m.get("grade"),
            "key": key_map.get(qid),
        }

    # 7. 汇总
    summary = build_summary(results, expected_ids, full_meta)

    # 多选 F1（不计入主成绩）
    if mc_preds:
        summary["multiple_choice_macro_f1"] = round(multiple_choice_f1(mc_preds, mc_golds), 6)

    # 8. 生成提交文件
    predictions = []
    for qid in expected_ids:
        r = results[qid]
        predictions.append({
            "id": qid,
            "prediction": r["prediction"],
            "score": r["score"],
            "loss_reason": r["loss_reason"],
        })

    output = {
        "model_id": args.model_id,
        "model_version": args.model_version,
        "run_id": args.run_id,
        "split": args.split,
        "config": {
            "prompt_version": args.prompt_version,
            "decoding": args.decoding,
        },
        "summary": summary,
        "predictions": predictions,
    }

    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    # 打印摘要
    print("=" * 60)
    print(f"模型: {args.model_id}  轮次: {args.run_id}")
    print(f"应测 {summary['expected']} | 有效 {summary['valid']} | "
          f"正确 {summary['correct']} | 错误 {summary['incorrect']} | 异常 {summary['anomalies']}")
    print(f"覆盖率 {summary['coverage']:.4f} | 异常率 {summary['anomaly_rate']:.4f}")
    print(f"总体准确率: {summary['accuracy']}")
    print(f"题型宏平均: {summary['macro_by_type']}")
    for qt, st in summary["by_type"].items():
        print(f"  {qt}: 应测 {st['expected']} 有效 {st['valid']} 正确 {st['correct']} "
              f"准确率 {st['accuracy']}")
    print(f"输出: {args.output}")


if __name__ == "__main__":
    main()
