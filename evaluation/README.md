# 初中理科模型评测目录

本目录将三科统一数据、模型输入图片、离线题库预览和评测脚本放在一起。整份 `evaluation` 目录复制给队友即可使用，不依赖原电脑的绝对路径，也不需要保留仓库中的物理、生物原始交付目录。

目前模型服务商、模型名称和网络调用函数均留空。可以直接进行数据校验和评测流程预演；接入真实模型后才能生成预测和准确率。

## 1 从哪里开始

### 只想看题目和图片

双击本目录的 **题库预览.html**，选择 Edge 或 Chrome 打开。可以离线按学科、题型、图片状态筛选，搜索题目ID、题干、选项和知识点。每页10题，点击图片放大，展开查看答案、解析及来源。首次打开约60余MB的文件需要稍等。

HTML内部已包含题目和图片，不需要启动服务器或自行解析路径。它是浏览副本，不是正式模型输入来源。页面上的图片数量可能与下方评测资产文件数不同：同图去重及WMF转换可能合并资产，但每题的图片引用保持对应关系。

### 要写脚本或开始评测

读取 **data/items.jsonl**。每行是一道题的JSON对象，图在 **assets/**。题目里的 `assets[].path` 一律相对于本 `evaluation` 目录。不要从HTML中重新提取数据，也不要把本地路径直接当作云端模型可以访问的URL。

先在终端进入本目录：

```powershell
cd E:\Educational-LLM-Benchmark\evaluation
python scripts/validate.py
python scripts/run_eval.py --dry-run
```

队友解压或克隆到其他位置时，替换第一行即可。脚本会依据自身位置定位数据，从其他工作目录运行时默认数据和图片路径仍然有效。

## 2 文件结构

```text
evaluation/
├── README.md                     当前使用说明
├── requirements.txt              依赖说明 预演只需Python标准库
├── 题库预览.html                  离线看题 图片内嵌
├── config/
│   └── model.example.json         空模型配置模板
├── data/
│   ├── items.jsonl                正式脚本读取的统一题表
│   └── package_manifest.json      数量 原始输入和打包数据哈希
├── assets/
│   └── <sha256>.png 或 jpg        按内容哈希命名的题图
├── scripts/
│   ├── common.py                  读题 图片定位 输入构造 答案解析
│   ├── validate.py                字段 图片哈希及已知切分组校验
│   ├── run_eval.py                预演和接入后的逐题评测流程
│   └── model_adapter.py           待实现的唯一模型调用入口
└── results/                       运行产物 默认不纳入Git
```

`assets/`是实际图片文件，`data/`是题目与图片的关联记录。两者一起交给脚本。`题库预览.html`仅供人浏览，可以单独分享。

## 3 当前包含哪些数据

| 学科 | 题型 | 数量 | 这份数据的来源范围 |
|---|---|---:|---|
| 物理 | 单选 | 1200 | 68题直接来自官网试卷 1132题来自已购本地合集 |
| 化学 | 单选 | 1489 | 公开HTML练习页中已自动配对答案的候选题 |
| 化学 | 多选 | 46 | 公开HTML练习页明确声明的多选题 |
| 生物 | 单选 | 1000 | 本地精品解析DOCX语料构建的交付版本 |
| 总计 | 选择题 | 3735 | 统一格式池 尚非全量内容验收完成的数据集 |

化学官方卷OCR候选、待补答案表和剔除表不在本次范围。生物采用本次实际DOCX交付版本，不能继续混用此前PPT中的爬虫767题加人工233题口径。

原统一题表引用958个不同路径。本目录将相同内容复用，并将36个WMF等旧格式图片文件转为浏览器和常见视觉接口支持的PNG，最终包含924个资产文件。转换图像格式不等于修复题面、裁图边界或图片语义。

仍有54道需图但无可靠图片的记录。脚本会在调用前排除，并保存ID及原因；其余风险标签不自动删除。全量字段 `review_status` 仍为 `unverified`，可以用于流程联调，但正式结论前应完成负责人批准的数据验收与测试集冻结。

## 4 一条数据代表什么

当前一条记录是一道可独立评分的选择题，不是一套试卷，也不是一张图片。`item_id`是统一唯一标识，`legacy_id`保留旧题号，例如物理 `physics:phy-0001` 对应旧ID `phy-0001`。这样原模型回答还能映射回题目。

同一套卷可以有多条记录，通过 `paper_group`关联。共用阅读材料通过 `material_id`关联。近重复候选通过 `dedup_group`关联。这些分组表示不同关系，不能混成一个“重复题”字段。

### 核心字段

| 字段 | 类型 | 含义 |
|---|---|---|
| schema_version | string | 本目录为junior_science.evaluation.v1 |
| item_id legacy_id | string | 统一ID和原始ID |
| subject | string | physics chemistry biology |
| question_type | string | single_choice或multiple_choice |
| stem | string | 题干 原样保留 |
| options | object | 选项字母到文本的映射 不重排选项 |
| answer | string | 单选如C 多选如ACD 仅用于本地评分 |
| explanation | string | 来源解析 未提供时为空字符串 |
| shared_material material_id | string或null | 共享材料及关联ID |
| assets | array | 当前题目关联的图片 可以为空数组 |
| has_image | boolean | 是否绑定了图片 不代表图片必要性已人工确认 |
| image_role | string | image_required image_assistive text_sufficient unknown |
| image_role_method | string | 旧规则判断等标签方法 |
| source_id source_type | string | 原来源集合ID及类型 |
| paper_id paper_group | string | 具体来源单元及切分分组 |
| paper_title source_url original_qno | string或null | 卷名 链接 原题号 |
| source_locator | object | 原文件 页码 备注及未取得的原件哈希 |
| year region grade | integer或string或null | 年份为整数或null 地区年级为字符串或null |
| domain topic knowledge_points | string或array | 领域 主题 知识点标签 |
| cognitive_level | string或null | 原认知要求标签 不等于学生实测难度 |
| difficulty | object | 难度值与方法 无标签时为null |
| split | string或null | 保留物理dev test recent 生物化学尚未划分 |
| review_status legacy_status | string或null | 当前未验收状态与原状态 |
| risk_flags | array | 已记录的数据质量问题 |
| content_hash | string | 原统一版本精确指纹 本次仅迁移资产时保留 用于追溯而非新文件校验 |
| legacy_record | object | 原记录备份 可能仍含旧路径 不用于本目录图片定位 |

### assets数组怎样用

每张图保存 `asset_id`、`path`、`sha256`和`placement`。打包后路径类似 `assets/<哈希>.png`，哈希对应本目录实际文件。`original_path`和`original_sha256`保留旧位置及原文件哈希，便于追溯。不要用备份字段替代当前 `path`。

- `placement=stem`：题干配图，放在题干后。
- `placement=options_group`：包含多个选项的组合图，整体提供给模型，不能假装已经拆成A到D。
- `placement=inline`：生物题内图片。`legacy_token`如`[[IMG1]]`与题干或选项内占位符对应，输入构造时在该处插入图片。
- `placement=question_crop`：化学原题裁图，可能包含题干和选项，按附图提供。裁图正确性仍需复核，尤其不能混入其他题或答案解析。

一题可以有多张图；多题可以共用一个哈希资产。`source_preview`等字段可能指向未打包的来源证据，不是本目录的模型输入图片。模型图片定位仅使用 `assets[].path`。

## 5 校验和流程预演

`validate.py`检查题目ID、题干、选项、答案合法性，逐图检查文件与SHA-256，并检查已标split的同卷、重复组、材料组是否跨切分。它无法证明原答案正确、题图语义准确，也无法证明空split题已完成划分。

默认报告是 `results/validation.json`。缺图和未验收作为警告，结构错误会返回非零退出码。

```powershell
python scripts/validate.py
python scripts/run_eval.py --dry-run --subject physics --limit 20 --out results/physics-smoke
python scripts/run_eval.py --dry-run --subject biology --out results/biology-check
python scripts/run_eval.py --dry-run --subject chemistry --out results/chemistry-check
```

全量预演：

```powershell
python scripts/run_eval.py --dry-run --out results/all-check
```

预演将生成：

- `requests_preview.jsonl`：待发送内容预览，图片暂为本目录相对路径，方便人工检查，不含答案和解析。
- `excluded.json`：排除题号和原因。
- `summary.json`：筛选数、可调用数、排除数和分科数量。accuracy为null。

预演不读取密钥、不请求模型、不生成假预测。已非空的输出目录会被拒绝覆盖，请每次换目录。`--limit`截取筛选后的前N题，排除缺图后实际可调用题数可能少于N。

## 6 哪里接入模型

复制 `config/model.example.json` 为本地配置，填写provider、model和base_url等，并通过环境变量设置密钥。接着只实现 **scripts/model_adapter.py中的call_model(request, config)**。

函数返回最终答案文本，例如 `C`或`ACD`。如果服务商单独返回推理内容，适配器只返回最终回答，不把推理内容拼到最终答案里。具体推理模式、图像限制和重试策略需要在接入时确认并保存。

`common.build_request(row, embed=True)`构造包含text与image_url的消息，图片编码为data URL；模型接口若使用不同协议，在适配器转换。不将本机路径发送给云服务。输入构造使用白名单，只选取题干、选项、共享材料和图片；答案、解析、认知标签、难度和来源记录均不发送。

接入并核验后，才运行下面的命令；当前未实现调用时会明确报错：

```powershell
python scripts/run_eval.py --config config/model.local.json --subject physics --split test --out results/model-test-v1
```

真实运行保存 `results.jsonl`中的原始最终回复、解析结果、标准答案、正确与否和技术错误类别，并输出总体及分科、题型成绩。答案仅在本地评分后写入结果文件。

当前评分采用严格规则：单选为完整字母，多选为无重复字母集合；`CA`与`AC`等价，解释性长回答、重复字母或非选项字母无法解析并计错。技术失败默认计错、无自动重试；改变规则需新版本记录。缺图题先排除，不纳入准确率分母，报告中单列。没有有效样本时准确率为null。

## 7 数据划分与正式使用边界

默认不传 `--split`会遍历整个数据池，只适合联调。物理保留既有dev/test/recent，生物和化学当前split为空。不要给三科统一传test后误以为评测了全部三科。

训练前需按试卷、共享材料、近重复关联组统一冻结划分，再分别导出训练、验证和测试文件。不要把3735题全部训练后再在同一批题上报告成绩。原物理1080题结果与新划分结果分开保存。

所有已提供图片会随题目输入。图文题与纯文本题的组间分差不等于去图对照实验。图片作用和标签未统一人工校准前，不据此推断严格的视觉因果效果。

## 8 如何维护与重新生成

原始统一题表仍在仓库根目录 `data/unified/full/items.jsonl`。本目录是便携评测副本，将图片移到单一assets目录并转换了浏览器不支持的旧格式。修改正式数据时先更新上游、重新校验，再从仓库根运行：

```powershell
python scripts/build_preview_package.py
python scripts/build_evaluation_directory.py
python evaluation/scripts/validate.py
```

前两条构建命令需要Pillow处理WMF等文件格式；旧格式转换依赖本机图形解码支持，已打包后的评测不需要Pillow。本目录中普通JSONL读取、校验和dry-run只依赖Python 3.10+标准库。API接入后自行在requirements.txt补齐并固定相应SDK版本。

`package_manifest.json`记录上游和打包数据的SHA-256以及数量。重新生成会覆盖本目录数据与预览，不改原数据、不自动清除旧资产、不修改原评测成绩。更新预览前先完成上游预览生成，避免浏览副本与题表不同步。

分发时复制整个evaluation目录；只看题可单独发送HTML。所有路径均按本目录为根解析。密钥配置和运行结果默认不提交仓库。此处完成本地整理，提交推送另按团队流程执行。
