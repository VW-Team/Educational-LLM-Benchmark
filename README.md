# mT5-small 期末基线

人工智能实训 · 2.1 二次预训练与 2.2 基础微调 · `final-mt5-baseline`

**对比使用 `dev-02` 和 `test-02`。** 2.3 从二次预训练权重开始做改进与消融。2.4 复现其他架构时，可单独使用题库和评分接口。各自建立实验副本，保留基线原件。

[基线成绩](#基线成绩) · [文件与环境](#文件与环境) · [新建实验](#新建实验) · [生成与评分](#生成与评分) · [比较与交回](#比较与交回)

## 基线成绩

| 指标 | 开发集 dev-02 | 测试集 test-02 |
|---|---:|---:|
| 单选准确率 | 260 / 941 | 2,538 / 9,587 |
| 多选集合完全匹配率 | 2 / 13 | 17 / 147 |
| **选择题合并准确率** | **27.46%** | **26.25%** |
| **填空严格 EM** | **6.52%** | **6.87%** |
| **填空字符级 BLEU-1** | **0.0254223** | **0.0049203** |
| 三题型宏平均 | 16.51% | 14.97% |
| 总体准确率 | 26.50% | 25.74% |
| 有效作答 / 应测 | 1,000 / 1,000 | 9,996 / 9,996 |

基座为 [Google mT5-small](https://huggingface.co/google/mt5-small/tree/73fb5dbe4756edadc8fbe8c769b0a109493acf7a)。二次预训练使用 9,999 道训练题的题干与选项，遮盖约 15% 的词元。两支模型分别从同一份 `pretrain.pt` 开始微调。选择题使用第 3 轮的 `choice.pt`，填空使用第 6 轮的 `fill.pt`。按题型固定分派，输入上限为 1,024 个词元。

开发集没有多空题。测试集 147 道多选均输出 BD，33 道多空均未整题答对。高覆盖率受格式约束帮助。比较时请同时报告正确数和分母。

[开发集汇总](基线/评测/dev-02/summary.json) · [测试集汇总](基线/评测/test-02/summary.json) · [测试配置](基线/评测/test-02/config.json) · [权重指纹](权重/weights.json)

## 文件与环境

三份自训权重合计约 3.60 GB。请安装 Git 和 Git LFS，在 PowerShell 中执行以下命令。克隆后直接在仓库根目录操作。

~~~powershell
git lfs install
git clone --single-branch --branch final-mt5-baseline https://github.com/VW-Team/Educational-LLM-Benchmark.git final-mt5-baseline
Set-Location final-mt5-baseline
git lfs pull
~~~

已克隆仓库的同学请先将旧实验备份到仓库外，再在仓库根目录执行 `git switch final-mt5-baseline`、`git pull --ff-only` 和 `git lfs pull`。

开始实验前，在仓库根目录执行一次以下命令，让本地 Git 忽略实验副本、评分键和测试原始输出。

~~~powershell
Get-Content -Encoding utf8 基线/.gitignore | Add-Content -Encoding utf8 .git/info/exclude
~~~

| 目录 | 用途 |
|---|---|
| `基线/代码`、`基线/配置` | 训练、推理、评分程序和分词器 |
| `基线/训练记录`、`基线/评测` | 每轮指标、选模记录、推理配置和封存信息 |
| `工具` | 校验文件、创建实验、比较共同有效题 |
| `权重` | 权重索引及三份 FP32 参数文件（Git LFS） |
| `mT5微调数据` | 课程发放的 train、dev、test 和预处理统计 |

在 README 所在目录打开终端。校验只需要 Python 3.10 或更高版本的标准库。

~~~powershell
python 工具/校验交接.py
~~~

校验程序会检查文件指纹、逐题复算开发集，并核对测试集已有得分的汇总。若 .pt 文件只有几百字节，请在仓库内执行 `git lfs pull` 后重新校验。测试评分键和原始测试预测由评分端单独保管。

**复现 2.1 时才需要另行下载官方基座。** 2.3 可直接从交接包中的 `pretrain.pt` 开始微调，2.4 可直接使用数据和评分工具。

若要重跑二次预训练，请在实验副本中[下载 Google mT5-small 原始权重](https://huggingface.co/google/mt5-small/resolve/73fb5dbe4756edadc8fbe8c769b0a109493acf7a/pytorch_model.bin)，保存为 `权重/base/pytorch_model.bin`。也可以在副本根目录运行 `python 基线/代码/fetch_base.py`，脚本会下载固定版本并按[官方文件信息](基线/配置/权重来源.json)校验 SHA-256。

## 新建实验

以下四条命令按需选一条。每次使用新的实验名，结果写入 `实验/<实验名>`。创建副本不会启动训练。

| 任务 | 在根目录执行 | 复制到副本的权重 |
|---|---|---|
| 2.3 只重做选择题 | `python 工具/新建实验.py s23c choice` | pretrain.pt、fill.pt |
| 2.3 只重做填空 | `python 工具/新建实验.py s23f fill` | pretrain.pt、choice.pt |
| 2.3 重新微调两支 | `python 工具/新建实验.py s23b both` | pretrain.pt |
| 2.4 接入独立模型 | `python 工具/新建实验.py s24a external` | 无，仅准备数据及评分工具 |

### 2.3　改进与消融

下面以 `s23c` 为例。原训练使用 Windows、Python 3.14、PyTorch 2.11.0+cu128、Transformers 5.5.0 和 RTX 4070 SUPER 12 GB。模型训练和推理使用 CUDA。每份权重约 1.2 GB。

~~~powershell
Set-Location .\实验\s23c\基线
$env:PYTHONUTF8='1'
$env:EDU_DATA=(Resolve-Path '..\mT5微调数据').Path
$env:EDU_WEIGHTS=(Resolve-Path '..\权重').Path
python -m pip install -r 代码/requirements.txt
python 代码/check_format.py
~~~

在副本中实现本组改动，再运行 `python 代码/finetune.py choice`。其他模式相应改为 `fill` 或 `both`。仅改一支时，另一支按原分工参与整轮推理。只改变推理方法时可读取原选择和填空权重，将结果另存为独立轮次。

[模型加载与训练](基线/代码/core.py) · [微调与选轮](基线/代码/finetune.py) · [解码规则](基线/代码/decode.py) · [推理与封存](基线/代码/infer.py)

原 `infer.py` 会核验开发集重载结果是否与选轮记录一致。改变解码方法时，须用新方法的开发记录核验，并同步更新模型标识、版本、参数说明与 run_id。

### 2.4　论文复现与对比（选做）

按课程模板选择近 3 年内一篇顶会论文，记录论文链接、代码版本、复现范围及与原方法的差异。在 `实验/s24a` 中使用自己的模型，保留题号、选项与空位顺序。原论文数据集的结果与本组同题结果分开报告。

## 生成与评分

1. 训练只用 train，开发调试只用 dev。输入为 prompt，target 单独用于监督。新建实验时，工具由 dev 的监督标签生成开发评分文件。该批开发集每空仅有一个参考写法。
2. 为每轮保存 `config.json`，包含 model_id、model_version、run_id、split 和 config。将模型原始输出按题写入 UTF-8 的 `raw.jsonl`，每行至少包含原题 id 和字符串 raw。可参照[开发集配置](基线/评测/dev-02/config.json)。
3. 独立模型将上述两份文件放到 `实验/s24a/dev`。从交接根目录运行下列示例，文件名与实际模型和轮次保持一致。

~~~powershell
Set-Location .\实验\s24a
python 基线/代码/score.py --data mT5微调数据 --split dev --config dev/config.json --raw dev/raw.jsonl --out dev/Predictions_s24a_dev-01.json
~~~

4. 冻结配置后再推理测试集。提交全部 9,996 个 ID，包括无效状态。4 道暂缓题不计漏答。先封存原始答案再由评分端计分，不拼接不同轮次预测。

多选按集合完全匹配。填空按空位顺序整题判分，字符级 BLEU-1 逐空对齐并按语料统计。宏平均对单选、多选和规范化填空得分等权。本轮严格 EM 与规范化 EM 相同。数学等价、容差和单位仍待统一，学段和学科统计依赖课程组映射。

## 比较与交回

从交接根目录运行。可传入多份同一划分的完整已计分文件，工具自动加入对应的 2.2 基线。

~~~powershell
python 工具/共同有效题对比.py 实验/s24a/dev/Predictions_s24a_dev-01.json --out 实验/s24a/dev对比.json
~~~

比较时同时列出共同有效题数、各轮缺失数和同题得分。交集变化时，严格 EM 和 BLEU-1 交由评分端按相同范围重算。测试逐题得分仅供方案冻结后的汇总。

- **2.3** 交回基线、改进、消融的差异表，注明控制条件和复用的结果。
- **2.4** 交回论文出处、复现设置、实际差异和同题比较结果。
- **两位共同交回** 每轮配置、运行命令、原始输出、已评分 JSON、结果表和报告正文。
