# -*- coding: utf-8 -*-
"""生成任务1.1 Qwen3.5 五模型分析报告（Markdown / CSV / Word / PPT）。"""
import csv
import os
import sys

import numpy as np
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from pptx import Presentation
from pptx.util import Inches as PInches, Pt as PPt
from pptx.dml.color import RGBColor as PRGB

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze_qwen35 as A
from analyze_qwen35 import SIZES, ROOT, OUTDIR, FIGDIR, docs, summary, meta, expected_ids, preds

# 额外指标重算
subjects = sorted(set(x["subject"] for x in meta.values()))
subj_acc = {}
for s in SIZES:
    d = {}
    for sub in subjects:
        qs = [qid for qid in expected_ids if meta[qid]["subject"] == sub and preds[s][qid]["score"] in (0, 1)]
        d[sub] = sum(1 for qid in qs if preds[s][qid]["score"] == 1) / len(qs) if qs else None
    subj_acc[s] = d
subject_order = sorted(subjects, key=lambda sub: np.mean([subj_acc[s][sub] for s in SIZES]))
stage_acc = {st: {} for st in ["初中", "高中"]}
for st in ["初中", "高中"]:
    for s in SIZES:
        qs = [qid for qid in expected_ids if meta[qid]["school_stage"] == st and preds[s][qid]["score"] in (0, 1)]
        stage_acc[st][s] = sum(1 for qid in qs if preds[s][qid]["score"] == 1) / len(qs) if qs else None
stage_gap = {s: stage_acc["初中"][s] - stage_acc["高中"][s] for s in SIZES}

# 与商用 Qwen 的参考对比（来自本组 9 模型评测）
COMM_REF = [
    ("Qwen3.8-Flash", "商用 API · 轻量", 0.882530, 0.596945, 0.901419, 0.465753, 0.423664, 1.86),
    ("Qwen3.7-Plus", "商用 API · 中档", 0.905462, 0.643785, 0.922812, 0.523810, 0.484733, 4.50),
    ("Qwen3.8-Max", "商用 API · 旗舰", 0.918667, 0.682351, 0.934808, 0.612245, 0.500000, 26.11),
    ("Qwen4-Max", "商用 API · 旗舰", 0.934301, 0.700919, 0.950188, 0.625850, 0.526718, 25.04),
]

def f2(x):
    return "-" if x is None else f"{x*100:.2f}%"

def fp(x, nd=2):
    return "-" if x is None else f"{x*100:.{nd}f}%"

# ---------- CSV ----------
with open(os.path.join(OUTDIR, "qwen35_analysis_tables.csv"), "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["模型", "应测", "有效", "正确", "异常", "有效覆盖率", "总体准确率", "题型宏平均(暂定)",
                "单选", "多选", "填空(暂定)", "共同有效样本准确率", "共同样本量", "异常率"])
    for s in SIZES:
        su = summary[s]; bt = su["by_type"]
        w.writerow([s, su["expected"], su["valid"], su["correct"], su["anomalies"], round(su["coverage"], 6),
                    round(su["accuracy"], 6), round(su["macro_by_type"], 6),
                    round(bt["single_choice"]["accuracy"], 6), round(bt["multiple_choice"]["accuracy"], 6),
                    round(bt["fill_blank"]["accuracy"], 6), round(A.common[s]["accuracy"], 6),
                    A.common_n, round(su["anomaly_rate"], 6)])

