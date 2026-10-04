# 初中化学数据采集

本目录用于收集初中化学真实题目，并保留从公开来源到正式测试集的完整证据链。第一阶段以客观选择题为主；所有题目必须来自真实公开试卷或获得授权的平台导出，不能手工编写或由模型改写。

## 目录

```text
data/chemistry/
├── README.md
├── sources.csv                 # 一套试卷或一个来源一行
├── chem_items_candidate.csv    # 一道候选题一行
├── config/public_sources.json   # 可采集公开来源的白名单
├── scripts/fetch_public_exams.py# 官方公开附件采集器
├── raw_sources/                # 原始公开网页或 PDF，仅本地保存
├── assets/                     # 题图、表格、装置图，仅本地保存
└── audit/                      # 后续保存去重与人工复核记录
```

原始 PDF、题图和尚未核验的批量题目不提交到仓库；其路径、哈希和来源信息记录在 CSV 中。

## 五步采集法

### 1 建立来源台账

先在 `sources.csv` 登记一套公开试卷或一个获得授权的平台导出。优先教育部门、教育考试机构、政府门户和学校官网的公开试卷，记录题目页与答案页的链接、年份、地区和下载日期。

第一批可从以下官方公开来源开始：

- 江西省 2025 年初中学业水平考试公开页：<https://jdz.gov.cn/zwzx/ztbd/ggqsydw/gzdt/t1031780.shtml>
- 福建省 2019、2022--2026 年初中学业水平考试试题与参考答案（2019 年为官方公开 RAR，其余从公开页附件进入）：<https://jyj.fuzhou.gov.cn/zwgk/cswz/fzygzz/zlxz/201906/t20190623_2922791.htm>、<https://jyj.fuzhou.gov.cn/zwgk/cswz/fzygzz/zlxz/202206/t20220627_4386935.htm>、<https://jyj.fuzhou.gov.cn/zwgk/cswz/fzygzz/zlxz/202306/t20230626_4626661.htm>、<https://jyj.fuzhou.gov.cn/zwgk/cswz/fzygzz/tzgg/202406/t20240621_4847383.htm>、<https://jyj.fuzhou.gov.cn/zwgk/cswz/fzygzz/zlxz/202506/P020250621484775049990.pdf>、<https://jyj.fuzhou.gov.cn/zwgk/cswz/fzygzz/tzgg/202606/t20260623_5337122.htm>
- 山东省教育招生考试院 2025 年化学试题分析公开样稿：<https://www.sdzk.cn/NewsInfo.aspx?NewsID=6936>
- 广西壮族自治区招生考试院 2023 年化学试卷结构及参考样卷：<https://www.gxeea.cn/gallary/upload_images/1013_28875_1674027516429.pdf>

江西页面当前因站点 TLS 证书异常可能被安全校验拒绝，采集器不会关闭证书校验。可先使用福建教育局的公开 PDF 跑通流程，再等待江西站点修复证书后采集。

### 2 抽取候选选择题

在 `chem_items_candidate.csv` 中一题一行录入题干、选项、原题号、页码和题型。化学以单选为主；多选只在真实来源稳定出现、答案可核验时收录。图像题必须同步保存原图，并填写 `image_required`。

### 3 配对官方答案

每道候选题必须能对应一个可核验答案。答案来自同卷官方答案 PDF 时填写 `official_answer_pdf`；无法确定时将 `correct_answer` 留空并把 `collection_status` 标为 `pending_answer`，不能自行猜测。

### 4 保存来源证据

每题必须保留 `source_id`、原题号、原始文件页码和来源 URL。原 PDF 保存到 `raw_sources/`，题图保存到 `assets/`，文件哈希填入 `sources.csv`。不要绕过登录、验证码、付费墙或私有接口。

### 5 暂标课程主题

第一轮只暂标一个课程主题，例如“物质的变化与转化”。完成每科约 30 道题的双人试标后，再填写主知识点、次知识点和认知难度。知识点以教育部《义务教育化学课程标准（2022年版）》为依据：<https://www.moe.gov.cn/srcsite/A26/s8001/202204/W020230605524875861384.pdf>。

## 状态值

- `candidate`：内容已录入，尚未核验。
- `pending_answer`：缺少可核验答案。
- `checked`：题面、选项、答案已复核。
- `accepted`：进入锁定候选集。
- `rejected`：排除；必须在 `notes` 中写明原因。

## 先做什么

第一周先以已跑通的福建真题、山东公开试题分析样稿和广西官方参考样卷做校准：截至 2026-10-04，福建 2019--2026 年真实历年卷与广西官方参考样卷共自动得到 **208 道**带官方答案的候选题（选择题与主观小问），另有 24 道因版式解析或答案小问未能自动对齐而标为 `pending_answer`。山东分析样稿与广西样卷都必须和真实历年卷分开标记来源性质；先检查字段、图像、答案配对和知识点口径，再扩大到多地区、多年份。

### 200 题试运行口径

