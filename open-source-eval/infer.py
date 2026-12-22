# -*- coding: utf-8 -*-
"""
推理脚本 —— 使用 vLLM 批量推理生成 prediction。

用法（云 GPU）：
    python infer.py --model /path/to/model --model_id qwen2.5-7b --run_id run-01 \
        --input data/test.json --output out/raw_predictions_qwen2.5-7b_run-01.jsonl

输出为 JSONL，每行一条：
    {"id": ..., "prediction": [...], "raw": "模型原始输出", "status": "ok|parse_error|request_failed"}
"""
import argparse
import json
import re
import os
import sys


# ---------------------------------------------------------------------------
# 输出解析：从模型原始文本提取合法 JSON 对象
# ---------------------------------------------------------------------------
def extract_json(text: str):
    """从模型输出中提取第一个合法 JSON 对象，返回 dict 或 None。"""
    if not text:
        return None
    # 去掉代码块围栏
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\s*```$", "", t)
    t = t.strip()
    # 直接尝试
    try:
        return json.loads(t)
    except Exception:
        pass
    # 用括号匹配提取第一个 {...}
    start = t.find("{")
    if start == -1:
        return None
    depth = 0
    for i in range(start, len(t)):
        if t[i] == "{":
            depth += 1
        elif t[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(t[start:i + 1])
                except Exception:
                    return None
    return None


def parse_prediction(raw_text: str, question_type: str):
    """从原始输出解析 prediction 列表。返回 (prediction, status)。
    prediction 为 list 或 None；status 为 'ok' | 'parse_error' | 'invalid_format'。"""
    obj = extract_json(raw_text)
    if obj is None:
        return None, "parse_error"
    pred = obj.get("prediction")
    if pred is None:
        return None, "parse_error"
    if not isinstance(pred, list):
        return None, "invalid_format"
    # 单选：只允许一个选项
    if question_type == "single_choice":
        if len(pred) != 1:
            return pred, "invalid_format"
    return pred, "ok"


# ---------------------------------------------------------------------------
# 推理主函数
# ---------------------------------------------------------------------------
def run_vllm(args):
    from vllm import LLM, SamplingParams

    llm = LLM(
        model=args.model,
        tensor_parallel_size=args.tensor_parallel,
        max_model_len=args.max_model_len,
        trust_remote_code=args.trust_remote_code,
        gpu_memory_utilization=args.gpu_memory_utilization,
        dtype="auto",
    )
    sampling_params = SamplingParams(
        temperature=0.0,  # greedy
        max_tokens=args.max_tokens,
        top_p=1.0,
    )

    with open(args.input, "r", encoding="utf-8") as f:
        data = json.load(f)

    # 限制条数（用于测试）
    if args.limit:
        data = data[: args.limit]

    prompts = [item["prompt"] for item in data]
    outputs = llm.generate(prompts, sampling_params)

    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        for item, out in zip(data, outputs):
            raw = out.outputs[0].text
            pred, status = parse_prediction(raw, item["question_type"])
            rec = {
                "id": item["id"],
                "question_type": item["question_type"],
                "prediction": pred,
                "raw": raw,
                "status": status,
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(f"[done] {len(data)} prompts -> {args.output}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--model_id", required=True)
    ap.add_argument("--run_id", required=True)
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--tensor_parallel", type=int, default=1)
    ap.add_argument("--max_model_len", type=int, default=4096)
    ap.add_argument("--max_tokens", type=int, default=512)
    ap.add_argument("--gpu_memory_utilization", type=float, default=0.90)
    ap.add_argument("--trust_remote_code", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    run_vllm(args)


if __name__ == "__main__":
    main()
