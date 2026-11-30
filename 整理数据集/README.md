# 初中理科题目数据集（整理版）

本目录是当前正式题库的独立副本，采用[数据集收集模板](template/README.md)规定的 10 个顶层字段。保留逐题 ID、标准答案、解析、知识点、难度及来源记录。

| 学科 | 单选 | 多选 | 合计 |
|---|---:|---:|---:|
| 物理 | 1000 | 0 | 1000 |
| 化学 | 956 | 44 | 1000 |
| 生物 | 1000 | 0 | 1000 |
| 合计 | 2956 | 44 | 3000 |

- [补交题库 questions.json](questions.json) 是本组三科合并的 UTF-8 JSON 数组，使用两空格缩进。
- [修改清单](修改清单.md) 汇总分类和重点逐题修订，[逐题明细 CSV](逐题修改明细.csv) 附上批量更新与候选来源状态。
- [生物扩大检索及查重](raw_sources/biology_original_recovery_20261130/README.md) 记录当前 127 道处理结果及新旧 ID。
- [上一轮生物 141 道来源复核](raw_sources/biology_source_recheck_20261130/README.md) 附本地文档页、可定位的公开原卷页和剩余待核记录。
- [题库 data/questions.jsonl](data/questions.jsonl) 为 UTF-8 编码，每行一道题。按 `subject` 筛选学科。
- `assets/` 存作答图片，`explanation_assets/` 存解析图片。单图读 `img_url`，多图读 `meta_data.img_urls`。路径以本目录为根。
- `raw_sources/` 存题目来源、原卷页和修订证据。`meta_data.source.file_path` 用于追溯采集来源，原卷页也可能分别记录在 `meta_data.extensions.original_document_locator` 或 `original_exam_locator` 下。作答时使用题干、选项和题图。
- `meta_data.explanation` 是解析，`meta_data.content.difficulty` 可统一读取 L1–L4。难度为规则分级，未以学生作答标定。
- [文件清单](manifest.json)记录文件的 SHA-256 和整理版所依据的正式题库版本。[原数据包说明](README.source.md)保留此前的修订历史。

给队友使用时请复制整个目录，以保留相对路径及图片。仅需文本时可单独读取 JSONL。
