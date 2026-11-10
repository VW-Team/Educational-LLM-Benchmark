# 初中理科模型评测目录

当前版本：`science-qualified-metadata-20261108-v7`（2026-11-08）。正式数据以本目录 `data/items.jsonl` 为准，覆盖之前版本。整个evaluation目录包含数据、图片、离线预览和评测脚本，可直接交给队友使用。

## 1 当前数据及筛选规则

| 学科 | 单选 | 多选 | 合计 |
|---|---:|---:|---:|
| 物理 | 1098 | 0 | 1098 |
| 化学 | 1249 | 44 | 1293 |
| 生物 | 987 | 0 | 987 |
| 总计 | 3334 | 44 | 3378 |

本轮从3493题中移除115题：物理102题、生物11题缺少知识点/主题标签，另2道生物题缺少必需图片。缺失原因可能重叠，不能直接累加。移除ID及原因见data/removed_item_ids.jsonl；完整本地备份在仓库data/unified/qualified_release/20261108-v1/，未销毁历史原件。

保留题的题干、选项、答案、解析和图片引用没有改写。领域、主题、知识点、认知层级、难度及方法均非空。缺少公开URL或原始DOCX哈希的本地交付题不因此删除，不伪造链接或哈希。年份、地区、年级保留原值，允许为空。

通过完整性筛选不等于专家内容终审通过。规则标签仍需复核，来源答案、解析和图题匹配仍可能有语义错误；删掉无标签题可能改变知识点分布，不代表覆盖均衡。旧题预测、准确率不能直接当作当前版本结果。

## 2 数据在哪、怎么看

- data/items.jsonl：正式全科输入，一行一道题。
- data/physics.items.jsonl、chemistry.items.jsonl、biology.items.jsonl：同版本单科导出。
- data/item.schema.json：统一字段约定。
- data/package_manifest.json：数量、版本、哈希与历史记录。
- data/quality_report.json：本轮筛选与结构校验结果。
- data/removed_item_ids.jsonl：本轮移除ID和原因。
- assets/：模型输入题图；explanation_assets/：来源解析图，仅供浏览/核查。
- 题库预览.html：离线看题、图片、答案和解析，可筛选搜索，不是模型输入来源。
- scripts/：校验、输入构造、评分和模型调用占位；config/model.example.json：配置模板。
- results/：运行产物，不提交Git。

当前题表引用1024个题图文件和377个解析图文件，共1401个不同路径资产。目录保留历史未引用图片，不按目录文件总数统计当前配图。

assets[].path相对于本evaluation目录解析，复制整个目录即可，不依赖原电脑路径。云端模型不能读取本地路径，输入构造会读取文件并转换为data URL。不要用legacy_record内的旧路径定位图片。离线HTML已内嵌图片，可单独给队友看题；脚本应读JSONL。

## 3 统一数据单元与本次变化

一条记录是一道可独立评分的选择题，不是一套试卷或一张图片。本次原有核心键保持兼容，未强制修改schema_version；标注追溯信息为可选扩展。

| 字段 | 含义和当前约定 |
|---|---|
| item_id、legacy_id、subject | 唯一ID、原ID和physics/chemistry/biology |
| question_type、stem、options | 单选/多选、题干、选项映射；不重排选项 |
| answer | 单选如C、多选如ACD，仅本地评分使用 |
| explanation、explanation_assets、explanation_provenance | 来源解析、解析图和追溯，不传给解题模型 |
| assets、has_image、image_role、image_role_method | 题图和图片必要性；纯文字题assets可空 |
| shared_material、material_id、parent_item_id | 共享材料及关联关系，独立题可空 |
| domain、topic、knowledge_points | 领域、主题、知识点，本版均非空，但非全部人工确认 |
| cognitive_level | 认知要求，不等于学生实测难度 |
| difficulty | 对象，含value和method；新初标另含evidence、calibration、review_status |
| metadata_annotation_provenance | 本轮补知识点的规则、命中词、分值、暂定状态；分值不是置信概率 |
| cognitive_level_provenance | 本轮补认知层级的规则和暂定状态，仅部分记录有此字段 |
| paper_id、paper_group、original_qno、paper_title | 来源试卷、同卷分组、原题号和标题 |
| source_id、source_type、source_url | 来源集合、类型、公开网址，本地交付题网址可空 |
| source_locator | 原文件、页码/段落、原件哈希、备注；DOCX段落不等于PDF页码 |
| answer_provenance | 答案提取方法、定位和匹配状态，不表示已独立核验正确 |
| year、region、grade | 年份、地区、年级，保留原值，暂不补全 |
| dedup_group、dedup_method | 重复关联组和方法；新物理分组为精确题干+选项+资源指纹，不是语义近重复检测 |
| split | 暂为空，尚未冻结统一训练/验证/测试划分 |
| review_status、risk_flags、content_review | 审核状态、风险及已有筛查结果，不把结构校验当作专家验收 |
| rubric | 选择题可空，尚未加入主观题评分量表 |
| content_hash、legacy_record | 历史指纹和原记录备份；文件校验以manifest与资产sha256为准 |

