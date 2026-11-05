# 初中物理题库：1200题（含解析）

版本：`physics-1200-explained-20261105-v2`。

共1200道初中物理单选题，每题均有答案和来源解析，471题带题图。

## 文件与格式

- `data/items.jsonl`：主数据，UTF-8、一行一个JSON对象、一题一行。
- `assets/`：作答所需题图；`explanation_assets/`：解析中的图片与公式图。
- `schema.json`：字段类型；`manifest.json`：数量、数据哈希与替换追溯。

| 字段 | 含义 |
|---|---|
| `item_id` | 本版本唯一题号；`origin_item_id`／`replaces_item_id`追溯旧题 |
| `stem`、`options`、`answer` | 题干、A—D选项对象、单个大写答案字母；`answer_index`为0—3 |
| `explanation` | 解析字符串，保留换行和LaTeX公式；`[[EXPL_IMGn]]`对应解析图 |
| `assets`、`explanation_assets` | 两类图片分开存放，均含相对路径和SHA-256；题图内联标记`[[IMGn]]`对应`legacy_token`，解析图使用`token/order` |
| `source_locator`、`explanation_provenance` | 题目及解析的来源文件、原题号、哈希与提取依据 |

图片路径相对本目录。评测输入只读取题干、选项和`assets`，不要发送答案、解析或解析图。标签未知值保留为空／null。

本版本尚未划分训练、验证和测试集，`split=null`；`paper_group`仅按解析来源文件分组；5组已确认变式用`dedup_group`关联。