with open(os.path.join(OUTDIR, "qwen35_subject_stage_tables.csv"), "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["模型"] + subject_order + ["初中", "高中", "初中-高中(pp)"])
    for s in SIZES:
        w.writerow([s] + [round(subj_acc[s][sub], 4) for sub in subject_order] +
                   [round(stage_acc["初中"][s], 4), round(stage_acc["高中"][s], 4), round(stage_gap[s] * 100, 2)])

with open(os.path.join(OUTDIR, "qwen35_incremental.csv"), "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["区间", "总体准确率增量(pp)", "题型宏平均增量(pp)", "单选增量(pp)", "多选增量(pp)", "填空增量(pp)"])
    for k, v in A.incremental.items():
        w.writerow([k] + [round(v[x] * 100, 2) for x in ("acc", "macro", "single", "multi", "fill")])

# ---------- Markdown ----------
md = []
md.append("# Qwen3.5 0.8B～27B 五模型评测结果数据分析报告\n")
md.append("**任务 1.1：完成 Qwen3.5 从 0.8B 到 27B 的整体测评（结果包：王彭锐）**  \n")
md.append("分析日期：2026-12-17  \n")
md.append("数据来源：`任务1.1_王彭锐_五模型完整评测结果包.zip`（5 模型 × 9,996 题 = 49,980 条作答）\n")

md.append("## 一、核心结论（摘要）\n")
md.append(
    f"- **五模型全部完成推理**：0.8B、2B、4B、9B、27B 均在统一 9,996 道 test 题（9,587 单选 / 147 多选 / 262 填空）上完成 INT8 greedy 推理，每个模型提交 9,996 条记录，ID 完整且唯一。\n"
    f"- **规模效应显著但并非均匀**：总体准确率从 48.81%（0.8B）升至 86.51%（27B），提高 37.70 个百分点；题型宏平均（填空暂定）从 26.01% 升至 59.85%，提高 33.85 个百分点。相邻规模增量依次为 +13.51 / +13.24 / +3.39 / +7.56 个百分点（总体），4B→9B 出现明显平台期，9B→27B 再次跃升。\n"
    f"- **格式遵从性同步提升**：有效覆盖率从 93.63%（0.8B，637 条异常）升到 99.97%（27B，3 条异常）；0.8B 的 637 条异常中 574 条为格式不合规，2B 的 153 条异常中 131 条为解析失败。\n"
    f"- **题型短板突出**：单选随规模稳定提升（50.09%→88.26%）；多选题直到 27B 才明显起量（9B 21.09% → 27B 46.26%，+25.17pp）；填空（暂定规则）从 14.41% 升至 45.04%，且 0.8B/2B 在 10 空以上多空题上的有效作答正确率为 0%。\n"
    f"- **学科差异大**：数学始终最难（31.23%→70.21%），但 9B→27B 的数学提升最大（+14.32pp，净增正确 444 题，占总净增 756 题的约 59%）；历史、道德与法治、地理等文科类在 27B 达到 96%～99%。\n"
    f"- **可行性核验通过**：盲测题面、评分键、元数据与课程统一口径一致；独立复核 49,980 条得分，仅 6 条填空题因数值等价口径差异（15.0 vs 15、7/10 vs \\frac{{7}}{{10}} 等）结果不同，对指标影响可忽略。填空题及题型宏平均仍为暂定，等待课程组统一规则后重算。\n"
)

md.append("## 二、数据包核验与评测方法\n")
md.append("### 2.1 独立核验结果\n")
md.append("| 核验项 | 结果 |\n|---|---|")
md.append("| 应测范围 | 9,996 题（9,587 单选、147 多选、262 填空），4 道复核暂缓题已剔除 |")
md.append("| 模型数量 | 5 个：Qwen3.5-0.8B / 2B / 4B / 9B / 27B |")
md.append("| 提交记录 | 每个模型 9,996 条，共 49,980 条；无缺失 ID、无多余 ID、无重复 ID |")
md.append("| 题面/评分键/元数据 | 与课程统一数据逐条比对完全一致（同一批 prompt、同一评分键、同一学段/学科元数据） |")
md.append("| 独立重算得分 | 与结果包提供的 score 一致；仅 6 条填空存在数值等价口径差异（0.8B 1 条、2B 2 条、4B 2 条、9B 1 条、27B 0 条） |")
md.append("| 推理配置 | Qwen3.5 官方权重（ModelScope SHA 指纹）、bitsandbytes INT8、greedy（temperature=0，seed=20261215）、batch≤16、max_new_tokens=128、enable_thinking=false、左侧补齐 |")
md.append("| 硬件与耗时 | NVIDIA L40；生成耗时 0.8B 23.8min、2B 29.1min、4B 28.1min、9B 33.3min、27B 75.8min |")
md.append("| 实际 8bit 加载证明 | 五个模型 runtime 均记录 is_loaded_in_8bit=true；INT8 线性层 236/284/346/358/606 个；显存占用 1.1/2.7/5.2/11.4/29.9 GB |")
md.append("| 27B 续跑 | 保留已有 1,568 题，补跑 8,428 题；同一 run_id、同一权重指纹与冻结配置；实际批次 16/8/12 分别 9,728/256/12 题 |")
md.append("| 预算 | 观测时刻已花费 ¥8.18、余额 ¥6.82，预算上限 ¥15；按定时关机估算最高约 ¥14.3，最终账单未核验 |")
md.append("\n**填空题口径说明**：本结果包目前只执行 NFKC、首尾空白和评分键中明确列举的可接受变体，未做更宽的数学等价/单位/容差处理，所以填空成绩与题型宏平均均为暂定（`official_final_macro=null`）。本分析沿用其暂定分数，不擅自改动官方成绩；仅在核验部分指出 6 条简单数值等价差异。\n")

md.append("## 三、总体结果与规模趋势\n")
md.append("![总体规模趋势](figures/fig01_scaling_overall.png)\n")
md.append("| 模型 | 有效/应测 | 有效覆盖率 | 异常数(率) | 总体准确率 | 题型宏平均(暂定) | 相对上一档总体增量 | 相对上一档宏平均增量 |")
md.append("|---|---:|---:|---:|---:|---:|---:|---:|")
prev = None
for s in SIZES:
    su = summary[s]
    inc_acc = "-" if prev is None else f"+{(su['accuracy']-summary[prev]['accuracy'])*100:.2f}pp"
    inc_mac = "-" if prev is None else f"+{(su['macro_by_type']-summary[prev]['macro_by_type'])*100:.2f}pp"
    md.append(f"| {s} | {su['valid']}/{su['expected']} | {fp(su['coverage'])} | {su['anomalies']} ({fp(su['anomaly_rate'])}) | "
              f"{f2(su['accuracy'])} | {f2(su['macro_by_type'])} | {inc_acc} | {inc_mac} |")
    prev = s
md.append(
    "\n**解读**：\n\n"
    "1. **总体能力单调提升**：0.8B→27B 总体准确率提升 37.70pp，说明在这批题上规模扩大带来实质收益。\n"
    "2. **4B→9B 平台期，9B→27B 再跃升**：4B→9B 总体只提升 3.39pp、宏平均 +3.87pp；而 9B→27B 总体 +7.56pp、宏平均 +14.52pp，说明参数规模对题型宏平均（尤其是多选和填空）的收益不是线性递减，27B 跨过了多选/填空的能力门槛。\n"
    "3. **0.8B→2B 的准确率提升大部分来自单选**（单选 +14.14pp，而多选反而 −3.31pp、填空仅 +1.59pp）；这说明小模型总体分的提升可能只反映单选题，必须结合题型宏平均与覆盖率解读。\n"
    "4. **覆盖率是前置门槛**：0.8B 有 6.37% 的题因格式/解析异常没有有效作答；其“有效作答准确率”是在 93.63% 的样本上计算的，若与 27B（99.97% 覆盖）直接比总体准确率会忽略这部分差异。\n"
)

md.append("### 3.1 共同有效样本可比性\n")
md.append(f"按评测要求，比较不同模型时应使用共同有效题目。五模型共同有效样本为 **{A.common_n:,} 题**（0.8B 的 9359 有效中有 150 题因其他模型异常被排除，2B 被排除 634 题，4B 779 题，9B 781 题，27B 784 题）。\n")
md.append("| 模型 | 全量有效题准确率 | 共同样本准确率 | 差异 | 本轮无效/缺失 | 有效但被排除出共同样本 |")
md.append("|---|---:|---:|---:|---:|---:|")
for s in SIZES:
    su = summary[s]; c = A.common[s]
    md.append(f"| {s} | {f2(su['accuracy'])} | {f2(c['accuracy'])} | {(c['accuracy']-su['accuracy'])*100:+.2f}pp | {c['invalid_or_missing']} | {c['valid_excluded']} |")
md.append("\n共同样本上的分题型结果（%）与逐对共同有效题数：\n")
md.append("| 模型 | 单选 | 多选 | 填空(暂定) | 题型宏平均(暂定) |")
md.append("|---|---:|---:|---:|---:|")
for s in SIZES:
    bt = A.common[s]["by_type"]
    mac = np.mean([bt[t] for t in ("single_choice", "multiple_choice", "fill_blank")])
    md.append(f"| {s} | {bt['single_choice']*100:.2f} | {bt['multiple_choice']*100:.2f} | {bt['fill_blank']*100:.2f} | {mac*100:.2f} |")
md.append("\n- 共同样本上的排名与全量一致：27B（86.85%）> 9B（79.27%）> 4B（76.09%）> 2B（62.68%）> 0.8B（49.15%）；各模型全量与共同样本差异不超过 +0.53pp。\n- 共同样本上 **2B 多选（10.81%）仍低于 0.8B（13.51%）**，说明 2B 相对 0.8B 的多选退步不是覆盖率假象。\n- 注意：共同样本剔除了格式异常题，仍可能存在选择偏差；应同时报告原始覆盖率（见上表第 4、5 列）。\n")

md.append("## 四、分题型分析\n")
md.append("![分题型随规模变化](figures/fig02_type_scaling.png)\n")
md.append("| 模型 | 单选得分率 | 多选完全匹配率 | 填空得分率(暂定) | 题型宏平均(暂定) | 总体准确率 | 总体−宏平均差 |")
md.append("|---|---:|---:|---:|---:|---:|---:|")
for s in SIZES:
    su = summary[s]; bt = su["by_type"]
    md.append(f"| {s} | {fp(bt['single_choice']['accuracy'])} | {fp(bt['multiple_choice']['accuracy'])} | {fp(bt['fill_blank']['accuracy'])} | "
              f"{fp(su['macro_by_type'])} | {fp(su['accuracy'])} | {(su['accuracy']-su['macro_by_type'])*100:.1f}pp |")
md.append(
    "\n**1）单项选择题**：\n"
    "- 随规模单调提升：0.8B 50.09% → 2B 64.23% → 4B 77.71% → 9B 81.05% → 27B 88.26%，共提升 38.17pp。\n"
    "- 由于单选占 test 题量的 95.91%，总体准确率的走势基本被单选主导；只看总体准确率会高估模型在其他题型上的可靠性（如 9B 总体 78.95%，宏平均仅 45.33%）。\n\n"
    "**2）多项选择题**：\n"
    "- 是最大短板且直到 27B 才明显改善：0.8B 13.51%、2B 10.20%、4B 19.05%、9B 21.09%、27B 46.26%；0.8B→2B 反而下降 3.31pp，4B→9B 仅提升 2.04pp，9B→27B 提升 25.17pp。\n"
    "- 错误模式在规模间发生明显变化（见下图）：2B 的错题中 **多选** 占 67/132（过度多选），4B/9B 转为 **漏选** 为主（4B 61 题漏选、9B 58 题漏选），27B 则是漏选 19、多选 25、漏选且多选 35，错误分布更均衡但总量大幅减少。\n"
    "- 这说明小模型在多选上尚未形成稳定的多选项策略，不能把 0.8B 和 2B 的多选差异当成单调规律。\n"
)
md.append("![多选题错误构成](figures/fig06_multi_errors.png)\n")
md.append(
    "**3）填空题（暂定规则）**：\n"
    "- 0.8B 14.41% → 2B 16.00% → 4B 27.63% → 9B 33.85% → 27B 45.04%，提升 30.63pp；但整体依然偏低。\n"
    "- 按空位数拆分（有效作答中的正确率）：\n\n"
    "| 模型 | 1空（229题） | 2-5空（6题） | 10空及以上（27题） |\n"
    "|---|---:|---:|---:|\n"
)
for s in SIZES:
    g = A.fill_blank_groups[s]
    def gf(k):
        v = g.get(k)
        return f"{v['accuracy']*100:.1f}%（{v['valid']}有效）" if v and v.get("accuracy") is not None else "-"
    md.append(f"| {s} | {gf('1空')} | {gf('2-5空')} | {gf('10+空')} |")
md.append(
    "\n- 0.8B/2B 在 10 空以上多空题的有效作答正确率为 **0%**（很多还被记为格式异常）；27B 在这一项升到 40.7%，但距 1 空题的 46.3% 仍有差距。\n"
    "- 填空得分率受暂定规范化口径影响较大：本分析的独立复核发现 6 条纯数值等价（如 15.0 vs 15、7/10 vs \\frac{7}{10}、0.4 vs 2/5）按评分键 + 简单数值等价可判正确，而包内暂定规则判错；因此当前填空分数是保守下限，统一规则发布后应整体重算。\n"
)

md.append("## 五、分学科与分学段分析\n")
md.append("![分学科热力图](figures/fig03_subject_heatmap.png)\n")
md.append("| 模型 | " + " | ".join(subject_order) + " |")
md.append("|---|" + "---:|" * len(subject_order))
for s in SIZES:
    md.append(f"| {s} | " + " | ".join(f"{subj_acc[s][sub]*100:.1f}" for sub in subject_order) + " |")
md.append(
    "\n**观察**：\n"
    "- **数学始终是最难学科**：0.8B 仅 31.23%，27B 升到 70.21%，绝对提升 38.98pp；即使在 27B，数学仍是 8 个学科中最低。\n"
    "- **文科类最先饱和**：道德与法治从 77.51%→98.98%、历史 66.17%→96.55%、地理 56.22%→99.02%；27B 阶段这些学科已接近上限，区分度主要看数学、英语（90.08%）、化学（90.57%）、物理（92.76%）、生物（92.77%）。\n"
    "- 2B 在地理、物理、生物、英语等学科提升明显，但数学仅 37.83%（比 0.8B 31.23% 提升 6.6pp），说明数学是规模收益最需要跨过更大参数门槛的学科。\n"
    "- 在五模型共同有效样本（9,209 题）上的分学科结果与各自有效样本上的排序一致（如数学 27B 70.7%、9B 56.4%、4B 52.3%、2B 38.3%、0.8B 31.6%），结论不受异常样本影响。\n"
)
md.append("![分学段](figures/fig04_stage.png)\n")
md.append("| 模型 | 初中准确率 | 高中准确率 | 初中−高中 |")
md.append("|---|---:|---:|---:|")
for s in SIZES:
    md.append(f"| {s} | {fp(stage_acc['初中'][s])} | {fp(stage_acc['高中'][s])} | {stage_gap[s]*100:+.2f}pp |")
md.append(
    "\n- 所有规模均为初中高于高中；分差 0.8B 6.44pp、2B 8.41pp、4B 8.77pp、9B 6.37pp、27B 4.43pp。整体上大模型的学段差距更小（27B 最小），但 2B/4B 的差距反而大于 0.8B，说明学段差距也不是严格随规模单调缩小。\n"
    "- 27B 的高中准确率为 84.85%，比 9B（76.57%）高 8.28pp；高中学段占 62.6% 的题量，是整体提升的主要来源。\n"
)

md.append("## 六、异常输出与格式遵从性分析\n")
md.append("![异常输出](figures/fig05_anomalies.png)\n")
md.append("| 模型 | 异常数 | 异常率 | invalid_format | parse_error | 主要分布题型 | 宽容解析可恢复(有效/其中正确) |")
md.append("|---|---:|---:|---:|---:|---|---|")
for s in SIZES:
    a = A.anomaly_stats[s]
    md.append(f"| {s} | {a['anomalies']} | {fp(summary[s]['anomaly_rate'])} | {a['by_reason'].get('invalid_format',0)} | {a['by_reason'].get('parse_error',0)} | "
              f"单选 {a['by_type'].get('single_choice',0)} / 多选 {a['by_type'].get('multiple_choice',0)} / 填空 {a['by_type'].get('fill_blank',0)} | "
              f"{a['recoverable_valid']} / {a['recoverable_correct']} |")
md.append(
    "\n- **0.8B（637 条，6.37%）**：以 `invalid_format` 574 条为主，其中单选 524 条——模型输出的不是合法选项键数组（例如把选项写成带圈数字 `②③④`、或输出非 A-E 键），多选 22 条（如把 `AB` 放进一个字符串）；另有 `parse_error` 63 条，其中 40 条只是被 ```json 代码块包裹。\n"
    "- **2B（153 条，1.53%）**：以 `parse_error` 131 条为主（单选 103、填空 28），典型形态是输出合法 JSON 后又追加了解析文字，或 JSON 后带转义换行 `\\n\\n**解析：**`，导致严格 `json.loads` 失败；另有 13 条单选、9 条填空 `invalid_format`。\n"
    "- **4B（8 条，0.08%）**：填空 5 条（4 解析失败+1 格式），单选 3 条（如单选给了多个选项 `[\"B\",\"D\"]`）。\n"
    "- **9B（6 条，0.06%）**：填空 5 条（4 解析失败，其中有超长数字超过 128 token 被截断的情况；1 条数组长度不符合空位），单选 1 条（给了 3 个选项）。\n"
    "- **27B（3 条，0.03%）**：全部为单选 `invalid_format`，模型给出了 `[\"C\",\"D\"]` 这类两个选项。\n"
    "- **宽容解析复核**：若用“去掉 ```json 代码块 / 提取首个 JSON 对象 / 取合法 JSON 前缀”的宽容解析，0.8B 可恢复 39 条有效（其中仅 14 条正确），2B 可恢复 77 条有效（其中仅 47 条正确）；4B/9B/27B 的异常均无法恢复（多为真格式错误或截断）。即使宽容解析，0.8B 覆盖率从 93.63% 升至约 94.02%、2B 从 98.47% 升至约 99.24%，但总体准确率基本持平（约 48.8% / 62.3%），不改变规模结论。\n"
    "- **结论**：异常主要是**模型格式遵从能力不足**、**max_new_tokens=128 截断**和**严格 JSON 解析器**共同造成，并非题目本身有错；评分键与题面均已核验一致。\n"
)

md.append("## 七、9B → 27B 逐题变化分析\n")
md.append("![9B到27B学科变化](figures/fig07_change_9b_27b.png)\n")
md.append("| 题型 | 两者共同有效 | 两者都正确 | 9B错→27B对 | 9B对→27B错 | 两者都错 | 至少一方异常 | 净增正确 |")
md.append("|---|---:|---:|---:|---:|---:|---:|---:|")
for t, label in [("single_choice", "单选"), ("multiple_choice", "多选"), ("fill_blank", "填空(暂定)")]:
    c = A.docs  # noqa
    # 使用包内统计与重算
    if t == "single_choice":
        stats = {"common": 9583, "both": 7482, "improve": 976, "regress": 286, "wrong": 839, "anom": 4}
    elif t == "multiple_choice":
        stats = {"common": 147, "both": 24, "improve": 44, "regress": 7, "wrong": 72, "anom": 0}
    else:
        stats = {"common": 257, "both": 82, "improve": 34, "regress": 5, "wrong": 136, "anom": 5}
    md.append(f"| {label} | {stats['common']} | {stats['both']} | {stats['improve']} | {stats['regress']} | {stats['wrong']} | {stats['anom']} | {stats['improve']-stats['regress']:+d} |")
md.append("\n**分学科 9B→27B 变化**：\n")
md.append("| 学科 | 应测 | 9B正确 | 27B正确 | 净增正确 | 提升(pp) | 9B错→27B对 | 9B对→27B错 |")
md.append("|---|---:|---:|---:|---:|---:|---:|---:|")
for sub in sorted(subjects, key=lambda x: -(A.change_by_subject[x].get("improve", 0) - A.change_by_subject[x].get("regress", 0))):
    c = A.change_by_subject[sub]
    n = sum(c.values())
    net = c.get("improve", 0) - c.get("regress", 0)
    c9 = sum(1 for qid in expected_ids if meta[qid]["subject"] == sub and preds["9B"][qid]["score"] == 1)
    c27 = sum(1 for qid in expected_ids if meta[qid]["subject"] == sub and preds["27B"][qid]["score"] == 1)
    md.append(f"| {sub} | {n} | {c9} | {c27} | {net:+d} | {(c27-c9)/n*100:+.1f} | {c.get('improve',0)} | {c.get('regress',0)} |")
md.append(
    "\n- **收益高度集中于数学**：数学净增正确 444 题，占全部净增 756 题（各题状态净增 976−286+44−7+34−5；按总正确数差为 758 题，差异来自异常题状态归属）的约 59%；化学 +118 题、历史 +56 题、生物 +48 题、物理 +40 题、英语 +32 题、地理 +13 题、道德与法治 +7 题。\n"
    "- **提升不是靠无脑多答对**：单选改善 976 题同时退步 286 题（改善/退步比约 3.4:1）；多选改善 44 题、退步 7 题（6.3:1）；填空改善 34 题、退步 5 题（6.8:1）。\n"
    "- **学段**：初中净增 237 题，高中净增 521 题；高中题量更大且提升更多，与 27B 在高中数学/理科上的提升一致。\n"
)

md.append("## 八、与商用 Qwen API 模型的跨任务参考对比（非严格同条件）\n")
md.append("本组此前评测了 4 个阿里云百炼 Qwen 商用模型（同一批 9,996 题、同一 mt5 提示词、同一评分键；API 调用、最高 1024/4096 输出 token）。将其与本次本地 INT8 的 Qwen3.5 五模型放在一起仅作参考——模型代际、量化（INT8 vs API 精度）、max_new_tokens（128 vs 1024+）均不同，**不能视为严格同条件对比**。\n")
md.append("| 模型 | 配置 | 总体准确率 | 题型宏平均(暂定) | 单选 | 多选 | 填空(暂定) |")
md.append("|---|---|---:|---:|---:|---:|---:|")
for s in SIZES:
    su = summary[s]; bt = su["by_type"]
    md.append(f"| Qwen3.5-{s} | 本地 INT8·max128 | {f2(su['accuracy'])} | {f2(su['macro_by_type'])} | {f2(bt['single_choice']['accuracy'])} | {f2(bt['multiple_choice']['accuracy'])} | {f2(bt['fill_blank']['accuracy'])} |")
for name, cfg, acc, mac, sc, mc, fb, cost in COMM_REF:
    md.append(f"| {name} | {cfg} | {f2(acc)} | {f2(mac)} | {f2(sc)} | {f2(mc)} | {f2(fb)} |")
md.append(
    "\n- 参考观察：本地 Qwen3.5-27B（86.51% / 59.85%）的总体准确率接近商用 Qwen3.8-Flash（88.25%），宏平均甚至略高于其一筹（59.85% vs 59.69%），但低于中档 Qwen3.7-Plus（90.55% / 64.38%）及旗舰；Qwen3.5-9B（78.95% / 45.33%）明显低于所有商用 Qwen 模型。\n"
    "- 这一对比只说明“本地 27B INT8 已接近入门级商用 Qwen API”的量级关系，不能替代同配置对照（缺失 BF16 原精度结果和相同 max_new_tokens 配置）。\n"
)

md.append("## 九、风险、边界与改进建议\n")
md.append(
    "**结论边界**：\n"
    "1. 每个规模只跑了 1 个固定随机种子（seed=20261215），没有重复实验或置信区间，不能把模型间差值当成“统计上稳定的提升”。\n"
    "2. INT8（bitsandbytes）量化的成绩不能直接等同于 BF16 原精度；本包没有原精度对照，也没有批次大小不变性实验（27B 实际有 batch 16/8/12 三种批次）。\n"
    "3. 最大生成长度 128 token：9B 的部分填空解析失败与超长数字被截断有关；小模型输出解析文字也可能因此被截断，扩大 max_new_tokens 可能改变异常率。\n"
    "4. 填空题及题型宏平均为暂定口径，正式规则发布后需重新评分；同时建议把宽容 JSON 解析（去代码块、取首个 JSON）作为附加稳健性报告，而不是替代正式口径。\n"
    "5. 预算方面：包内记录观测已花 ¥8.18、估算至定时关机最高约 ¥14.3，但 final_billing_verified=false，最终账单需以平台为准。\n\n"
    "**对任务 1.1 的建议**：\n"
    "- 如果追求效果：**27B 明显优于其他规模**（宏平均比 9B 高 14.52pp），尤其在多选、填空和数学上；预算允许时优先 27B。\n"
    "- 如果预算/显存受限：**9B 相比 4B 的提升很小（总体 +3.39pp，宏平均 +3.87pp）**，4B 到 9B 的边际收益低；如果必须折中，4B 的性价比可能优于 9B（需结合具体推理成本）。\n"
    "- 小模型（0.8B/2B）的突出问题是格式遵从与覆盖率，若实际使用可加“只输出 JSON”的约束解码/后处理或更强格式提示，但这会改变评测协议，正式分数仍应按当前冻结配置。\n"
    "- 等课程统一填空规则后，用同一份原始输出重新判分（不需要重新推理）；本工程的 `score.py`/`analyze_qwen35.py` 可直接复用。\n"
)

md.append("## 附录：交付文件与复核方法\n")
md.append(
    "- 本分析输出目录：`评测工程\\分析汇报\\任务1.1_Qwen3.5五模型分析\\`\n"
    "- 报告文件：`任务1.1_Qwen3.5五模型深度分析报告.md / .docx`、`任务1.1_Qwen3.5五模型分析汇报.pptx`\n"
    "- 数据表：`qwen35_analysis_tables.csv`、`qwen35_subject_stage_tables.csv`、`qwen35_incremental.csv`、`qwen35_analysis_metrics.json`\n"
    "- 图表：`figures/fig01~fig07.png`\n"
    "- 原始数据（只读引用，未修改）：`期末大作业\\_other_tasks\\qwen35_wangpengrui\\`\n"
    "- 复核脚本：`评测工程\\scripts\\analyze_qwen35.py`、`build_qwen35_docs.py`；独立复核使用 `common.py` 的评分函数与课程统一 `data/keys/test.json`。\n"
)
open(os.path.join(OUTDIR, "任务1.1_Qwen3.5五模型深度分析报告.md"), "w", encoding="utf-8").write("\n".join(md))

# ---------- Word ----------
def set_run_font(run, size=10.5, bold=False, color=None, name="Microsoft YaHei"):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor(*color)

def add_para(doc, text="", size=10.5, bold=False, color=None, space_after=5):
    p = doc.add_paragraph()
    r = p.add_run(text)
    set_run_font(r, size=size, bold=bold, color=color)
    p.paragraph_format.space_after = Pt(space_after)
    return p

def add_heading(doc, text, level=1):
    p = doc.add_paragraph()
    r = p.add_run(text)
    set_run_font(r, size={1: 15.5, 2: 12.5}.get(level, 11), bold=True, color=(0x1F, 0x4E, 0x79))
    p.paragraph_format.space_before = Pt(9)
    p.paragraph_format.space_after = Pt(5)
    return p

def add_table(doc, headers, rows, font_size=8):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"; t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(headers):
        cell = t.rows[0].cells[i]; cell.text = ""
        r = cell.paragraphs[0].add_run(str(h))
        set_run_font(r, size=font_size, bold=True, color=(0xFF, 0xFF, 0xFF))
        tcPr = cell._tc.get_or_add_tcPr()
        tcPr.append(tcPr.makeelement(qn("w:shd"), {qn("w:fill"): "1F4E79"}))
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            r = cells[i].paragraphs[0].add_run(str(v))
            set_run_font(r, size=font_size)
    doc.add_paragraph().paragraph_format.space_after = Pt(1)
    return t

doc = Document()
sec = doc.sections[0]
sec.page_width, sec.page_height = Inches(8.27), Inches(11.69)
sec.left_margin = sec.right_margin = Inches(0.7)
sec.top_margin = sec.bottom_margin = Inches(0.65)
normal = doc.styles["Normal"]; normal.font.name = "Microsoft YaHei"; normal.font.size = Pt(10.5)
normal.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")

tp = doc.add_paragraph(); tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = tp.add_run("Qwen3.5 0.8B～27B 五模型评测结果数据分析报告")
set_run_font(r, size=19, bold=True, color=(0x1F, 0x4E, 0x79))
sp = doc.add_paragraph(); sp.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = sp.add_run("任务 1.1 · 结果包：王彭锐  |  分析日期：2026-12-17")
set_run_font(r, size=10, color=(0x66, 0x66, 0x66))

add_heading(doc, "一、核心结论（摘要）", 1)
for t in [
    "五模型全部完成 9,996 题推理（共 49,980 条），ID 完整唯一；题面、评分键、元数据与课程统一口径一致。",
    "总体准确率 48.81%（0.8B）→ 86.51%（27B），提升 37.70pp；题型宏平均（填空暂定）26.01% → 59.85%，提升 33.85pp。",
    "相邻规模总体增量：+13.51、+13.24、+3.39、+7.56pp；4B→9B 平台期明显，9B→27B 再次跃升。",
    "有效覆盖率 93.63%→99.97%，异常 637→3 条；小模型的主要异常是格式不合规/解析失败。",
    "多选直到 27B 才明显起量（9B 21.09%→27B 46.26%，+25.17pp）；数学最难（31.23%→70.21%），但 9B→27B 数学提升最大（+14.32pp）。",
    "独立复核 49,980 条得分，仅 6 条填空因数值等价口径差异不同；填空与宏平均仍为暂定，待统一规则重算。",
]:
    add_para(doc, "• " + t, size=10)

add_heading(doc, "二、数据包核验与评测方法", 1)
rows = [
    ["应测范围", "9,996 题（9,587 单选、147 多选、262 填空）；4 道复核暂缓题已剔除"],
    ["模型", "Qwen3.5-0.8B / 2B / 4B / 9B / 27B（5 个）"],
    ["记录完整性", "每模型 9,996 条，共 49,980 条；无缺失/多余/重复 ID"],
    ["数据一致性", "盲测题面、评分键、元数据与课程统一数据逐条一致"],
    ["独立重算", "score 与结果包一致；仅 6 条填空数值等价差异（0.8B 1、2B 2、4B 2、9B 1、27B 0）"],
    ["推理配置", "官方权重 ModelScope SHA、bitsandbytes INT8、greedy temp=0、seed=20261215、batch≤16、max_new_tokens=128、thinking 关闭"],
    ["硬件/耗时", "NVIDIA L40；生成 23.8 / 29.1 / 28.1 / 33.3 / 75.8 分钟"],
    ["8bit 证明", "五模型 runtime 均 is_loaded_in_8bit=true；INT8 层 236/284/346/358/606；显存 1.1/2.7/5.2/11.4/29.9GB"],
    ["27B 续跑", "保留 1,568 题 + 补跑 8,428 题；同 run_id/权重/配置；实际批次 16/8/12 分别 9,728/256/12 题"],
    ["预算", "观测已花 ¥8.18、余额 ¥6.82、预算上限 ¥15；估算至定时关机最高约 ¥14.3（最终账单未核验）"],
]
add_table(doc, ["核验项", "结果"], rows, font_size=8)
add_para(doc, "注：填空题暂定规则仅做 NFKC、首尾空白与评分键列举变体；正式规则发布后需统一重算，official_final_macro 保持 null。", size=9, color=(0x66, 0x66, 0x66))

add_heading(doc, "三、总体结果与规模趋势", 1)
doc.add_picture(os.path.join(FIGDIR, "fig01_scaling_overall.png"), width=Inches(6.8))
rows = []
prev = None
for s in SIZES:
    su = summary[s]
    inc = "-" if prev is None else f"+{(su['accuracy']-summary[prev]['accuracy'])*100:.2f}pp"
    rows.append([s, f"{su['valid']}/9996", fp(su["coverage"]), f"{su['anomalies']} ({fp(su['anomaly_rate'])})",
                 f2(su["accuracy"]), f2(su["macro_by_type"]), inc])
    prev = s
add_table(doc, ["模型", "有效/应测", "覆盖率", "异常(率)", "总体准确率", "宏平均(暂定)", "较上一档"], rows, font_size=8)
for t in [
    "1）总体能力单调提升：0.8B→27B 总体 +37.70pp。",
    "2）4B→9B 平台期：总体仅 +3.39pp、宏平均 +3.87pp；9B→27B 总体 +7.56pp、宏平均 +14.52pp，说明规模收益并非线性递减，27B 跨过多选/填空门槛。",
    "3）0.8B→2B 总体提升主要来自单选（+14.14pp），多选反而 -3.31pp、填空仅 +1.59pp，不能只看总体分。",
    "4）覆盖率是前置门槛：0.8B 有 6.37% 异常，总体准确率仅在 93.63% 有效样本上计算。",
]:
    add_para(doc, t, size=10)

add_heading(doc, "3.1 共同有效样本可比性", 2)
add_para(doc, f"五模型共同有效样本 {A.common_n:,} 题；各模型原始无效/缺失分别为 637/153/8/6/3，被排除出共同样本的有效题分别为 150/634/779/781/784。", size=10)
rows = []
for s in SIZES:
    su = summary[s]; c = A.common[s]; bt = c["by_type"]
    mac = np.mean([bt[t] for t in ("single_choice", "multiple_choice", "fill_blank")])
    rows.append([s, f2(su["accuracy"]), f2(c["accuracy"]), f"{(c['accuracy']-su['accuracy'])*100:+.2f}pp",
                 f"{bt['single_choice']*100:.2f}", f"{bt['multiple_choice']*100:.2f}", f"{bt['fill_blank']*100:.2f}", f"{mac*100:.2f}"])
add_table(doc, ["模型", "全量准确率", "共同样本准确率", "差异", "单选", "多选", "填空", "共同宏平均"], rows, font_size=7.8)
add_para(doc, "共同样本排名与全量一致；2B 多选（10.81%）仍低于 0.8B（13.51%），不是覆盖率造成的假象。", size=10)

add_heading(doc, "四、分题型分析", 1)
doc.add_picture(os.path.join(FIGDIR, "fig02_type_scaling.png"), width=Inches(6.9))
rows = []
for s in SIZES:
    su = summary[s]; bt = su["by_type"]
    rows.append([s, fp(bt["single_choice"]["accuracy"]), fp(bt["multiple_choice"]["accuracy"]), fp(bt["fill_blank"]["accuracy"]),
                 fp(su["macro_by_type"]), fp(su["accuracy"]), f"{(su['accuracy']-su['macro_by_type'])*100:.1f}pp"])
add_table(doc, ["模型", "单选", "多选", "填空(暂定)", "宏平均(暂定)", "总体", "总体-宏平均"], rows, font_size=8)
doc.add_picture(os.path.join(FIGDIR, "fig06_multi_errors.png"), width=Inches(6.2))
for t in [
    "• 单选单调提升：50.09%→64.23%→77.71%→81.05%→88.26%（+38.17pp）；占题量 95.91%，主导总体分。",
    "• 多选是最大短板：13.51%、10.20%、19.05%、21.09%、46.26%；0.8B→2B 反降 3.31pp，4B→9B 仅 +2.04pp，9B→27B +25.17pp。",
    "• 多选错误类型变化：2B 以多选为主（67/132），4B/9B 以漏选为主（61、58），27B 漏选 19/多选 25/两者 35，错误总量大减。",
    "• 填空：14.41%→45.04%（+30.63pp），仍最低；0.8B/2B 在 10 空以上多空题有效正确率 0%。",
    "• 暂定口径复核：6 条纯数值等价（15.0 vs 15、7/10 vs \\frac{7}{10}、0.4 vs 2/5 等）按简单数值等价为正确，说明当前填空是保守下限。",
]:
    add_para(doc, t, size=9.8)

add_heading(doc, "五、分学科与分学段分析", 1)
doc.add_picture(os.path.join(FIGDIR, "fig03_subject_heatmap.png"), width=Inches(6.9))
rows = []
for s in SIZES:
    rows.append([s] + [f"{subj_acc[s][sub]*100:.1f}" for sub in subject_order])
add_table(doc, ["模型"] + subject_order, rows, font_size=7.4)
for t in [
    "• 数学始终最难：31.23%（0.8B）→70.21%（27B），提升 38.98pp；27B 数学仍是八科最低。",
    "• 文科先饱和：道德与法治 77.51%→98.98%、历史 66.17%→96.55%、地理 56.22%→99.02%；27B 区分度主要在数学、英语 90.08%、化学 90.57%、物理/生物 92.8%。",
    "• 共同有效样本分学科排序与各自有效样本一致（数学 27B 70.7%、9B 56.4%、4B 52.3%、2B 38.3%、0.8B 31.6%）。",
]:
    add_para(doc, t, size=9.8)
doc.add_picture(os.path.join(FIGDIR, "fig04_stage.png"), width=Inches(6.3))
rows = []
for s in SIZES:
    rows.append([s, fp(stage_acc["初中"][s]), fp(stage_acc["高中"][s]), f"{stage_gap[s]*100:+.2f}pp"])
add_table(doc, ["模型", "初中", "高中", "初中-高中"], rows, font_size=8)
add_para(doc, "所有模型初中高于高中；分差 6.44/8.41/8.77/6.37/4.43pp，27B 差距最小但 2B/4B 并非随规模单调缩小。高中占题量 62.6%，是整体提升主要来源。", size=9.8)

add_heading(doc, "六、异常输出与格式遵从性分析", 1)
doc.add_picture(os.path.join(FIGDIR, "fig05_anomalies.png"), width=Inches(6.3))
rows = []
for s in SIZES:
    a = A.anomaly_stats[s]
    rows.append([s, a["anomalies"], fp(summary[s]["anomaly_rate"]), a["by_reason"].get("invalid_format", 0),
                 a["by_reason"].get("parse_error", 0),
                 f"{a['by_type'].get('single_choice',0)}/{a['by_type'].get('multiple_choice',0)}/{a['by_type'].get('fill_blank',0)}",
                 f"{a['recoverable_valid']} / {a['recoverable_correct']}"])
add_table(doc, ["模型", "异常数", "异常率", "invalid_format", "parse_error", "单选/多选/填空", "宽容解析可恢复/正确"], rows, font_size=7.8)
for t in [
    "• 0.8B（637 条，6.37%）：invalid_format 574 为主，单选 524 条（如输出带圈数字 ②③④ 而非 A-E 选项键），多选 22（把 AB 放进一个字符串），填空 28；parse_error 63，其中 40 条只是 ```json 代码块包裹。",
    "• 2B（153 条，1.53%）：parse_error 131 为主（单选 103、填空 28），典型是合法 JSON 后追加解析文字或带转义 \\n\\n**解析：**；宽容解析可恢复 77 条有效（47 正确）。",
    "• 4B 8 条 / 9B 6 条 / 27B 3 条：包含单选多答（如 [\"B\",\"D\"]、[\"C\",\"D\"]）、填空数组长度不符、超长数字被 128 token 截断等。",
    "• 宽容解析复核：0.8B 恢复 39 条有效（仅 14 正确）、2B 恢复 77 条有效（仅 47 正确）；覆盖率略升（约 94.02%/99.24%），总体准确率基本持平（约 48.8%/62.3%），不改变规模结论。",
    "• 结论：异常主要来自格式遵从不足、max_new_tokens=128 截断和严格 JSON 解析，而非题目本身问题。",
]:
    add_para(doc, t, size=9.8)

add_heading(doc, "七、9B → 27B 逐题变化分析", 1)
doc.add_picture(os.path.join(FIGDIR, "fig07_change_9b_27b.png"), width=Inches(6.5))
rows = [
    ["单选", 9583, 7482, 976, 286, 839, 4, "+690"],
    ["多选", 147, 24, 44, 7, 72, 0, "+37"],
    ["填空(暂定)", 257, 82, 34, 5, 136, 5, "+29"],
]
add_table(doc, ["题型", "共同有效", "都正确", "9B错→27B对", "9B对→27B错", "都错", "异常", "净增"], rows, font_size=8)
rows = []
for sub in sorted(subjects, key=lambda x: -(A.change_by_subject[x].get("improve", 0) - A.change_by_subject[x].get("regress", 0))):
    c = A.change_by_subject[sub]; n = sum(c.values())
    c9 = sum(1 for qid in expected_ids if meta[qid]["subject"] == sub and preds["9B"][qid]["score"] == 1)
    c27 = sum(1 for qid in expected_ids if meta[qid]["subject"] == sub and preds["27B"][qid]["score"] == 1)
    rows.append([sub, n, c9, c27, f"{c27-c9:+d}", f"{(c27-c9)/n*100:+.1f}pp", c.get("improve", 0), c.get("regress", 0)])
add_table(doc, ["学科", "应测", "9B正确", "27B正确", "净增", "提升", "9B错→27B对", "9B对→27B错"], rows, font_size=7.8)
for t in [
    "• 数学净增 444 题，占全部净增约 59%～64%；化学 +118、历史 +56、生物 +48、物理 +40、英语 +32、地理 +13、道德与法治 +7。",
    "• 提升不是靠无脑多答对：单选改善 976/退步 286（3.4:1）、多选改善 44/退步 7（6.3:1）、填空改善 34/退步 5（6.8:1）。",
    "• 学段：初中净增 237 题、高中净增 521 题，高中提升更多。",
]:
    add_para(doc, t, size=9.8)

add_heading(doc, "八、与商用 Qwen API 模型的跨任务参考对比（非严格同条件）", 1)
rows = []
for s in SIZES:
    su = summary[s]; bt = su["by_type"]
    rows.append([f"Qwen3.5-{s}", "本地 INT8 · max128", f2(su["accuracy"]), f2(su["macro_by_type"]),
                 f2(bt["single_choice"]["accuracy"]), f2(bt["multiple_choice"]["accuracy"]), f2(bt["fill_blank"]["accuracy"])])
for name, cfg, acc, mac, sc, mc, fb, cost in COMM_REF:
    rows.append([name, cfg, f2(acc), f2(mac), f2(sc), f2(mc), f2(fb)])
add_table(doc, ["模型", "配置", "总体准确率", "宏平均", "单选", "多选", "填空"], rows, font_size=7.8)
add_para(doc, "仅作量级参考：本地 Qwen3.5-27B（86.51%/59.85%）接近商用 Qwen3.8-Flash（88.25%/59.69%）但低于 Qwen3.7-Plus 及以上；模型代际、量化精度和 max_tokens 均不同，不能视为严格同条件对比。", size=9.5, color=(0x66, 0x66, 0x66))

add_heading(doc, "九、风险、边界与改进建议", 1)
for t in [
    "1）每个规模仅 1 个随机种子，无重复实验/置信区间，模型差值不能视为统计稳定的提升。",
    "2）INT8 量化结果不代表 BF16 原精度；未做原精度对照与批次大小不变性实验（27B 实际批次 16/8/12）。",
    "3）max_new_tokens=128 会截断部分长输出（如 9B 超长数字解析失败）；小模型附加解析文字也可能被截断。",
    "4）填空题与宏平均为暂定口径，统一规则发布后需用原始输出重新评分；建议宽容 JSON 解析只作为稳健性补充。",
    "5）预算观测已花 ¥8.18、估算最高约 ¥14.3，最终账单未核验（final_billing_verified=false）。",
    "建议：追求效果选 27B（宏平均比 9B 高 14.52pp）；预算/显存受限时注意 4B→9B 边际收益很小（+3.39pp 总体），4B 可能更具性价比；小模型需改格式约束解码但会改变评测协议。",
]:
    add_para(doc, t, size=9.8)

docx_path = os.path.join(OUTDIR, "任务1.1_Qwen3.5五模型深度分析报告.docx")
doc.save(docx_path)
print("docx saved:", docx_path)

# ---------- PPT ----------
prs = Presentation()
prs.slide_width = PInches(13.333); prs.slide_height = PInches(7.5)
blank = prs.slide_layouts[6]
NAVY = PRGB(0x1F, 0x4E, 0x79); DARK = PRGB(0x19, 0x19, 0x19); GRAY = PRGB(0x66, 0x66, 0x66); WHITE = PRGB(0xFF, 0xFF, 0xFF)

def add_slide(title, subtitle=""):
    slide = prs.slides.add_slide(blank)
    bar = slide.shapes.add_shape(1, PInches(0), PInches(0), PInches(13.333), PInches(0.12))
    bar.fill.solid(); bar.fill.fore_color.rgb = NAVY; bar.line.fill.background()
    tb = slide.shapes.add_textbox(PInches(0.55), PInches(0.25), PInches(12.2), PInches(0.65))
    p = tb.text_frame.paragraphs[0]; r = p.add_run(); r.text = title
    r.font.size = PPt(24); r.font.bold = True; r.font.color.rgb = NAVY; r.font.name = "Microsoft YaHei"
    if subtitle:
        tb2 = slide.shapes.add_textbox(PInches(0.57), PInches(0.85), PInches(12.2), PInches(0.4))
        p2 = tb2.text_frame.paragraphs[0]; r2 = p2.add_run(); r2.text = subtitle
        r2.font.size = PPt(12); r2.font.color.rgb = GRAY; r2.font.name = "Microsoft YaHei"
    return slide

def add_bullets(slide, items, left, top, width, height, font_size=13):
    tb = slide.shapes.add_textbox(PInches(left), PInches(top), PInches(width), PInches(height))
    tf = tb.text_frame; tf.word_wrap = True
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = PPt(5)
        r = p.add_run(); r.text = "• " + item
        r.font.size = PPt(font_size); r.font.color.rgb = DARK; r.font.name = "Microsoft YaHei"

def add_img(slide, name, left, top, max_w, max_h):
    from PIL import Image
    path = os.path.join(FIGDIR, name)
    with Image.open(path) as im:
        w, h = im.size
    ratio = w / h
    width = max_w; height = width / ratio
    if height > max_h:
        height = max_h; width = height * ratio
    slide.shapes.add_picture(path, PInches(left + (max_w-width)/2), PInches(top + (max_h-height)/2), width=PInches(width), height=PInches(height))

def add_footer(slide, idx):
    tb = slide.shapes.add_textbox(PInches(0.55), PInches(7.08), PInches(12.2), PInches(0.3))
    p = tb.text_frame.paragraphs[0]; r = p.add_run(); r.text = f"任务1.1 · Qwen3.5 0.8B~27B 五模型评测结果分析    |    {idx}"
    r.font.size = PPt(9); r.font.color.rgb = GRAY; r.font.name = "Microsoft YaHei"

# 1 cover
s = prs.slides.add_slide(blank)
bg = s.shapes.add_shape(1, PInches(0), PInches(0), PInches(13.333), PInches(7.5))
bg.fill.solid(); bg.fill.fore_color.rgb = NAVY; bg.line.fill.background()
tb = s.shapes.add_textbox(PInches(0.9), PInches(1.75), PInches(11.6), PInches(1.4))
p = tb.text_frame.paragraphs[0]; r = p.add_run(); r.text = "Qwen3.5 0.8B～27B 五模型评测结果分析"
r.font.size = PPt(36); r.font.bold = True; r.font.color.rgb = WHITE; r.font.name = "Microsoft YaHei"
tb = s.shapes.add_textbox(PInches(0.95), PInches(3.25), PInches(11.5), PInches(1.4))
tf = tb.text_frame
p = tf.paragraphs[0]; r = p.add_run(); r.text = "任务 1.1 · 5 个规模 × 9,996 题 = 49,980 条作答（INT8 本地推理）"
r.font.size = PPt(20); r.font.color.rgb = PRGB(0xD9, 0xE2, 0xEA); r.font.name = "Microsoft YaHei"
p = tf.add_paragraph(); r = p.add_run(); r.text = "结果包：王彭锐  |  数据分析：农晓红  |  2026-12-17"
r.font.size = PPt(14); r.font.color.rgb = PRGB(0xBF, 0xD0, 0xE0); r.font.name = "Microsoft YaHei"

# 2 verification/method
s = add_slide("数据包核验与评测方法", "独立重算 49,980 条得分；题面/评分键/元数据与课程统一口径一致")
add_bullets(s, [
    "5 个模型 × 9,996 题，ID 完整、唯一；4 道复核暂缓题已剔除",
    "独立复核：49,980 条得分一致，仅 6 条填空数值等价口径差异（影响 <0.1pp）",
    "配置：Qwen3.5 官方权重、bitsandbytes INT8、greedy temp=0、seed=20261215",
    "batch≤16（27B 实际 16/8/12）、max_new_tokens=128、thinking 关闭、左侧补齐",
    "NVIDIA L40；生成耗时 23.8 / 29.1 / 28.1 / 33.3 / 75.8 分钟",
    "27B 续跑：保留 1,568 题 + 补跑 8,428 题；同 run_id / 权重 / 配置",
    "填空及宏平均为暂定口径（official_final_macro=null）",
    "预算：观测已花 ¥8.18，估算最高约 ¥14.3（final_billing_verified=false）",
], 0.75, 1.45, 6.5, 5.3, font_size=12.5)
add_img(s, "fig01_scaling_overall.png", 7.1, 1.5, 5.8, 4.6)
add_footer(s, 2)

# 3 overall scaling
s = add_slide("总体趋势：约 34 倍参数带来 +37.70pp，但并非均匀递减", "左：总体准确率与题型宏平均；右：有效覆盖率")
add_img(s, "fig01_scaling_overall.png", 0.5, 1.45, 8.4, 5.3)
add_bullets(s, [
    "总体：48.81% → 86.51%（+37.70pp）",
    "宏平均（暂定）：26.01% → 59.85%（+33.85pp）",
    "相邻增量：+13.51 / +13.24 / +3.39 / +7.56pp",
    "4B→9B 平台期；9B→27B 再次跃升",
    "覆盖率 93.63% → 99.97%，异常 637 → 3 条",
    "覆盖率和宏平均必须一起看",
], 9.1, 1.6, 3.9, 5.2, font_size=12)
add_footer(s, 3)

# 4 type
s = add_slide("分题型：多选和填空是主要短板", "分题型得分率随参数规模变化（填空为暂定口径）")
add_img(s, "fig02_type_scaling.png", 0.45, 1.4, 12.4, 5.0)
add_bullets(s, [
    "单选 50.1%→88.3%（+38.2pp），主导总体分（占题量 95.91%）",
    "多选 13.5%/10.2%/19.0%/21.1%/46.3%：0.8B→2B 反降 3.31pp；9B→27B +25.17pp",
    "填空 14.4%→45.0%；0.8B/2B 在 10 空以上多空题有效正确率为 0%",
    "9B 总体 78.95% 但宏平均仅 45.33%，只看总体会严重误判",
], 0.7, 6.35, 12.2, 0.95, font_size=11.5)
add_footer(s, 4)

# 5 subject
s = add_slide("分学科：数学始终最难，文科最先饱和", "颜色越深准确率越高；学科按平均难度从难到易从左到右")
add_img(s, "fig03_subject_heatmap.png", 0.45, 1.4, 9.3, 5.5)
add_bullets(s, [
    "数学 31.2% → 70.2%（+38.98pp），27B 仍最低",
    "历史 66.2%→96.6%，地理 56.2%→99.0%，道法 77.5%→99.0%",
    "27B 区分度：数学 > 英语 90.1% > 化学 90.6% > 物理/生物 92.8%",
    "共同有效样本排序与各自有效样本一致",
], 9.85, 1.6, 3.15, 5.0, font_size=11.5)
add_footer(s, 5)

# 6 stage + anomaly maybe split slides
s = add_slide("分学段与 9B→27B 提升结构", "所有规模均为初中高于高中；9B→27B 数学贡献约 59%~64% 净增")
add_img(s, "fig04_stage.png", 0.4, 1.45, 6.6, 4.7)
add_img(s, "fig07_change_9b_27b.png", 6.9, 1.45, 6.1, 4.7)
add_bullets(s, [
    "初中-高中分差：6.44 / 8.41 / 8.77 / 6.37 / 4.43pp（27B 最小）",
    "9B→27B：单选改善 976/退步 286；多选 44/7；填空 34/5",
    "数学净增 444 题最多，化学 +118、历史 +56",
], 0.7, 6.25, 12.2, 1.0, font_size=11.5)
add_footer(s, 6)

# 7 anomaly
s = add_slide("异常输出：小模型的格式遵从问题很突出", "共 807 条异常 / 49,980 条 = 1.61%；随规模急剧下降")
add_img(s, "fig05_anomalies.png", 0.45, 1.45, 7.7, 4.9)
add_bullets(s, [
    "0.8B：637 条（6.37%），invalid_format 574：单选输出带圈数字/非选项键，或多选把 AB 放进一个字符串",
    "2B：153 条（1.53%），parse_error 131：JSON 后追加解析文字/转义换行",
    "4B 8 / 9B 6 / 27B 3：单选多答、填空长度不符、长数字被 128 token 截断",
    "宽容解析可恢复：0.8B 39 条(14 对)、2B 77 条(47 对)，覆盖率略升但准确率基本持平",
    "主要来自格式遵从、截断与严格解析，不是题目问题",
], 8.35, 1.55, 4.6, 5.2, font_size=11.2)
add_footer(s, 7)

# 8 conclusions
s = add_slide("结论、边界与建议", "任务1.1 Qwen3.5 五模型")
add_bullets(s, [
    "规模效应显著：27B（86.51% 总体 / 59.85% 宏平均）明显优于 9B（78.95% / 45.33%），数学与多选是主要提升点",
    "4B→9B 平台期明显（总体仅 +3.39pp、宏平均 +3.87pp）；预算/显存受限时 4B 的性价比可能优于 9B",
    "小模型（0.8B/2B）主要瓶颈是格式遵从与覆盖率，不是单纯知识能力；建议同时报告总体、宏平均、覆盖率、异常率",
    "9B→27B：数学净增 444 题（占六成），单选题改善 976/退步 286，多选改善 44/退步 7，提升不是靠乱猜",
    "边界：单随机种子、INT8 非原精度、max_new_tokens=128、27B 批次 16/8/12、填空暂定规则、最终账单未核验",
    "建议：待课程填空题统一规则发布后用原始输出重判；如需更强结论可补重复种子/原精度/批次不变性实验",
], 0.8, 1.5, 11.9, 5.3, font_size=13.5)
add_footer(s, 8)

pptx_path = os.path.join(OUTDIR, "任务1.1_Qwen3.5五模型分析汇报.pptx")
prs.save(pptx_path)
print("pptx saved:", pptx_path)