### 难度与知识点标注

物理、生物新增difficulty.method为subject_task_demand_surface_rule_v1_not_student_calibrated。L1直接识记、L2单步应用/图示判断、L3多线索分析、L4实验方案/变量控制，均为候选标签。脚本根据表面词语粗判，不理解完整解题过程；calibration为uncalibrated，review_status为provisional_rule_label。

化学保留chemistry_task_demand_rule_v2_not_student_calibrated。三科虽然同用L1—L4名称，尚未跨科校准，不能直接比较；没有学生作答数据，不是答对率分层，也不是IRT。

补知识点复用队员已有知识点体系，保留命中词和暂定状态，可用来源解析辅助标注；这些信息不传给解题模型。规则补标不等于人工内容终审。

### 生物来源定位

生物source_locator新增delivery_file、delivery_sha256，指向交付JSONL，不是原始DOCX。原始DOCX未提供，raw_file_sha256仍可空。答案locator补交付文件、原文件名与原题号；answer_provenance.method为delivered_docx_extraction_not_independently_verified，original_document_available=false明确表示未核验原件。交付原件不在便携目录也不影响评测，这些字段只用于追溯。

### 图片结构

每张题图包含asset_id、path、sha256、placement。placement可为stem、inline、options_group、question_crop。生物inline图可用legacy_token对应[[IMG1]]。组合选项图整体传入，不假定已拆成A—D。original_path等仅供追溯，模型只使用当前path。解析图片与题目图片严格分开。

## 4 校验与评测

在evaluation目录运行：

```powershell
python scripts/validate.py
python scripts/test_pipeline.py
python scripts/run_eval.py --dry-run --out results/all-check-v7
```

普通读题、校验、预演仅需Python标准库。输出目录非空时换一个out目录。预演保存请求预览、排除原因与数量，accuracy为空，不调用模型、不产生假预测。

模型调用仍留空。复制config/model.example.json为本地配置，通过环境变量提供密钥，在scripts/model_adapter.py的call_model(request, config)接入模型。具体服务商、模型、推理模式、解释保留、重试和参数对齐需统一确认并记录；新增difficulty等字段不等于已开启模型推理。

输入白名单只有题干、选项、共享材料和题图。答案、来源解析、解析图、难度、知识点、来源记录均不发送。当前严格评分：单选完整字母，多选完全匹配字母集合（AC与CA等价）；重复字母、非法选项或解释性长回答解析失败计错。技术失败默认计错，无自动重试。

保留内容隔离、未确认图片绑定、缺图和答案重解析失败等排除规则。结构通过不证明科学内容或图题语义正确，review_status仍保留原状态。

## 5 数据划分与维护

当前三科split均为空，不传split遍历全池；传test不能代表评测全部题。训练前按同卷、材料、重复/同源关联组冻结划分，不逐题随机切分造成泄漏，也不要训练全部3378题后再以原池成绩作为独立测试成绩。

当前唯一正式输入为本目录JSONL。data/unified/full/、原始交付和旧预览ZIP为历史版本，不能覆盖回来。修改后同步三科导出、manifest数量和哈希，再在仓库根目录运行：

```powershell
python scripts/render_evaluation_preview.py
python evaluation/scripts/validate.py
python evaluation/scripts/test_pipeline.py
```

不要直接运行旧build_preview_package.py或build_evaluation_directory.py重建当前库，它们读取历史上游，可能恢复已移除题。manifest较早的补录、替换、cleanup等嵌套字段为历史快照，当前以顶层count/by_subject和qualified_release为准。

本轮筛选脚本为仓库scripts/publish_qualified_evaluation.py，补标脚本为scripts/repair_shared_metadata.py。脚本保留不可覆盖的审计快照，不是可随意重复执行的全量构建命令。包内quality_report和移除ID表可直接阅读；本地完整备份保留，但不要求队友下载历史大文件。
