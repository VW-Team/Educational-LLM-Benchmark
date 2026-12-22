# -*- coding: utf-8 -*-
"""
一键评测脚本：在云 GPU（AutoDL RTX 4090 等）上依次对 5 个模型跑评测并生成提交文件。

模型（≥7B，开源）：
  1. Qwen2.5-7B-Instruct      (通义千问)
  2. Llama-3.1-8B-Instruct    (Meta)
  3. GLM-4-9B-Chat            (智谱)
  4. InternLM2.5-7B-Chat      (上海AI实验室)
  5. Mistral-7B-Instruct-v0.3 (Mistral AI)

用法：
  1. 先 python download_models.py   # 从 ModelScope 下载 5 个模型
  2. python run_all.py              # 依次推理 + 评分，生成 Predictions_*.json
"""
import subprocess
import os
import sys

MODELS = [
    # (model_id, model_path_or_name)
    ("qwen2.5-7b",     "Qwen/Qwen2.5-7B-Instruct"),
    ("llama-3.1-8b",   "unsloth/Llama-3.1-8B-Instruct"),
    ("glm-4-9b",       "THUDM/glm-4-9b-chat"),
    ("internlm2.5-7b", "Shanghai_AI_Laboratory/internlm2_5-7b-chat"),
    ("mistral-7b",     "mistralai/Mistral-7B-Instruct-v0.3"),
]

DATA_DIR = "data"
KEY = os.path.join(DATA_DIR, "评分键", "test.json")
TEST_INPUT = os.path.join(DATA_DIR, "test.json")
OUT_DIR = "out"


def run(cmd):
    print(">>> " + " ".join(cmd))
    subprocess.run(cmd, check=True)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    for model_id, model_path in MODELS:
        run_id = "run-01"
        raw = os.path.join(OUT_DIR, f"raw_{model_id}_{run_id}.jsonl")
        out = os.path.join(OUT_DIR, f"Predictions_{model_id}_{run_id}.json")

        print(f"\n{'='*60}\n推理模型: {model_id} ({model_path})\n{'='*60}")
        # 推理
        run([
            sys.executable, "infer.py",
            "--model", model_path,
            "--model_id", model_id,
            "--run_id", run_id,
            "--input", TEST_INPUT,
            "--output", raw,
            "--tensor_parallel", "1",
            "--max_model_len", "4096",
            "--max_tokens", "512",
            "--gpu_memory_utilization", "0.90",
            "--trust_remote_code",
        ])

        # 评分 + 生成提交文件
        run([
            sys.executable, "build_submission.py",
            "--model_id", model_id,
            "--model_version", "v1",
            "--run_id", run_id,
            "--raw", raw,
            "--answer_key", KEY,
            "--test_input", TEST_INPUT,
            "--output", out,
        ])

    print("\n全部完成！提交文件在 out/ 目录：")
    for f in sorted(os.listdir(OUT_DIR)):
        if f.startswith("Predictions_"):
            print("  " + f)


if __name__ == "__main__":
    main()
