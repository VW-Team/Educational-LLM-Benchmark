# 开源模型评测（选题 1.2）

本目录用于完成《文字题库模型评测要求》中的选题 1.2：**自选 5 个 ≥7B 的开源模型，本地部署并对班级题库整体评测，产出评测结果与数据分析报告**。

## 评测对象（5 个 ≥7B 开源模型）

| 模型 | 参数量 | 技术家族 |
|---|---|---|
| Qwen2.5-7B-Instruct | 7B | 通义千问 |
| Llama-3.1-8B-Instruct | 8B | Meta（英文系） |
| GLM-4-9B-Chat | 9B | 智谱 |
| InternLM2.5-7B-Chat | 7B | 上海 AI Lab |
| Mistral-7B-Instruct-v0.3 | 7B | Mistral（英文系） |

## 评测设置

- 数据集：`test` 盲测集 9,996 题（单选 9587 / 多选 147 / 填空 262）
- 评分规则：单选 Accuracy、多选 Exact Match、填空 Normalized EM；主成绩 = 三题型宏平均（各 1/3）
- 部署：vLLM 0.6.6.post1 批量推理（租用 AutoDL RTX 4090 24GB 云 GPU）
- 环境：torch 2.5.1+cu121 / transformers 4.46.3 / triton 3.2.0

## 最终成绩（test 9,996 题）

| 排名 | 模型 | 宏平均（主成绩） | 单选 | 多选 | 填空 | 总体准确率 |
|---|---|---|---|---|---|---|
| 1 | Qwen2.5-7B | 0.4099 | 0.7588 | 0.1973 | 0.2734 | 0.7381 |
| 2 | InternLM2.5-7B | 0.3807 | 0.7561 | 0.1550 | 0.2137 | 0.7341 |
| 3 | GLM-4-9B | 0.3615 | 0.7259 | 0.1288 | 0.2137 | 0.7043 |
| 4 | Llama-3.1-8B | 0.2501 | 0.5339 | 0.0816 | 0.1301 | 0.5168 |
| 5 | Mistral-7B | 0.1924 | 0.4183 | 0.2721 | 0.1317 | 0.4090 |

核心发现：国产中文模型（Qwen / InternLM / GLM）宏平均 0.36~0.41，明显高于英文系模型（Llama / Mistral）的 0.19~0.25，训练语料对中文学科任务影响显著。

## 目录结构

```
open-source-eval/
├─ output/                        # 5 份符合规范的提交文件
│  ├─ Predictions_qwen2.5-7b_run-01.json
│  ├─ Predictions_llama-3.1-8b_run-01.json
│  ├─ Predictions_glm-4-9b_run-01.json
│  ├─ Predictions_internlm2.5-7b_run-01.json
│  └─ Predictions_mistral-7b_run-01.json
├─ 五模型评测数据分析报告.docx      # 数据分析汇报（对比表 + 分学科学段归因）
├─ 五模型评测数据分析报告.md        # 同名 Markdown 版
├─ scorer.py                       # 评分核心（题型规则 + 宏平均 + 异常分类）
├─ infer.py                        # vLLM 批量推理
├─ build_submission.py             # 生成 Predictions_<模型>_<轮次>.json
├─ run_all.py                      # 一键跑 5 个模型
├─ download_models.py              # ModelScope 国内源下载模型
└─ requirements.txt                # 依赖清单
```

## 复现说明

1. 准备环境（推荐云 GPU，≥24GB 显存）：
   ```bash
   pip install -r requirements.txt
   ```
2. 下载模型（ModelScope 国内源，5 个约 75GB）：
   ```bash
   python download_models.py
   ```
3. 推理 + 评分（或分别调用 `infer.py` / `build_submission.py`）：
   ```bash
   python run_all.py
   ```
4. 结果输出到 `output/` 目录。

> 注意：数据盘需 ≥100GB（5 个 7B 全精度模型约 75GB）；空间不足时可按「跑一个模型 → 删模型 → 跑下一个」的流水线方式分批执行。

## 署名

姚承志 / 20241120343 / 软件学院
