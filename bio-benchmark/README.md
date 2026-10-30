# 初中生物选择题基准集（英文文件名完整版）

## 内容

| 路径 | 说明 |
|---|---|
| `data/bio_1000.jsonl` | **最终评测集**：1000 道单选，一行一题，UTF-8 |
| `assets/<item_id>/` | 题目配图：254 道带图题，共 292 张 |
| `*.py`（12 个） | 从 docx 语料构建 1000 题的脚本 |
| `src/schema.py` | 数据契约与校验规则 |
| `src/tag_kp.py` | 知识点规则标注 |
| `src/store.py` | JSONL 存储层 |
| `src/regions.py` | 中文地区名 → 英文代码映射（生成 ASCII 路径） |
| `knowledge/bio_kp_tree.yaml` | 知识点树（`tag_kp.py` 必需） |

数据集概况：1000 道，33 个省级行政区，301 套卷；答案齐全，`item_id` 唯一。
254 道带图题、292 张图，图片引用全部指向本包内实际存在的文件。
纯文本模型可用 `image_role == "text_sufficient"` 的 744 道子集。

## 文件名规则

- `item_id` 与图片目录使用英文地区代码，例如：
  `BIO-2024-HeBei-002` → 实际为 `BIO-2024-HEBEI-002`
- 路径示例：`assets/BIO-2024-HEBEI-002/img01.png`
- 数据字段 `region` 仍保留中文（如 `"河北"`），方便人读；它不是文件路径。

## 本包没有包含

- `pool.jsonl`：6421 道抽样题池
- `audit/`：复核队列与审计报告
- `raw_sources/`、外部语料（`2015-2026生物中考真题/`）
- 网络采集路线代码（`src/` 下其余模块）
- 构建报告与方案文档

## 使用

```bash
pip install -r requirements.txt
```

读取数据：

```python
import json
rows = [json.loads(line) for line in open("data/bio_1000.jsonl", encoding="utf-8")]
text_rows = [r for r in rows if r["image_role"] == "text_sufficient"]
```

评测/训练时**按 `paper_group` 切分**（同卷题必须同 split），近重复按 `dedup_group` 同切分，禁止按行随机切分。

## 重跑构建链

```bash
export BIO_CORPUS="/path/to/2015-2026生物中考真题"

python survey_docx_corpus.py "$BIO_CORPUS"
python extract_choice.py
python build_pool.py
python build_benchmark.py
python attach_images.py
python tag_dataset.py
python export_review.py
python apply_review.py
python final_stats.py
```

注意：

- `build_pool.py` 会生成 `pool.jsonl`；`build_benchmark.py`、`add_one.py`、`final_stats.py` 需要先有 `pool.jsonl`，本包未带。
- `attach_images.py` 会从原 docx 重新抽取配图，输出到 `assets/`；`build_benchmark.py` 生成的 `item_id` 已经是英文地区代码。
- 数据集当前 `status` 全部为 `candidate`；下游不要按 `status == "clean"` 过滤。
- 32 道带风险标记，49 道无知识点标注。
