# 期末大作业：商用模型评测工程

本目录用于完成《文字题库模型评测要求》规定的评测流程：7 个商用模型 × dev（1,000 题调试）→ test（9,996 题正式评测）→ 生成符合规范的提交 JSON 与汇总。

## 目录结构

```
评测工程/
├─ configs/models.json      # 7 个模型的接口、Key 环境变量、参数、单价（可按控制台修改）
├─ data/
│  ├─ mt5/                  # mT5 格式数据：dev.json 有 target，test.json 为盲测输入（9,996 条）
│  ├─ keys/                 # 评分键（canonical_prediction / accepted_per_blank）
│  ├─ meta/                 # 测试版数据（含 school_stage、subject、answers 等元数据）
│  └─ mt5/复核清单.json      # 暂缓题（test 4 题、train 1 题）
├─ scripts/
│  ├─ common.py             # 数据读取、输出解析、判分逻辑
│  ├─ run_eval.py           # 调用 API，逐题落盘，支持断点续跑
│  └─ score.py              # 评分并生成 Predictions_<模型>_<轮次>.json
├─ runs/<模型slug>/<split>.jsonl   # 原始响应（含 usage、latency、model_returned）
└─ output/                  # 评分后的提交文件与 dev 汇总
```

## 需要准备的 API Key（环境变量）

| 平台 | 环境变量 | 说明 |
|---|---|---|
| 阿里云百炼 | `DASHSCOPE_API_KEY` | 控制台 → API-KEY 管理 |
| DeepSeek 开放平台 | `DEEPSEEK_API_KEY` | platform.deepseek.com |
| 智谱 BigModel | `ZHIPU_API_KEY` | bigmodel.cn |
| Kimi 开放平台 | `MOONSHOT_API_KEY` | platform.kimi.ai / platform.moonshot.cn |

在 Git Bash 里设置（每次新开终端都需要重新 export，或写进自己的 shell 配置）：

```bash
export DASHSCOPE_API_KEY="sk-你的key"
export DEEPSEEK_API_KEY="sk-你的key"
export ZHIPU_API_KEY="你的key"
export MOONSHOT_API_KEY="sk-你的key"
```

> 不要把 Key 写进代码/配置/截图里发给别人。

## 使用步骤

以下命令都在 `期末大作业/评测工程` 目录下执行。

### 0. 查看模型配置

```bash
python scripts/run_eval.py --list-models
python scripts/run_eval.py --model qwen38-flash --dry-run
```

### 1. 冒烟测试（每个模型先跑 dev 的前 5 题）

```bash
python scripts/run_eval.py --model qwen38-flash --split dev --limit 5
python scripts/score.py --model qwen38-flash --split dev --run-id smoke
```

- `run_eval.py` 输出到 `runs/<slug>/dev.jsonl`，每条含 `ok/content/usage/model_returned/error`。
- 如果报错 `enable_thinking` / `thinking` / `reasoning_effort` 之类的参数不支持，按报错信息修改 `configs/models.json` 对应模型的 `extra_body` 为 `{}` 或按平台文档调整。
- 如果报模型不存在（404），到对应平台控制台核对确切 `model_id` 和 `base_url` 后修改配置。

### 2. 跑完整 dev 集（1,000 题）并评分

```bash
python scripts/run_eval.py --model qwen38-flash --split dev
python scripts/score.py --model qwen38-flash --split dev --run-id run-01
```

检查 `output/DevSummary_<slug>_run-01.json` 中的 `coverage`、`anomaly_rate`、`by_type`，确认解析正常后再进入 test。

### 3. 冻结配置，跑正式 test 集（9,996 题）

```bash
python scripts/run_eval.py --model qwen38-flash --split test
python scripts/score.py --model qwen38-flash --split test --run-id run-01
```

- 断点续跑：中途中断后再次执行相同命令，会自动跳过已成功的题。
- 请求失败的题会留在 jsonl 里（`ok=false`），重跑同一命令会自动重试这些题。
- 正式提交文件在 `output/Predictions_<slug>_run-01.json`，包含 `summary` 和全部 9,996 条 `predictions` 记录。

### 4. 7 个模型依次执行

```bash
for m in qwen38-flash qwen37-plus qwen4-max deepseek-v41-flash deepseek-v4-pro glm-53-flash kimi-k31-pro; do
  python scripts/run_eval.py --model $m --split test
  python scripts/score.py --model $m --split test --run-id run-01
done
```

## 判分口径说明

- 单选：选项键完全匹配。
- 多选：按集合比较，全对得 1 分，loss_reason 细分 `missing_options` / `extra_options` / `missing_and_extra_options`。
- 填空：按 `accepted_per_blank` 逐空规范化比较（NFKC 全半角归一、去首尾空白），并做简单数值等价（如 `1/2` 与 `0.5`）。
  - 课程组正式公布填空规范化/容差/单位规则后，修改 `scripts/common.py` 的 `normalize_text` / `fill_blank_value_equal` 并重新运行 `score.py` 即可（无需重新调 API）。
- 异常：`missing_prediction`（模型返回空 prediction）、`not_attempted`（没有请求记录）、`request_failed`（请求失败）、`parse_error`（输出无法解析成 JSON）、`invalid_format`（JSON 结构/选项/空位数不合规）。
- 题型宏平均：三种题型有效作答均不为 0 时取三者准确率均值，否则为 `null`。
- `by_stage` / `by_subject` 使用 `测试版` 的 `school_stage`、`subject` 元数据统计。
