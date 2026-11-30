# 初中理科题目数据集

本数据集包含物理、化学、生物各 1000 道，共 3000 道，采用本周所发新版 JSON 收集模板。

- `data/questions.jsonl` 为 UTF-8 编码，每行一道题，可按 `subject` 读取分科题目。
- `assets/` 存作答图，`explanation_assets/` 存解析图。多张作答图可从 `meta_data.img_urls` 读取。
- `raw_sources/` 存题目实际引用的原件。物理 PDF 和 DOCX 同在 `raw_sources/physics_originals/`。
- 图片和原件均使用相对于本目录的路径。PDF 页码从文件第 1 页开始计数。
- `manifest.json` 记录题量和交付文件的 SHA-256。

## 当前化学修订状态（2026-11-29，以本节为准）

当前28条修订记录均有完整题面文档页；其中最后1道补写方程式解析待核题已换为2021徐州第7题（实验方案评价，答案B），新题原卷题面、答案及解析在公开副本第4页，题图已入assets和meta_data.img_urls，含答案原页只供审核。原记录和旧ID已归档，当前题面待核、解析原文待核清单均为空。

新题与最终其余999道化学题比较题干、选项及换序签名，并检查最近候选，未发现重复。替换保留实验方案评价主题，但从除杂/离子检验调整为鉴别、配液和证据评价，暂标L2，不声称完全等难。此前9题原页处理记录见../review-20261129/nine-original-pages/README.md，最新一题见../review-20261129/final-solution-replacement/README.md。

当前总表raw_sources/chemistry_added_four/current-28-revision-records.json；题面待核清单raw_sources/chemistry_revision_audit/pending-original-pages.json及解析待核清单raw_sources/chemistry_added_four/pending-solution-pages.json均为空。这里包含原卷、原始讲义和汇编的公开副本页，不是全部题目的官方原件认证，更不是化学1000题或三科53条的全量专家核验。三科各1000、总3000；原评测数据和结果不覆盖。以下为历史过程。

## 历史修订过程

以下为分阶段历史记录，当前状态以上节为准。

## 本地来源复核 2026-11-29

化学24条人工修补或来源异常题已完成来源证据分流，12条添加阻断标记；详情见 ../review-20261129/README.md。文字匹配不等于原件图像与公式核验。旧评测和训练划分属于历史版本，不能直接代表本包。

## 两道化学题替换

原复核编号06、09因完整替代来源未找到，已换为同知识范围的新采集题并使用新ID。各与替换前1000道化学题查重，未发现完全重复、选项换序重复或人工检查的近似重复；三科仍各1000题。详情见 ../review-20261129/alternative-six/two-question-replacement/README.md。原网页缓存新增于raw_sources/chemistry_replacements。难度L2仍为暂定标注。旧划分及旧模型分数不代表替换后版本。

## 五题核验补充

02、03、04、07新增来源与题面预览，03明确保留原站答案解析来源；08已更换为完整文字题，使用新ID。核验图在raw_sources/chemistry_five_review，完整证据页可能含答案，禁止作为模型题图输入。正式作答图片仍仅从img_url/meta_data.img_urls读取。详情见 ../review-20261129/remaining-six/five-question-update/README.md。三科各1000题不变。

## 第10题替换

2026-11-29：原复核编号10改为硫燃烧实验单选题（公开来源26367882第4题，答案C），采用新ID并归档旧题。与其余999题检查题干及无序选项未发现重复；化学1000题、总计3000题不变。详情见../review-20261129/remaining-six/item10-replacement/README.md。

## 第3题替换

2026-11-29：原富勒烯题替换为同来源提供题面、答案和逐项解析的碳单质辨析题（21680718第1题，答案A）。新ID、旧题归档，与其余999道化学题检查未发现重复。化学1000题、总计3000题不变。详见../review-20261129/remaining-six/item03-replacement/README.md。

## 其余12题修复与评测排除

