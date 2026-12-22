# -*- coding: utf-8 -*-
"""
从 ModelScope（魔搭，国内源，速度快）下载 5 个 ≥7B 模型。

依赖：pip install modelscope
"""
import os
from modelscope import snapshot_download

MODELS = [
    ("Qwen/Qwen2.5-7B-Instruct", "Qwen/Qwen2.5-7B-Instruct"),
    ("unsloth/Llama-3.1-8B-Instruct", "unsloth/Llama-3.1-8B-Instruct"),
    ("THUDM/glm-4-9b-chat", "ZhipuAI/glm-4-9b-chat"),
    ("Shanghai_AI_Laboratory/internlm2_5-7b-chat", "Shanghai_AI_Laboratory/internlm2_5-7b-chat"),
    ("mistralai/Mistral-7B-Instruct-v0.3", "AI-ModelScope/Mistral-7B-Instruct-v0.3"),
]

def main():
    for local_name, ms_id in MODELS:
        print(f"\n下载 {local_name} ...")
        snapshot_download(ms_id, local_dir=os.path.join("models", local_name.replace("/", "_")))
    print("\n全部下载完成，模型在 models/ 目录。")

if __name__ == "__main__":
    main()
