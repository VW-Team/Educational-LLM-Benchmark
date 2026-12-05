# 初中理科数据集

本数据集收录初中物理、化学、生物选择题，各 1,000 道，共 3,000 道。

| 学科 | 单选 | 多选 | 合计 |
| --- | ---: | ---: | ---: |
| 物理 | 1,000 | 0 | 1,000 |
| 化学 | 956 | 44 | 1,000 |
| 生物 | 1,000 | 0 | 1,000 |

- `data/questions.jsonl` 按模板的 10 个顶层字段保存。使用 UTF-8 编码，每行一个 JSON 对象。`answers` 保存正确选项编号，多选题包含全部正确选项。解析见 `meta_data.explanation`。
- `assets/` 存作答图，`img_url` 指向主图，`meta_data.img_urls` 列出全部作答图。`explanation_assets/` 存解析图，引用见 `meta_data.explanation_img_urls`。图片路径均相对于本目录。
- `raw_sources/` 存来源资料和卷面证据。`source` 说明出处，`source_url` 提供已知的来源网页或原卷链接，`meta_data.source.file_path` 指向随附的主来源。`meta_data.paper_name` 可记录所收集的汇编名称。已确认的考试名称和原卷位置分别见 `meta_data.exam.name` 和 `meta_data.extensions` 中的原卷定位。试卷年份、链接和原题号按来源证据填写。
- `meta_data.quality.status` 表示来源与题目结构核查。答案以随附资料为依据，知识点和难度为项目规则标注。
- 核对题目和评分时，以 `data/questions.jsonl` 的 `question`、`choices`、作答图和 `answers` 为准。原卷与汇编版本可能有选项换序，原卷选项字母对应其自身顺序。
- `exam.name` 或原题号为空时，记录仍可由包内主来源定位。`resource_locator.question_number` 是采集资料中的位置。Word 媒体成员名表示 DOCX 内部资源，补充来源证据不属于作答材料。
- 顶层 `grade` 优先采用 `meta_data.exam.grade` 记录的试卷或来源资料年级，来源未注明年级时使用 `meta_data.extensions.curriculum_grade` 的教学内容年级。教材内容年级与试卷年级可以不同，来源未注明时，`meta_data.exam.grade` 保留为 `null`。
- `meta_data.extensions.content_hash` 是题面指纹。按 `extensions.assets` 的数组顺序取作答图文件的 SHA-256，组成 `[question, choices, [图像 SHA-256, …]]`。使用 Python `json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(", ", ": "))` 序列化，按 UTF-8 编码后计算小写 SHA-256 十六进制值。无作答图时第三项为 `[]`，答案和解析不参与计算。
- `manifest.json` 记录题量及包内其他文件的 SHA-256 校验值。

2026-12-03 修订了 7 道物理题，将题干、选项和解析中的 57 处符号图片引用转为文字。使用 L1、S2、R1 等编号及 ^ 幂次写法。0103、0664 为纯文字题，其余 5 题保留必要示意图。逐题记录见 [修订记录](raw_sources/symbol_image_transcription_20261203.json)。

同日完成三科题面的作答图复查，共将 14 道物理题中的 36 处公式、符号及读数图片引用转为文本，移除 26 张已替换的作答图。四道题现可纯文本作答。

## 2026-12-05 补交修订

提交文件为 [questions.json](questions.json)，采用 UTF-8 JSON 数组和两空格缩进。评测脚本继续读取 [data/questions.jsonl](data/questions.jsonl)，两者内容一致。

[修改清单](修改清单.md) 记录 55 道物理题的 138 张公式图片恢复，以及 4 道文字题整理。必要题图保存在 assets/，解析图保存在 explanation_assets/，所有路径相对本目录。原 Word、媒体成员定位及修订前记录随 raw_sources/ 保留。