2026-11-29：9题完成来源/配图复核及公式规范化；3题撤回缺乏原文证据的错误补写，仍暂停评测。正式存量仍3000条，不能声称全部可评测。导出时必须排除manifest.evaluation_excluded_ids，也可读取raw_sources/chemistry_blocked12_review/excluded-from-evaluation.json。完整证据图片仅供审核，禁止作为模型输入；题图仍按img_url/meta_data.img_urls读取。逐题记录见../review-20261129/blocked12-repair/README.md。

## 最后3道阻断题已替换（当前状态）

2026-11-29：此前12题复核剩余的3道阻断题已由有完整题面、答案和解析的相似题替换；旧ID归档、新ID入库，每题与其余999题检查未发现重复，含新题间比较。本轮排除清单已清空，仍为三科各1000题、总计3000条；这不等于全库独立专家认证。第三题来自七年级科学，按化学知识归类并保留真实来源年级科目。详情见../review-20261129/final-three-replacements/README.md。上节“3题暂停评测”为替换前历史状态。

## 修订证据与原卷定位复查（当前状态）

已复查化学1000条来源路径，补齐984个空来源路径；此前24条重点记录及替代题建立逐题修订记录。12条附同题公开原卷页，8条为完整来源的新替代题，4条仍待原卷页核验，保留pending_original_page。6条现存人工修补标签题均已附页。另有133条全量自动文本比对候选保留待核，不等于确认错误，未自动改答案。正式修订台账、来源文件和原卷证据见raw_sources/chemistry_revision_audit；题目输入图片仍仅从img_url/meta_data.img_urls读取。详情见../review-20261129/revision-audit/README.md。

## 深度复核更新（最新）

原卷待核4条本轮补齐2条，另2道分式题仍缺对应公开图片页，保留待核。上轮290条题号全部复核，新增补齐52条，化学当前无空题号。133条候选全部完成正文或逐项复核，修复格式/解析/来源问题，未修改标准答案。逐题结果见raw_sources/chemistry_deep_followup/results.json，报告见../review-20261129/deep-followup/README.md。上节133候选与4条原卷待核为历史状态。

## 两道分式题再次扩大检索

新增同一原卷的原创力镜像及菁优网、化学自习室等不同版本线索，并检索103份本地PDF的可提取文本。仍未取得现有两题对应的完整图片页，保留pending_original_page；未改变题目和答案。详情见../review-20261129/expanded-final-two/README.md。

## 两道原卷待核题已替换（当前状态）

2026-11-29：两道相对原子质量旧题已归档，以同知识范围且题面、答案、解析完整的新题替换。每题与其余999道化学题及彼此查重未发现重复，化学1000、三科3000不变。当前24条优先复核记录：原卷已定位14、完整来源替换10、原卷待核0。第二道来源为七年级科学，真实来源年级科目已保留；L2/L3为任务需求暂标。详见../review-20261129/last-two-replacement/README.md。此前两道检索失败及pending=2的摘要为历史状态，旧评测文件及结果未覆盖。

## 截图要求复核补充

当前28条修订记录题面原卷待核0；另有1条助手补配方程式尚未对照原解析页，已列raw_sources/chemistry_added_four/pending-solution-pages.json。该题标准答案B与来源一致，但不能把补写解析标成网页原载。资源名、原考试名、资源题号在修订总表已同步。详见../review-20261129/screenshot-recheck/README.md。


## 物理、生物来源修订复核（2026-11-29）

两科2000条原件及SHA核查通过；重点物理9条、生物29条已附文档对应页和修订数据，答案保持不变。新增2条内容修复，另确认1条既有近视解析勘误。见 [复核说明](raw_sources/physics_biology_revision_audit/README.md) 和 [38条预览](raw_sources/physics_biology_revision_audit/index.html)。来源页仅用于审计，不进入模型题图。其余记录未宣称全部精校，既有待核标记保留。

## 物理与生物难度字段（2026-11-30）

物理和生物均可从 `meta_data.content.difficulty` 读取 L1–L4。扩展字段 `meta_data.extensions.difficulty` 保留方法和标注依据。物理沿用现有标签。生物补标 141 题，新增 L1 29 题、L2 108 题、L3 4 题。这些标签来自题目任务需求规则，未用学生答对率或 IRT 标定。