本轮的 200 题是**流程试运行目标**，不是课程要求的 2,000 题正式规模：先积累 200 道“原卷页图 + 题干/选项 + 官方答案 + 来源哈希”齐全的 `candidate`，再做双人复核、去重和知识点标注。`candidate` 不等于正式测试题；只有复核后才能进入 `accepted`。

当前已完成 208 道可追溯候选题的试运行目标。下一批不应只重复增加同省份真题，而要优先补齐不同省份的真实历年卷；公开参考样卷/试题分析样稿只能单独分层，不能和真实卷混合汇总。

## 自动采集

先运行试采集，确认即将下载的公开附件：

```powershell
python data/chemistry/scripts/fetch_public_exams.py --source SRC_FJ_2025_CHEM --dry-run
```

确认后执行实际下载：

```powershell
python data/chemistry/scripts/fetch_public_exams.py --source SRC_FJ_2025_CHEM
```

脚本只处理 `config/public_sources.json` 中的白名单页面；会检查 robots.txt、使用固定访问间隔、仅下载页面已经公开链接的附件，并记录下载 URL、哈希和本地文件名。要添加一个新地区时，先人工确认其页面公开、附件完整且站点允许采集，再在配置文件增加来源记录。

### 多省份批量运行

来源配置中的 `batches` 是可审计的省份批次。先做一次不下载的发现与安全检查：

```powershell
python data/chemistry/scripts/fetch_public_exams.py --batch multi_province_chemistry --dry-run
```

确认后执行批量下载：

```powershell
python data/chemistry/scripts/fetch_public_exams.py --batch multi_province_chemistry
```

也可以只取真实考试卷，或临时组合多个来源：

```powershell
python data/chemistry/scripts/fetch_public_exams.py --batch official_chemistry_exams_only
python data/chemistry/scripts/fetch_public_exams.py --source SRC_FJ_2025_CHEM --source SRC_GX_2023_CHEM_SAMPLE
```

批次会逐个来源执行；一个来源因 robots、TLS 或附件异常失败时，其他来源仍会继续。每次运行的成功/失败/跳过统计仅保存在本地 `audit/batch_run_summary.jsonl`，不会提交原题或原始文件。已下载的文件默认跳过，只有明确传入 `--refresh` 才会重新下载。`--all` 会处理全部白名单来源，应只在审阅配置后使用。

当前已配置并跑通 OCR 的官方化学卷为 `SRC_FJ_2019_CHEM` 至 `SRC_FJ_2026_CHEM`（其中 2019、2022--2026 年已完成主观小问抽取），以及 `SRC_GX_2023_CHEM_SAMPLE`（广西官方参考样卷，非真实历年卷）。运行时只需替换 `--source` 的值；每套卷的题目页、答案页、渲染精度与必要的答案格回退 OCR 都记录在白名单配置中。OCR 会优先读取 `audit/download_manifest.csv` 中已登记的文件，避免本地缓存里同名的旧文件被误用。

福建首个文件是扫描型 PDF（83 页、无可用文本层）。它已作为可追溯的原始数据保存；下一步应以原页图为依据加入中文 OCR、题号/选项解析和官方答案配对。OCR 的结果只能进入 `candidate`，不能跳过复核直接进入测试集。

## OCR、题目解析与答案配对

安装一次本地 OCR 依赖（不上传试卷）：

```powershell
python -m pip install -r data/chemistry/scripts/requirements-ocr.txt
```

先查看配置页范围，再运行：

```powershell
python data/chemistry/scripts/ocr_extract_chemistry_items.py --source SRC_FJ_2025_CHEM --dry-run
python data/chemistry/scripts/ocr_extract_chemistry_items.py --source SRC_FJ_2025_CHEM
```

脚本会将指定试卷页渲染为本地页图，对页图进行中文 OCR，保存每条 OCR 文本的坐标与置信度，并解析选择题的题干、A--D 选项和官方答案。它同时支持常见的“题号—答案”横向表格配对；结果保存在 `ocr/<source_id>/`：`candidates.csv` 是待复核题表，`ocr_lines.jsonl` 是 OCR 证据，`run_manifest.json` 记录运行参数和答案配对结果。任何选项不完整、官方答案缺失或 OCR 异常的题目都会标记为 `pending_answer`，不得直接并入正式测试集。

### 主观题小问抽取

主观题按“原大题号 + 原小问号”切分，保留题目页、官方答案页及 OCR 文本；不是根据标准答案手工编写题目。对已配置的来源运行：

```powershell
python data/chemistry/scripts/ocr_extract_constructed_items.py --source SRC_FJ_2026_CHEM
```

输出为本地 `ocr/<source_id>/constructed_candidates.csv`。只有题目小问与官方答案小问均成功匹配时才标记为 `candidate`；未匹配的行均为 `pending_answer`。2019 年来源为教育局公开的 RAR，采集器会记录压缩包哈希，并且只在其中恰好存在一个 PDF 时自动抽取该 PDF；否则停止而不任意选择文件。
