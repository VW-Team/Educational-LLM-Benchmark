# 三科统一格式试转换与批量转换

运行入口：`python scripts/unify_items.py --stage pilot`，通过后运行 `python scripts/unify_items.py --stage full`。
完整转换会校验试转换报告和当前输入指纹。如果输入改变，必须重新试转换。

## 本次范围

- 物理：交付 JSONL，1200 道单选。
- 生物：交付 JSONL，1000 道单选。
- 化学：公开练习池已配对单选 1489 道、多选 46 道。
- 合计 3735 道。未合并化学官方卷 OCR 候选、待补答案表、剔除表及不同版本副本。

`pilot/items.jsonl` 是每科 20 题的试转换数据；`full/items.jsonl` 为全部转换结果。
同目录 `report.json` 给出结构错误和质量警告。结构校验通过不代表内容已人工验收。

## 数据契约 junior_science.v1

- 一行一道题，UTF-8 JSONL。subject 为 physics、chemistry 或 biology。
- item_id 为“学科:原ID”，legacy_id 保留原标识，legacy_record 原样保存所有旧字段。
- stem 为题干，options 为按字母标识的对象，answer 保留来源选项字母，不重排选项。
- assets 为图片数组。path 相对仓库根目录，记录文件哈希、原始哈希和位置。
- 生物图片保留 legacy_token 与 placements，以连接正文或选项内的 [[IMGn]]。
- 物理选项组合图为 options_group，不猜拆选项图。
- 化学题面裁图为 question_crop，保存原匹配方法和裁剪框；未可靠匹配题保留警告。
- paper_id/paper_group 表示具体来源单元；source_id 表示原有来源集合。
- source_locator 保留本地文件定位与来源备注，无法取得原件哈希时留 null。
- year 为整数或 null。未取得的年份不推断。
- answer_provenance 保留现有答案来源，无法确认官方出处时使用 source_document_answer。
- knowledge_points 保留原标签；认知标签不自动视为学生难度。
- difficulty 保留值和方法；未标难度的原表不引用另一个副本强行补齐。
- 原 split 保留；生物和化学未划分时为 null。
- review_status 全部为 unverified。保留 legacy_status 和原风险标记。
- content_hash 为按现有顺序的题干、选项及图片内容的精确指纹，不代表完成近重复去重。

## 后续验收

先处理 54 道需图但无图记录，再核验答案定位和图片语义作用。
2132 道缺网页 URL 的记录来自本地合集，保留本地来源并补原始文件清单和哈希，不伪造链接。
各科知识点、认知标签标准尚未统一，统一字段不等于统一标签质量。
暂不重新划分测试集、不改变原模型回答、不将 candidate 自动提升为 accepted。
本次输出引用原目录中的图片，没有复制图片。因此分享统一文件时须同时保留原目录与图片。

## 配套图片同步

2026年11月5日补齐当前统一数据实际引用的958个图片文件，总计约43.58 MiB：

- 物理460个文件，位于 `physics/benchmarks/physics/02_数据与标注/assets/`。
- 生物292个文件，位于 `biology/bio-benchmark/assets/`。
- 化学206个文件，位于 `data/chemistry/practice/assets/questions/`。

以仓库根目录解析 `assets[].path`。同步前已逐文件核对存在性及SHA-256，均与JSONL记录一致。
物理文件数包含同题多图及选项图，不等于带图题数。
同步只包含题目引用的资产，不包含原始试卷、无关图片或运行环境。
此前54道需图但缺图的记录仍须处理，不因图片同步而变为可评测样本。
`source_preview`、`origin_locator` 等来源定位字段可能指向未发布的原始证据，并非模型输入图片。
