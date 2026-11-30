# 题目数据集 JSON 收集模板

每道题保存为一条记录，统一使用以下 10 个字段。学科字段使用 `subject`；各小组独有的信息放入 `meta_data`。

## 文件说明

| 文件 | 用途 |
| --- | --- |
| question.simple.template.json | 单题空白模板，复制后填写 |
| questions.simple.examples.json | 单选、多选、填空、简答四种题型示例，以 JSON 数组保存 |
| questions.simple.examples.jsonl | 相同的四条示例，一行一道题，适合批量收集 |
| README.md | 字段说明与填写规则 |

所有示例均为人工构造，非真实高考题；年级仅用于展示字段格式。

## 统一模板

```json
{
  "question_type": "single_choice",
  "question": "",
  "img_url": null,
  "choices": {},
  "answers": [],
  "grade": null,
  "subject": "",
  "source": "",
  "source_url": null,
  "meta_data": {}
}
```

模板中的空题干、空答案等是待填写占位内容，不代表有效题目。

## 字段说明

| 字段 | 类型 | 填写规则 |
| --- | --- | --- |
| question_type | string | single_choice 单选、multiple_choice 多选、fill_blank 填空、short_answer 简答 |
| question | string | 完整题干，包含作答所需材料；可以包含 Markdown 与 LaTeX |
| img_url | string / null | 图片相对于数据集根目录的路径，如 images/001.png；无图填 null |
| choices | object | 选项编号到内容的字典，如 {"A":"1","B":"2"}；填空、简答题填 {} |
| answers | array[string] | 选择题填写正确选项编号；填空、简答题填写可接受的完整候选答案 |
| grade | integer / null | 小学 1–6，初中 7–9，高中 10–12；未知填 null |
| subject | string | 学科名称，如语文、数学、英语、物理 |
| source | string | 来源说明，尽量包含年份、地区、试卷名和原题号 |
| source_url | string / null | 原始来源链接；没有链接填 null |
| meta_data | object | 各小组独有的附加信息；没有附加信息填 {} |

## 答案填写规则

- 单选题：answers 恰有一个正确选项编号，例如 `["B"]`。
- 多选题：answers 包含全部正确选项编号，例如 `["A", "C"]`，表示 A、C 都正确；不得重复，顺序不影响含义。
- 选择题的答案编号必须存在于 choices 中。
- 填空、简答题：answers 中每一项都是一个可接受的完整答案，候选之间是“或”的关系。例如 `["x = ±1", "x = 1 或 x = -1"]`。
- 多空题：按题干空位顺序保存整题答案，例如 `["2；3"]`。不要用 `["2", "3"]` 表示两个空，因为这会被理解为两个候选整题答案。
- 如需分别记录每个空的答案，可在 meta_data 中增加 answer_slots。例如：

```json
{
  "answer_slots": [
    {"slot_id": "blank_1", "answers": ["2"]},
    {"slot_id": "blank_2", "answers": ["3"]}
  ]
}
```

## 小组自定义信息

下面是 meta_data 的填写示例；字段由小组按需选择，同一小组内保持一致：

```json
{
  "group_name": "第一组",
  "year": 2025,
  "paper_name": "某地区模拟试卷",
  "question_number": "12",
  "knowledge_points": ["函数"],
  "explanation": "本题解析"
}
```

多张图片也可在 meta_data 中增加 img_urls 数组，顶层 img_url 保留主图。图片路径统一使用 `/`，不使用绝对路径或 `..` 路径段。

## 保存约定

- 使用 UTF-8 编码、标准 JSON 双引号，不添加注释或尾随逗号。
- JSON 文件批量保存时使用数组；JSONL 文件每行保存一个完整 JSON 对象，不添加外层数组。
- question、question_type、subject、source 应为非空字符串；answers 至少包含一个非空字符串。
- 未知年级或缺失链接、图片填 null；空字典使用 {}，空列表使用 []。
- JSON 字符串中的 LaTeX 反斜杠需要转义，例如 `"\\frac{1}{2}"`。
