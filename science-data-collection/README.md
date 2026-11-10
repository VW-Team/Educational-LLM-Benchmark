# 初中理科题库：3273题（含解析）

版本：`science-3273-explained-20261110-v1`。

共 3273 道初中理科选择题：物理 1098、化学 1255、生物 920。每题均有答案和解析；含题图的题分别为物理 448、化学 5、生物 205。来源及解析的核验状态见 `source_verification` 字段和 `audit/`。

## 文件与格式

- `data/items.jsonl`：主数据，UTF-8，一行一个 JSON 对象、一题一行。
- `data/physics.items.jsonl`、`data/chemistry.items.jsonl`、`data/biology.items.jsonl`：与主数据一致的分科文件。
- `assets/`：作答所需题图；`explanation_assets/`：解析图片与公式图。
- `schema.json`：字段类型；`manifest.json`：数量、数据哈希与来源版本。
- `题库预览.html`：离线浏览题目、答案、解析及图片。
- `audit/`：来源核验、修改依据和生物删除题目的记录；`data/removed_item_ids.jsonl` 记录删除题号及原因。

| 字段 | 含义 |
|---|---|
| `item_id` | 本版本唯一题号 |
| `stem`、`options`、`answer` | 题干、选项及正确答案；以 `question_type` 区分单选和多选 |
| `explanation` | 解析文本；解析图通过 `explanation_assets` 引用 |
| `assets`、`explanation_assets` | 题图和解析图分开存放，路径相对本目录，记录 SHA-256 |
| `source_locator`、`source_verification` | 来源定位与已有核验记录 |

本版本尚未划分训练、验证和测试集，`split=null`。评测输入只读取题干、选项和题图，不应发送答案、解析或解析图。可运行 `python scripts/validate.py` 检查基本结构和题图引用。

已按要求删除缺少必要信息或核验存在未排除差异的题。当前生物题的文字与核验表提取内容一致；生物原始 Word 未随包提供，题图及全部字段未完成原始文档逐项验收。结构检查通过不代表所有题目内容已确认无误。
