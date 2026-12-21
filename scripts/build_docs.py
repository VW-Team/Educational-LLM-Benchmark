# -*- coding: utf-8 -*-
"""生成分析报告（Markdown / CSV / Word / PPT）。依赖 generate_report.py 计算好的指标。"""
import csv
import os

import numpy as np
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from pptx import Presentation
from pptx.util import Inches as PInches, Pt as PPt
from pptx.dml.color import RGBColor as PRGB

import generate_report as G
from generate_report import (
    ROOT, OUTDIR, FIGDIR, docs, order, models, metrics, name_of, provider_of, tier_of,
    modelid_of, common_n, common_ids, zero_ids, subject_order, subjects, subj_matrix,
    stage_matrix, multi_loss, correct_count_by_q, sole_correct_by_model, tier_avg,
    prov_avg, anom_detail, ids, meta, qtype_by_id, total_cost,
)


def f2(x):
    return "-" if x is None else f"{x*100:.2f}%"


# 常用聚合量
def mean_subject(sub):
    vals = [subj_matrix[sub][s] for s in order if subj_matrix[sub][s] is not None]
    return float(np.mean(vals))

subject_mean = {sub: mean_subject(sub) for sub in subjects}
stage_gap = {s: stage_matrix["初中"][s] - stage_matrix["高中"][s] for s in order}
avg_gap = float(np.mean(list(stage_gap.values())))
hard_math = sum(1 for i in zero_ids if meta[i]["subject"] == "数学")
hard_eng = sum(1 for i in zero_ids if meta[i]["subject"] == "英语")
hard_fill = sum(1 for i in zero_ids if qtype_by_id[i] == "fill_blank")
hard_single = sum(1 for i in zero_ids if qtype_by_id[i] == "single_choice")
hard_hs = sum(1 for i in zero_ids if meta[i]["school_stage"] == "高中")
all_correct = correct_count_by_q.get(len(docs), 0)
total_expected = sum(docs[s]["summary"]["expected"] for s in order)
total_anoms = sum(docs[s]["summary"]["anomalies"] for s in order)
anom_rate_all = total_anoms / total_expected
best_macro = docs[order[0]]["summary"]["macro_by_type"]
worst_macro = docs[order[-1]]["summary"]["macro_by_type"]
report_title = "大型商用大模型学科题库评测结果分析报告"

thinking_note = {
    "qwen38-flash": "关闭（enable_thinking=false）", "qwen37-plus": "关闭（enable_thinking=false）",
    "qwen4-max": "关闭（enable_thinking=false）", "qwen38-max": "关闭（enable_thinking=false）",
    "deepseek-v41-flash": "关闭（thinking.type=disabled）", "deepseek-v4-pro": "关闭（thinking.type=disabled）",
    "glm-53-flash": "始终开启，reasoning_effort=low", "glm-54": "始终开启，reasoning_effort=low",
    "kimi-k31-pro": "reasoning_effort=low（不支持关闭）",
}

# ---------- CSV ----------
csv_path = os.path.join(OUTDIR, "analysis_tables.csv")
with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["排名", "模型", "模型ID", "厂商", "档位", "应测", "有效", "覆盖率", "异常", "异常率", "总体准确率", "题型宏平均",
                "单选准确率", "多选完全匹配率", "填空规范化匹配率", "共同有效样本准确率", "共同有效样本量", "缺失题数",
                "test估算费用(元)", "prompt_tokens", "completion_tokens"])
    for rank, s in enumerate(order, 1):
        su = docs[s]["summary"]; bt = su["by_type"]
        w.writerow([rank, metrics[s]["name"], metrics[s]["model_id"], metrics[s]["provider"], metrics[s]["tier"],
                    su["expected"], su["valid"], round(su["coverage"], 6), su["anomalies"], round(su["anomaly_rate"], 6),
                    round(su["accuracy"], 6), round(su["macro_by_type"], 6),
                    round(bt["single_choice"]["accuracy"], 6), round(bt["multiple_choice"]["accuracy"], 6),
                    round(bt["fill_blank"]["accuracy"], 6),
                    round(metrics[s]["common_acc"], 6), common_n, metrics[s]["common_missing"],
                    round(metrics[s]["cost"], 2), metrics[s]["prompt_tokens"], metrics[s]["completion_tokens"]])

# ---------- Markdown ----------
md = []
md.append(f"# {report_title}\n")
md.append("**期末大作业 · 商用模型评测与数据分析**  \n评测日期：2026-12-15  \n提交人：农晓红\n")
md.append("## 摘要\n")
md.append(
    f"- 本次评测在统一 prompt（`mt5-prompt-v1`）、统一评分口径下，对 **9 个商用大模型**（阿里云百炼 4 个 Qwen、DeepSeek 2 个、智谱 2 个、Kimi 1 个）完成了 **test 集 9,996 题**的全量评测（9,587 单选、147 多选、262 填空；4 道复核暂缓题已剔除）。每个模型均提交完整逐题记录并通过格式与统计校验。\n"
    f"- **主成绩（题型宏平均）排名**：Kimi K3.1-Pro **{f2(best_macro)}** 第一；GLM-5.4 **{f2(docs['glm-54']['summary']['macro_by_type'])}** 第二；GLM-5.3-Flash **{f2(docs['glm-53-flash']['summary']['macro_by_type'])}** 第三；最低为 Qwen3.8-Flash **{f2(worst_macro)}**，最高与最低相差 **{(best_macro-worst_macro)*100:.1f} 个百分点**。\n"
    f"- **总体准确率**最高为 Kimi K3.1-Pro **{f2(docs['kimi-k31-pro']['summary']['accuracy'])}**，其次是 Qwen4-Max **{f2(docs['qwen4-max']['summary']['accuracy'])}**、GLM-5.4 **{f2(docs['glm-54']['summary']['accuracy'])}**。\n"
    "- **题型差异显著**：单选普遍在 90%～97%，多选在 46.6%～91.8%，填空在 42.4%～59.2%；**多选和填空是主要失分点，也是拉开模型差距的关键**。\n"
    f"- **学科差异显著**：数学平均准确率仅 **{subject_mean['数学']*100:.1f}%**（各模型 73.0%～94.5%），是最难的学科；英语约 {subject_mean['英语']*100:.1f}%；其余学科多在 92%～100%。初中整体高于高中，平均高 **{avg_gap*100:.1f} 个百分点**。\n"
    f"- **性价比**：GLM-5.3-Flash 以约 **¥{metrics['glm-53-flash']['cost']:.2f}** 的 test 费用取得 **{f2(docs['glm-53-flash']['summary']['macro_by_type'])}** 宏平均，性价比最突出；Kimi K3.1-Pro 能力最强但 test 费用约 **¥{metrics['kimi-k31-pro']['cost']:.2f}**，占全部费用的 {metrics['kimi-k31-pro']['cost']/total_cost*100:.0f}% 左右。\n"
    f"- **异常情况**：9 个模型合计异常 **{total_anoms} / {total_expected:,} 条（{anom_rate_all*100:.3f}%）**，主要包括思考超长截断、未按 JSON 输出、格式不合规以及平台内容审核拦截；均按规则如实记录，不是数据集缺陷，也不影响“完整评测”的认定。全部模型共同有效样本 **{common_n:,} 题**，基于共同样本的可比得分与全量得分差异均小于 0.2 个百分点。\n"
)
md.append("> 说明：填空题评分目前按“NFKC 全半角归一 + 首尾空白 + 简单数值等价”的保守口径执行；课程组正式公布统一规范化/容差规则后，可用同一份原始输出重新判分，无需重新调用 API，填空题分数可能上浮。\n")

md.append("## 1. 评测设计与执行过程\n")
md.append("### 1.1 数据与评测范围\n")
md.append("- 使用 `mT5微调数据` 的 `dev.json`（1,000 题）和 `test.json`（9,996 题盲测输入）作为评测输入；`测试版.zip` 提供 `school_stage`、`subject`、`grade` 等元数据用于分学段/分学科统计。\n- 统一评测范围为暂缓复核后实际可用的 **9,996 个 test ID**；`复核清单.json` 中的 4 道 test 暂缓题（及 1 道 train 题）不进入评测，也不记为模型漏答。\n- 数据划分：train 10,000 题本次未用于商用模型评测（商用模型仅通过 API 调用，不进行微调）；dev 1,000 题仅用于验证输出格式、提示词和评分逻辑；正式成绩全部来自 test 9,996 题。\n")
md.append("### 1.2 评测模型与调用配置\n")
md.append("| 模型 | 平台 | 档位 | API 模型 ID | 思考模式 | temperature | max_tokens |")
md.append("|---|---|---|---|---|---:|---:|")
for s in order:
    m = next(x for x in models if x["slug"] == s)
    md.append(f"| {name_of[s]} | {provider_of[s]} | {tier_of[s]} | `{modelid_of[s]}` | {thinking_note.get(s,'')} | {m.get('temperature')} | {m.get('max_tokens')} |")
md.append("\n> Kimi K3.1-Pro 官方接口只允许 `temperature=1`，其余模型设置为 0。所有模型均使用同一份 `mt5-prompt-v1` 提示词（要求只输出 `{\"prediction\":[...]}` JSON）。\n")

md.append("### 1.3 执行流程\n")
md.append(
    "1. **环境与数据准备**：解压 mT5 数据、评分键与测试版元数据；核对 9,996 个 test ID 在三个文件中完全对齐，剔除 4 道暂缓题。\n"
    "2. **冒烟测试**：每个模型先跑 dev 前 5 题，检查 API 连通性、模型 ID、思考开关和 JSON 输出格式，处理了 DeepSeek 压缩响应/模型名、GLM 始终思考、Kimi temperature=1 与限流等问题。\n"
    "3. **dev 集验证**：每个模型跑 1,000 题 dev，检查覆盖率 ≥95% 且解析正常，作为进入 test 的门槛。\n"
    "4. **冻结配置**：确定 prompt、模型版本、temperature、max_tokens、extra_body（思考模式）后不再调整。\n"
    "5. **test 正式评测**：逐模型跑 9,996 题，原始响应逐题追加写入 `runs/<模型>/test.jsonl`，支持断点续跑与失败重试；每题记录 `content`、`usage`、`finish_reason`、`latency_ms`、`timestamp`。\n"
    "6. **解析与评分**：从输出中提取 JSON `{\"prediction\":[...]}`，按题型校验格式（单选一个合法选项、多选键集合、填空数组长度=空位数），按评分键判定 1/0 或异常；生成 `Predictions_<模型>_<轮次>.json`。\n"
    "7. **校验与汇总**：用 `validate_submission.py` 校验每条记录 id 唯一、覆盖全部 9,996 个 id、字段合法、summary 与逐题统计一致；再汇总全部模型并做分析。\n"
)
md.append("### 1.4 评分与异常口径\n")
md.append(
    "- 单选：选项键完全匹配得 1，否则 `incorrect`。\n"
    "- 多选：集合完全相等得 1；否则按缺失/多余情况细分 `missing_options`、`extra_options`、`missing_and_extra_options`。\n"
    "- 填空：按 `accepted_per_blank` 逐空做 NFKC 全半角归一、首尾空白处理与简单数值等价（如 `1/2` 与 `0.5`），全部空正确得 1，否则 `incorrect`。\n"
    "- 异常（`prediction: null, score: null`）：`missing_prediction`（模型给出空 prediction）、`not_attempted`（无请求记录）、`request_failed`（请求失败）、`parse_error`（无法解析为 JSON）、`invalid_format`（JSON 结构/选项/空位数不合规）。异常不计入正确或答错，单独计入异常率与覆盖率。\n"
    "- 宏平均：三种题型得分率（正确数 / 有效作答数）等权平均；某题型没有有效作答时该轮宏平均填 `null`。\n"
)

md.append("## 2. 总体结果\n")
md.append("![总体排名](figures/fig01_macro_ranking.png)\n")
md.append("| 排名 | 模型 | 厂商 | 档位 | 有效/应测 | 覆盖率 | 总体准确率 | 题型宏平均 | 单选 | 多选 | 填空 | 异常 | 估算费用(元) |")
md.append("|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
for rank, s in enumerate(order, 1):
    su = docs[s]["summary"]; bt = su["by_type"]
    md.append(f"| {rank} | {name_of[s]} | {provider_of[s]} | {tier_of[s]} | {su['valid']}/{su['expected']} | {f2(su['coverage'])} | "
              f"{f2(su['accuracy'])} | **{f2(su['macro_by_type'])}** | {f2(bt['single_choice']['accuracy'])} | "
              f"{f2(bt['multiple_choice']['accuracy'])} | {f2(bt['fill_blank']['accuracy'])} | {su['anomalies']} | ¥{metrics[s]['cost']:.2f} |")
md.append(
    f"\n**主要观察**：\n\n"
    f"- 按主成绩（题型宏平均），Kimi K3.1-Pro（{f2(best_macro)}）> GLM-5.4（{f2(docs['glm-54']['summary']['macro_by_type'])}）> GLM-5.3-Flash（{f2(docs['glm-53-flash']['summary']['macro_by_type'])}）> Qwen4-Max（{f2(docs['qwen4-max']['summary']['macro_by_type'])}）> Qwen3.8-Max（{f2(docs['qwen38-max']['summary']['macro_by_type'])}），其余依次为 Qwen3.7-Plus、DeepSeek V4-Pro、DeepSeek V4.1-Flash、Qwen3.8-Flash。\n"
    f"- 按**总体准确率**看，Kimi K3.1-Pro {f2(docs['kimi-k31-pro']['summary']['accuracy'])} 最高，Qwen4-Max {f2(docs['qwen4-max']['summary']['accuracy'])} 第二，GLM-5.4 {f2(docs['glm-54']['summary']['accuracy'])} 第三；由于 test 单选题占 95.9%（9,587/9,996），总体准确率更多反映单选表现，因此主成绩采用题型宏平均更能区分多选和填空。\n"
    f"- 按档位平均（样本量不同，仅供参考）：轻量档 3 个模型平均宏平均 {tier_avg['轻量']['macro']*100:.1f}%，中档 1 个 {tier_avg['中档']['macro']*100:.1f}%，旗舰档 5 个 {tier_avg['旗舰']['macro']*100:.1f}%；旗舰整体更强，但 GLM-5.3-Flash 这一轻量模型表现超过多个旗舰。\n"
    f"- 按厂商平均：智谱（2 个）平均宏平均 {prov_avg['智谱 BigModel']['macro']*100:.1f}%，Kimi（1 个）{prov_avg['Kimi 开放平台']['macro']*100:.1f}%，阿里云百炼（4 个）{prov_avg['阿里云百炼']['macro']*100:.1f}%，DeepSeek（2 个）{prov_avg['DeepSeek 开放平台']['macro']*100:.1f}%。\n"
)

md.append("## 3. 分题型分析\n")
md.append("![分题型表现](figures/fig02_type_accuracy.png)\n")
md.append(
    f"- **单项选择题**：整体最好，9 个模型在 90.1%～97.3% 之间；Kimi（97.3%）最高，Qwen4-Max（95.0%）和 GLM-5.4（94.5%）次之，Qwen3.8-Flash（90.1%）最低。单选共 9,587 题，是总体准确率的主要权重来源。\n"
    f"- **多项选择题**：差异最大，最高 Kimi 91.8%，最低 Qwen3.8-Flash 46.6%，极差达 45.2 个百分点。GLM 系列表现突出（GLM-5.4 81.5%、GLM-5.3-Flash 72.3%），Qwen 与 DeepSeek 系列多在 48%～63%。\n"
    f"- **填空题**：整体最低，所有模型都在 42.4%～59.2%，Kimi 59.2% 最高、GLM-5.3-Flash 58.5% 第二，Qwen3.8-Flash 42.4% 最低。由于 test 填空包含 27 道 10 空及以上的多空题，且数学/理化答案写法多样，严格字符串规范化会拉低匹配率；这一项分数是**保守下限**。\n"
)
md.append("![多选题错误类型](figures/fig08_multichoice_errors.png)\n")
md.append(
    "**多选题错误类型**（图 8）：各模型的失分模式不同——DeepSeek V4.1-Flash 的 74 道错题中有 35 道是 **多选**（过度自信/多选）；Qwen3.8-Flash、Qwen3.7-Plus、DeepSeek V4-Pro 以 **漏选** 或“漏选且多选”为主；GLM-5.4 仅 20 道漏选、3 道多选、4 道两者兼有；Kimi 仅 6 道漏选、5 道多选、1 道两者兼有。说明多选成绩差异主要来自“是否敢选全/不瞎选”的策略差异，而不仅是知识能力。\n"
)
md.append("**填空题补充分析**：\n")
md.append(
    "- 单空题（229 题）与 10 空及以上多空题（27 题）准确率相近（单空约 43%～54%，多空约 41%～52%），说明多空题不是填空低分的主因；关键原因是**数学表达式、分数、根号、LaTeX 写法差异**在保守规范化下被判错。\n"
    "- 典型例子（模型答案 vs 评分键接收答案）：`√2` vs `√(2)`、`50/99` vs `(50)/(99)`、`9` vs `9（答案不唯一）`、`m+n=10` vs `m+n＝10．`、`3×10^{-7}` vs `3\\times 10 ^ { -7 }`、`{1,3}` vs `1,3`。\n"
    "- 结论：在课程组公布正式填空题规范化/容差规则前，建议报告同时给出“当前口径”和“按统一规则重新判分”的结果，避免低估模型真实能力。\n"
)

md.append("## 4. 分学科与分学段分析\n")
md.append("![学科热力图](figures/fig03_subject_heatmap.png)\n")
md.append(
    f"- **数学是最难学科**：9 个模型的数学准确率均值仅 **{subject_mean['数学']*100:.1f}%**，范围 73.0%（Qwen3.8-Flash）到 94.5%（Kimi）；GLM-5.3-Flash（89.3%）和 GLM-5.4（89.9%）在数学上表现出乎意料地强，超过 Qwen4-Max（85.8%）和 Qwen3.8-Max（82.5%）。\n"
    f"- **英语次难**：平均 {subject_mean['英语']*100:.1f}%，模型间差异较小（90.0%～92.1%）。\n"
    f"- **文科与记忆类学科普遍高**：历史平均 {subject_mean['历史']*100:.1f}%、地理 {subject_mean['地理']*100:.1f}%、道德与法治 {subject_mean['道德与法治']*100:.1f}%，多数模型在 97%～100%；化学 {subject_mean['化学']*100:.1f}%、生物 {subject_mean['生物']*100:.1f}%、物理 {subject_mean['物理']*100:.1f}%。\n"
    "- 学科间差距（数学 vs 道德与法治约 15 个百分点）远大于模型间平均差距，说明**学科能力结构比总分更能刻画模型差异**。\n"
)
md.append("![学段对比](figures/fig04_stage.png)\n")
md.append(
    f"- **所有模型均为初中高于高中**，平均高出 **{avg_gap*100:.1f} 个百分点**（差距最大的是 DeepSeek V4.1-Flash 和 GLM-5.3-Flash，约 5.0～5.1 个百分点；Kimi 差距最小，约 3.0 个百分点）。\n"
    "- 高中题目占比 62.6%（6,260/9,996），且高中数学/物理/化学推理更深，是模型失分的主要来源。\n"
)

md.append("## 5. 费用与性价比分析\n")
md.append("![费用与准确率](figures/fig05_cost_vs_macro.png)\n")
md.append("| 模型 | test 输入 token | test 输出 token | 估算费用(元) | 题型宏平均 | 每 1% 宏平均费用(元) |")
md.append("|---|---:|---:|---:|---:|---:|")
for s in sorted(order, key=lambda x: metrics[x]["cost"]):
    su = docs[s]["summary"]; cost = metrics[s]["cost"]
    per = cost / (su["macro_by_type"] * 100) if su["macro_by_type"] else None
    md.append(f"| {name_of[s]} | {metrics[s]['prompt_tokens']:,} | {metrics[s]['completion_tokens']:,} | ¥{cost:.2f} | {f2(su['macro_by_type'])} | ¥{per:.2f} |")
md.append(
    f"\n- **总费用**：9 个模型 test 阶段估算合计约 **¥{total_cost:.1f}**（加上 dev 阶段约另增 ¥20 左右；按各平台参考价估算，实际账单受闲时优惠、限时折扣、缓存等影响）。\n"
    f"- **性价比最高**：GLM-5.3-Flash，费用仅 ¥{metrics['glm-53-flash']['cost']:.2f}，宏平均 {f2(docs['glm-53-flash']['summary']['macro_by_type'])}，超过价格约 7～8 倍的 Qwen4-Max（¥{metrics['qwen4-max']['cost']:.2f}）和 Qwen3.8-Max（¥{metrics['qwen38-max']['cost']:.2f}）。\n"
    f"- **低预算可选**：Qwen3.8-Flash（¥{metrics['qwen38-flash']['cost']:.2f}）、DeepSeek V4.1-Flash（¥{metrics['deepseek-v41-flash']['cost']:.2f}）、GLM-5.3-Flash（¥{metrics['glm-53-flash']['cost']:.2f}），三者费用都在 ¥5 以内，但性能相差约 15 个宏平均百分点。\n"
    f"- **旗舰溢价**：Kimi K3.1-Pro 宏平均最高但费用约 ¥{metrics['kimi-k31-pro']['cost']:.2f}，约为 GLM-5.4 的 {metrics['kimi-k31-pro']['cost']/metrics['glm-54']['cost']:.1f} 倍；如果预算敏感，GLM-5.4（¥{metrics['glm-54']['cost']:.2f}，宏平均 {f2(docs['glm-54']['summary']['macro_by_type'])}）是更有性价比的旗舰。\n"
    "- 注意：DeepSeek 官方 API 在空闲时段半价（工作日 18:00 后、周末及节假日），本报告按配置中的参考单价估算，未逐时区分峰谷价；GLM/千问有部分限时折扣，实际花费以账单为准。\n"
)

md.append(f"## 6. 共同有效样本可比性（按评测要求）\n")
md.append(
    f"按评测要求，比较不同模型时应使用**各方共同有效的题目**计算可比得分。9 个模型全部有效的共同样本为 **{common_n:,} 题**（等于 9,996 减去 9 个模型异常题号的并集 59 题），每个模型相对共同样本的缺失题数均为 59 题。\n"
)
md.append("| 模型 | 全量有效题准确率 | 共同样本(9,937题)准确率 | 差异(百分点) |")
md.append("|---|---:|---:|---:|")
for s in order:
    a = docs[s]["summary"]["accuracy"]; c = metrics[s]["common_acc"]
    md.append(f"| {name_of[s]} | {f2(a)} | {f2(c)} | {(c-a)*100:+.2f} |")
md.append(
    "\n各模型在共同样本上的可比得分与全量得分差异均不超过 ±0.2 个百分点，**排名顺序完全不变**，说明异常题对不同模型的影响极小，结论稳健。\n"
)

md.append("## 7. 题目难度与模型一致性\n")
md.append("![难度分布](figures/fig07_difficulty.png)\n")
md.append(
    f"- **简单题高度一致**：有 **{all_correct:,} 题（{all_correct/len(ids)*100:.1f}%）被全部 9 个模型答对**；被 8 个模型答对的 {correct_count_by_q.get(8,0)} 题（{correct_count_by_q.get(8,0)/len(ids)*100:.1f}%）。说明 test 集大部分题目对当前商用模型已不构成挑战。\n"
    f"- **模型都能错的硬题**：**{len(zero_ids)} 题（{len(zero_ids)/len(ids)*100:.1f}%）9 个模型全部答错**；其中填空题 {hard_fill} 题、单选 {hard_single} 题；学科分布为数学 {hard_math} 题、英语 {hard_eng} 题，其余历史 11、化学 5、道德与法治 2、生物 2、物理 1；学段以高中为主（{hard_hs} 题，{hard_hs/len(zero_ids)*100:.0f}%）。\n"
    "- 全模型都错的代表性题目：数学填空题（如球内接正三棱柱侧面积最大值、双曲线离心率、数列新定义）和英语长阅读推断题；这些题或者答案写法复杂，或者推理链较长，值得在后续分析中重点看。\n"
    f"- **独有正确题**：仅 1 个模型答对的题共 {sum(sole_correct_by_model.values())} 题；其中 Kimi 独有 {sole_correct_by_model.get('kimi-k31-pro',0)} 题最多，说明 Kimi 在少数难题上有额外优势；其他模型独有正确题均在 2～7 题之间。\n"
)

md.append("## 8. 异常与失败分析\n")
md.append("![异常构成](figures/fig06_anomalies.png)\n")
md.append("| 模型 | 异常题数 | 异常率 | 思考超长截断 | 非 JSON 文本 | 格式不合规 | 内容审核拦截 | 其他请求失败 |")
md.append("|---|---:|---:|---:|---:|---:|---:|---:|")
for s in order:
    su = docs[s]["summary"]; ad = metrics[s]["anom_detail"]
    md.append(f"| {name_of[s]} | {su['anomalies']} | {f2(su['anomaly_rate'])} | {ad.get('truncated',0)} | {ad.get('non_json_text',0)} | {ad.get('invalid_format',0)} | {ad.get('content_filter',0)} | {ad.get('other_request_failed',0)} |")
md.append(
    f"\n- 合计异常 **{total_anoms} 条 / {total_expected:,} 条 = {anom_rate_all*100:.3f}%**；覆盖率除 GLM-5.3-Flash（99.65%）外均在 99.88% 以上，4 个模型（Qwen3.7-Plus、Qwen3.8-Max、DeepSeek 两个）异常为 0。\n"
    "- 原因分类：\n"
    "  1. **思考超长截断**（34 条，主要是 GLM-5.3-Flash）：`max_tokens` 用完（`finish_reason=length`），模型在给出最终 JSON 之前就用完了额度；不是题目损坏。\n"
    "  2. **非 JSON 文本**（11 条，主要是 Qwen4-Max 9 条）：模型直接输出自然语言推理和“答案是 X”，未遵守只输出 JSON 的指令。\n"
    "  3. **格式不合规**（9 条，GLM-5.4 5 条、GLM-5.3-Flash 3 条、Qwen4-Max 1 条）：如单选返回 `[\"A\",\"D\"]`、空数组等。\n"
    "  4. **内容审核拦截**（10 条）：部分历史/政治题（中美关系、辛亥革命、西安事变）与英语阅读材料被厂商 API 安全审核判为敏感而返回 400；属于平台审核策略，不是题目或答案错误。\n"
    "- 同一题号被 2 个模型异常的情况有 5 题（如 `t_b14846…` 被 Qwen3.8-Flash/Qwen4-Max 同时审核拦截；`t_3e208…`、`t_4f37…` 被两个 GLM 模型同时思考超长截断），说明个别题目确实会稳定触发某类模型/平台的边界。\n"
    "- 按评测规则，所有应测 id 均已提交记录，异常以 `prediction:null, score:null, loss_reason` 如实记录并计入覆盖率/异常率；**不是未完成评测**，也不应把异常当漏答删除。\n"
)

md.append("## 9. 结论与建议\n")
md.append(
    f"1. **能力格局**：Kimi K3.1-Pro 在主成绩和总体准确率上均领先（宏平均 {f2(best_macro)}、总体 {f2(docs['kimi-k31-pro']['summary']['accuracy'])}），GLM-5.4 是最强性价比旗舰（宏平均 {f2(docs['glm-54']['summary']['macro_by_type'])}、费用 ¥{metrics['glm-54']['cost']:.2f}）；GLM-5.3-Flash 是轻量档最大黑马（宏平均 {f2(docs['glm-53-flash']['summary']['macro_by_type'])}、费用 ¥{metrics['glm-53-flash']['cost']:.2f}），综合性价比最高。\n"
    "2. **题型策略**：单选已接近饱和（90%+），后续提升空间主要在**多选题的完整选全/避免多选**和**填空题的规范化表达**；报告与教学应用应重点针对这两类题型。\n"
    "3. **学科短板**：数学是各模型共同短板且差距最大（73.0%～94.5%），英语次之；文科类已达 97%～100%，继续投入边际收益低。\n"
    "4. **成本建议**：预算有限时优先 GLM-5.3-Flash 或 DeepSeek V4.1-Flash 跑全量；需要旗舰效果可选 GLM-5.4 或 Qwen4-Max；Kimi K3.1-Pro 仅在追求最高分且预算充足时使用，并可通过降 reasoning_effort、控制并发减少费用。\n"
    "5. **评分口径**：尽快按课程组统一规则做填空题重新判分（只需对已有原始输出重跑 `score.py`，无需重新调用 API），避免因格式差异低估模型，尤其是数学和 GLM/Qwen 模型。\n"
    "6. **评测规范**：完整评测指覆盖全部 9,996 个应测 id 并提交记录，异常是正常指标的一部分；本次全部 9 个模型均满足，且共同有效样本 9,937 题的可比排名与全量一致。\n"
)

md.append("## 10. 后续如何接入和分析其他人的评测结果\n")
md.append(
    "后续拿到其他小组/其他模型的 `Predictions_<模型>_<轮次>.json` 后，可按以下步骤合并分析：\n\n"
    "1. 检查文件是否符合提交规范：包含 `model_id/model_version/run_id/split/config/summary/predictions`；`predictions` 覆盖全部 9,996 个 test ID 且 id 唯一。\n"
    "2. 把其他组的文件放到 `评测工程\\output\\`（或新建 `other_outputs\\` 目录），统一使用 test 的 9,996 个 id 口径；4 道暂缓题不要算作漏答。\n"
    "3. 计算**共同有效样本**（所有被比较模型都有效作答的题目交集），在此交集上重算准确率/宏平均，并注明共同样本量和各模型缺失题数——评测要求明确要求比较不同模型时使用共同有效题目。\n"
    "4. 分学段、分学科、分题型拆解；关注异常率（尤其其他模型的 `parse_error`/`invalid_format` 是否异常高，可能影响成绩可信度）。\n"
    "5. 用统一脚本合并：本工程提供 `scripts/compare_submissions.py`，可直接读取多个提交文件并输出对比表与可比得分。\n"
)

md.append("## 附录 A. 全部模型分学科准确率（%）\n")
md.append("| 模型 | " + " | ".join(subject_order) + " |")
md.append("|---|" + "---:|" * len(subject_order))
for s in order:
    md.append(f"| {name_of[s]} | " + " | ".join(f"{subj_matrix[sub][s]*100:.1f}" for sub in subject_order) + " |")
md.append("\n## 附录 B. 全部模型分学段准确率（%）\n")
md.append("| 模型 | 初中 | 高中 | 差值(初中-高中) |")
md.append("|---|---:|---:|---:|")
for s in order:
    md.append(f"| {name_of[s]} | {stage_matrix['初中'][s]*100:.2f} | {stage_matrix['高中'][s]*100:.2f} | {stage_gap[s]*100:+.2f} |")
md.append("\n## 附录 C. 交付文件\n")
md.append("- 提交文件：`output/Predictions_<slug>_run-01.json`（9 个模型）\n- 汇总表：`output/summary_all_test_run-01.md` / `.csv`\n- 原始响应：`runs/<slug>/test.jsonl`、`runs/<slug>/dev.jsonl`\n- 分析数据：`分析汇报/analysis_tables.csv`、`分析汇报/analysis_metrics.json`\n- 图表：`分析汇报/figures/fig01~fig08.png`\n")

md_path = os.path.join(OUTDIR, "评测结果分析报告.md")
open(md_path, "w", encoding="utf-8").write("\n".join(md))
print("markdown saved:", md_path)

# ---------- Word ----------
def set_run_font(run, size=10.5, bold=False, color=None, name="Microsoft YaHei"):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor(*color)


def add_para(doc, text="", size=10.5, bold=False, color=None, space_after=6):
    p = doc.add_paragraph()
    r = p.add_run(text)
    set_run_font(r, size=size, bold=bold, color=color)
    p.paragraph_format.space_after = Pt(space_after)
    return p


def add_heading(doc, text, level=1):
    p = doc.add_paragraph()
    r = p.add_run(text)
    set_run_font(r, size={1: 16, 2: 13.5, 3: 11.5}.get(level, 11), bold=True, color=(0x1F, 0x4E, 0x79))
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(6)
    return p


def add_table(doc, headers, rows, font_size=8.5, header_fill="1F4E79"):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr = t.rows[0].cells
    for i, h in enumerate(headers):
        hdr[i].text = ""
        p = hdr[i].paragraphs[0]
        r = p.add_run(str(h))
        set_run_font(r, size=font_size, bold=True, color=(0xFF, 0xFF, 0xFF))
        tcPr = hdr[i]._tc.get_or_add_tcPr()
        shd = tcPr.makeelement(qn("w:shd"), {qn("w:fill"): header_fill})
        tcPr.append(shd)
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            p = cells[i].paragraphs[0]
            r = p.add_run(str(v))
            set_run_font(r, size=font_size)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


doc = Document()
sec = doc.sections[0]
sec.page_width, sec.page_height = Inches(8.27), Inches(11.69)
sec.left_margin = sec.right_margin = Inches(0.75)
sec.top_margin = sec.bottom_margin = Inches(0.7)
normal = doc.styles["Normal"]
normal.font.name = "Microsoft YaHei"
normal.font.size = Pt(10.5)
normal.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")

tp = doc.add_paragraph(); tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = tp.add_run(report_title); set_run_font(r, size=20, bold=True, color=(0x1F, 0x4E, 0x79))
sp = doc.add_paragraph(); sp.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = sp.add_run("期末大作业 · 商用模型评测与数据分析  |  2026-12-15  |  农晓红")
set_run_font(r, size=10, color=(0x66, 0x66, 0x66))

add_heading(doc, "摘要", 1)
for line in [
    "评测范围：9 个商用大模型（阿里云百炼 4 个 Qwen、DeepSeek 2 个、智谱 2 个、Kimi 1 个）× test 集 9,996 题（9,587 单选、147 多选、262 填空），统一提示词与评分口径，全部提交完整逐题记录并通过校验。",
    f"主成绩（题型宏平均）：Kimi K3.1-Pro {f2(best_macro)} 第一，GLM-5.4 {f2(docs['glm-54']['summary']['macro_by_type'])} 第二，GLM-5.3-Flash {f2(docs['glm-53-flash']['summary']['macro_by_type'])} 第三，Qwen3.8-Flash {f2(worst_macro)} 最低，极差 {(best_macro-worst_macro)*100:.1f} 个百分点。",
    "题型差异：单选 90.1%～97.3%、多选 46.6%～91.8%、填空 42.4%～59.2%；多选与填空是主要失分点。",
    f"学科差异：数学平均 {subject_mean['数学']*100:.1f}% 最难（各模型 73.0%～94.5%）；其余学科多在 90%～100%。所有模型初中高于高中，平均高 {avg_gap*100:.1f} 个百分点。",
    f"性价比：9 个模型 test 估算总费用约 ¥{total_cost:.1f}；GLM-5.3-Flash 仅约 ¥{metrics['glm-53-flash']['cost']:.2f} 即取得 {f2(docs['glm-53-flash']['summary']['macro_by_type'])} 宏平均，性价比最高；Kimi K3.1-Pro 能力最强但约 ¥{metrics['kimi-k31-pro']['cost']:.2f}。",
    f"异常与可比性：合计异常 {total_anoms}/{total_expected:,}（{anom_rate_all*100:.3f}%），不构成评测不完整；9 个模型共同有效样本 {common_n:,} 题，共同样本准确率与全量差异均小于 0.2 个百分点，排名不变。",
]:
    add_para(doc, "• " + line, size=10)
add_para(doc, "注：填空题目前采用保守规范化口径（全半角/首尾空白/简单数值等价）；课程组统一规则公布后可用原始输出重新判分，无需重新调用 API，填空分数可能上浮。", size=9, color=(0x66, 0x66, 0x66))

add_heading(doc, "1. 评测设计与执行过程", 1)
add_heading(doc, "1.1 数据与范围", 2)
for t in [
    "• 输入：mT5 格式 dev.json（1,000 题）与 test.json（9,996 题盲测），元数据（学段/学科/年级）来自测试版.zip。",
    "• 统一范围：暂缓复核后实际可用的 9,996 个 test ID；复核清单中的 4 道 test 暂缓题不进入评测、不记为漏答。",
    "• train 10,000 题未用于商用模型（不做微调）；dev 仅用于验证输出格式与调试；正式成绩全部来自 test。",
]:
    add_para(doc, t, size=10)
add_heading(doc, "1.2 模型与调用配置", 2)
rows = []
for s in order:
    m = next(x for x in models if x["slug"] == s)
    rows.append([name_of[s], provider_of[s], tier_of[s], modelid_of[s], thinking_note.get(s, ""), m.get("temperature"), m.get("max_tokens")])
add_table(doc, ["模型", "平台", "档位", "API 模型 ID", "思考模式", "temperature", "max_tokens"], rows, font_size=7.5)
add_para(doc, "所有模型使用同一份 mt5-prompt-v1 提示词；Kimi K3.1-Pro 官方只允许 temperature=1，其余设为 0。", size=9, color=(0x66, 0x66, 0x66))
add_heading(doc, "1.3 执行流程", 2)
for t in [
    "1）环境与数据准备：解压 mT5 数据、评分键、测试版元数据；核对 9,996 个 test ID 在三个文件中完全对齐，剔除 4 道暂缓题。",
    "2）冒烟测试：每模型先跑 dev 前 5 题，检查 API 连通性、模型 ID、思考开关和 JSON 输出格式。",
    "3）dev 集验证：每模型跑 dev 1,000 题，覆盖率≥95% 才允许进入 test。",
    "4）冻结配置：确定 prompt、模型版本、temperature、max_tokens、extra_body 后不再调整。",
    "5）test 正式评测：每模型跑 9,996 题；原始响应逐题追加写入 runs/<模型>/test.jsonl，支持断点续跑与失败重试。",
    "6）解析与评分：提取 JSON {\"prediction\":[...]}，按题型校验格式，对照评分键判 1/0 或异常。",
    "7）校验与汇总：校验全部应测 id 唯一覆盖、字段合法、summary 与逐题统计一致，再生成汇总和本报告。",
]:
    add_para(doc, t, size=10)
add_heading(doc, "1.4 评分与异常口径", 2)
for t in [
    "• 单选：选项键完全匹配 = 1；否则 0（loss_reason=incorrect）。",
    "• 多选：集合完全相等 = 1；否则按 missing_options / extra_options / missing_and_extra_options 细分。",
    "• 填空：按 accepted_per_blank 逐空比较（NFKC 全半角归一、首尾空白、简单数值等价），全部空正确 = 1。",
    "• 异常：missing_prediction / not_attempted / request_failed / parse_error / invalid_format；prediction 与 score 均为 null，单独统计覆盖率与异常率。",
    "• 题型宏平均：三种题型得分率（正确数 ÷ 有效作答数）等权平均；某题型无有效作答时填 null。",
]:
    add_para(doc, t, size=10)

add_heading(doc, "2. 总体结果", 1)
doc.add_picture(os.path.join(FIGDIR, "fig01_macro_ranking.png"), width=Inches(6.6))
rows = []
for rank, s in enumerate(order, 1):
    su = docs[s]["summary"]; bt = su["by_type"]
    rows.append([rank, name_of[s], tier_of[s], f2(su["accuracy"]), f2(su["macro_by_type"]),
                 f2(bt["single_choice"]["accuracy"]), f2(bt["multiple_choice"]["accuracy"]),
                 f2(bt["fill_blank"]["accuracy"]), f"¥{metrics[s]['cost']:.2f}"])
add_table(doc, ["排名", "模型", "档位", "总体准确率", "题型宏平均", "单选", "多选", "填空", "费用(元)"], rows, font_size=8)
add_para(doc, f"按主成绩（题型宏平均）：Kimi K3.1-Pro（{f2(best_macro)}）> GLM-5.4 > GLM-5.3-Flash > Qwen4-Max > Qwen3.8-Max > Qwen3.7-Plus > DeepSeek V4-Pro > DeepSeek V4.1-Flash > Qwen3.8-Flash（{f2(worst_macro)}）。总体准确率最高为 Kimi K3.1-Pro（{f2(docs['kimi-k31-pro']['summary']['accuracy'])}），其次 Qwen4-Max（{f2(docs['qwen4-max']['summary']['accuracy'])}）和 GLM-5.4（{f2(docs['glm-54']['summary']['accuracy'])}）。旗舰档平均宏平均 {tier_avg['旗舰']['macro']*100:.1f}%，轻量档 {tier_avg['轻量']['macro']*100:.1f}%，但 GLM-5.3-Flash 轻量模型超过多个旗舰。", size=10)

add_heading(doc, "3. 分题型分析", 1)
doc.add_picture(os.path.join(FIGDIR, "fig02_type_accuracy.png"), width=Inches(6.9))
for t in [
    "• 单选：整体最好（90.1%～97.3%），Kimi 97.3% 最高，Qwen3.8-Flash 90.1% 最低。",
    "• 多选：差异最大（46.6%～91.8%，极差 45.2 个百分点）；GLM 系列（GLM-5.4 81.5%、GLM-5.3-Flash 72.3%）和 Kimi（91.8%）明显强于 Qwen/DeepSeek（多在 48%～63%）。",
    "• 填空：整体最低（42.4%～59.2%），Kimi 59.2% 最高；严格规范化使数学/理化表达差异被计为错误，是保守下限。",
]:
    add_para(doc, t, size=10)
doc.add_picture(os.path.join(FIGDIR, "fig08_multichoice_errors.png"), width=Inches(6.4))
add_para(doc, "多选题错误模式：DeepSeek V4.1-Flash 74 道错题中有 35 道为多选；Qwen 系以漏选/混合为主；GLM-5.4 仅 20 漏选+3 多选+4 混合，Kimi 仅 6 漏选+5 多选+1 混合，显示多选成绩差异很大程度来自“选全/不瞎选”的策略。", size=10)
add_para(doc, "填空题：单空（229 题）与 10 空以上（27 题）准确率相近（约 43%～54%），低分主因是数学表达式/分数/根号/LaTeX 写法差异被保守规范化判错，例如 √2 vs √(2)、50/99 vs (50)/(99)、9 vs 9（答案不唯一）、m+n=10 vs m+n＝10．等。", size=10)

add_heading(doc, "4. 分学科与分学段分析", 1)
doc.add_picture(os.path.join(FIGDIR, "fig03_subject_heatmap.png"), width=Inches(6.9))
for t in [
    f"• 数学最难：平均 {subject_mean['数学']*100:.1f}%，范围 73.0%（Qwen3.8-Flash）～94.5%（Kimi）；GLM 两模型（89%+）在数学上超过 Qwen 系列。",
    f"• 英语次难：平均 {subject_mean['英语']*100:.1f}%（90.0%～92.1%）。历史 {subject_mean['历史']*100:.1f}%、地理 {subject_mean['地理']*100:.1f}%、道德与法治 {subject_mean['道德与法治']*100:.1f}% 普遍很高；化学 {subject_mean['化学']*100:.1f}%、生物 {subject_mean['生物']*100:.1f}%、物理 {subject_mean['物理']*100:.1f}%。",
    "• 学科间差距远大于模型间平均差距，学科能力结构比总分更能刻画模型差异。",
]:
    add_para(doc, t, size=10)
doc.add_picture(os.path.join(FIGDIR, "fig04_stage.png"), width=Inches(6.3))
add_para(doc, f"所有模型均为初中高于高中，平均高出 {avg_gap*100:.1f} 个百分点；高中题目占 62.6%，推理更深，是失分主要来源。", size=10)

add_heading(doc, "5. 费用与性价比分析", 1)
doc.add_picture(os.path.join(FIGDIR, "fig05_cost_vs_macro.png"), width=Inches(6.4))
rows = []
for s in sorted(order, key=lambda x: metrics[x]["cost"]):
    su = docs[s]["summary"]; cost = metrics[s]["cost"]
    per = cost / (su["macro_by_type"] * 100) if su["macro_by_type"] else 0
    rows.append([name_of[s], f"{metrics[s]['prompt_tokens']:,}", f"{metrics[s]['completion_tokens']:,}", f"¥{cost:.2f}", f2(su["macro_by_type"]), f"¥{per:.2f}"])
add_table(doc, ["模型", "输入 token", "输出 token", "估算费用(元)", "题型宏平均", "每 1% 宏平均费用"], rows, font_size=8)
for t in [
    f"• 9 个模型 test 估算总费用约 ¥{total_cost:.1f}（dev 另增约 ¥20）；按平台参考单价估算，实际受峰谷价、折扣、缓存影响。",
    f"• GLM-5.3-Flash 性价比最高：¥{metrics['glm-53-flash']['cost']:.2f} 获得 {f2(docs['glm-53-flash']['summary']['macro_by_type'])}，费用约为 Qwen4-Max/Qwen3.8-Max 的 1/7～1/8，却超过两者得分。",
    f"• 低预算可选 Qwen3.8-Flash（¥{metrics['qwen38-flash']['cost']:.2f}）、DeepSeek V4.1-Flash（¥{metrics['deepseek-v41-flash']['cost']:.2f}）、GLM-5.3-Flash（¥{metrics['glm-53-flash']['cost']:.2f}）。",
    f"• Kimi K3.1-Pro 费用约 ¥{metrics['kimi-k31-pro']['cost']:.2f}（约 GLM-5.4 的 {metrics['kimi-k31-pro']['cost']/metrics['glm-54']['cost']:.1f} 倍）；GLM-5.4（¥{metrics['glm-54']['cost']:.2f}）是更具性价比的旗舰。",
]:
    add_para(doc, t, size=10)

add_heading(doc, "6. 共同有效样本可比性", 1)
add_para(doc, f"按评测要求，比较不同模型应使用各方共同有效题目。9 个模型共同有效样本为 {common_n:,} 题（9,996 减去异常题号并集 59 题），每个模型缺失 59 题。", size=10)
rows = []
for s in order:
    a = docs[s]["summary"]["accuracy"]; c = metrics[s]["common_acc"]
    rows.append([name_of[s], f2(a), f2(c), f"{(c-a)*100:+.2f}"])
add_table(doc, ["模型", "全量准确率", "共同样本准确率", "差异(百分点)"], rows, font_size=8.5)
add_para(doc, "差异均不超过 ±0.2 个百分点，排名完全不变，说明异常题影响极小、结论稳健。", size=10)

add_heading(doc, "7. 题目难度与模型一致性", 1)
doc.add_picture(os.path.join(FIGDIR, "fig07_difficulty.png"), width=Inches(6.2))
for t in [
    f"• {all_correct:,} 题（{all_correct/len(ids)*100:.1f}%）被全部 9 个模型答对；被 8 个答对 {correct_count_by_q.get(8,0)} 题（{correct_count_by_q.get(8,0)/len(ids)*100:.1f}%）。",
    f"• {len(zero_ids)} 题（{len(zero_ids)/len(ids)*100:.1f}%）9 个模型全部答错：填空 {hard_fill}、单选 {hard_single}；数学 {hard_math}、英语 {hard_eng}、历史 11、化学 5、道德与法治 2、生物 2、物理 1；高中 {hard_hs} 题（{hard_hs/len(zero_ids)*100:.0f}%）。",
    f"• 仅 1 个模型答对的题共 {sum(sole_correct_by_model.values())} 题，Kimi 独有 {sole_correct_by_model.get('kimi-k31-pro',0)} 题最多。",
]:
    add_para(doc, t, size=10)

add_heading(doc, "8. 异常与失败分析", 1)
doc.add_picture(os.path.join(FIGDIR, "fig06_anomalies.png"), width=Inches(6.4))
rows = []
for s in order:
    su = docs[s]["summary"]; ad = metrics[s]["anom_detail"]
    rows.append([name_of[s], su["anomalies"], f2(su["anomaly_rate"]), ad.get("truncated", 0), ad.get("non_json_text", 0),
                 ad.get("invalid_format", 0), ad.get("content_filter", 0), ad.get("other_request_failed", 0)])
add_table(doc, ["模型", "异常数", "异常率", "思考截断", "非JSON", "格式不合规", "内容审核", "其他请求失败"], rows, font_size=7.8)
for t in [
    f"• 合计 {total_anoms}/{total_expected:,} = {anom_rate_all*100:.3f}%；异常率最高的 GLM-5.3-Flash 也只有 0.35%，4 个模型异常为 0。",
    "• 原因：思考超长截断 34（GLM 为主）、非 JSON 文本 11、格式不合规 9、内容审核拦截 10（历史/政治类题目与英语阅读材料被安全审核拒绝）。",
    "• 同一题号被两个模型异常的有 5 题（如中美关系题被 Qwen3.8-Flash/Qwen4-Max 拦截，双曲线/电解题被两个 GLM 截断），属个别题目稳定触发模型/平台边界。",
    "• 所有异常均按规则如实记录为 null 与 loss_reason，不是数据集缺陷，也不影响完整评测认定。",
]:
    add_para(doc, t, size=10)

add_heading(doc, "9. 结论与建议", 1)
for t in [
    f"1）能力格局：Kimi K3.1-Pro 领先（宏平均 {f2(best_macro)}、总体 {f2(docs['kimi-k31-pro']['summary']['accuracy'])}）；GLM-5.4 是最具性价比旗舰；GLM-5.3-Flash 是轻量档黑马、综合性价比最高。",
    "2）题型策略：单选接近饱和；提升空间主要在多选题选全/避免多选，以及填空题规范化表达。",
    "3）学科短板：数学最难且差距最大（73.0%～94.5%），英语次之；文科类已 97%～100%。",
    "4）成本建议：预算有限优先 GLM-5.3-Flash 或 DeepSeek V4.1-Flash；旗舰可选 GLM-5.4/Qwen4-Max；Kimi 仅在追求最高分且预算充足时使用。",
    "5）评分口径：课程组公布统一填空规则后，用原始输出重新评分（无需重调 API），尤其是数学和 GLM/Qwen 模型可能提升明显。",
    "6）评测规范：完整评测 = 覆盖全部 9,996 个应测 id 并提交记录；异常是正常指标。本次 9 个模型均满足，且共同有效样本 9,937 题的可比排名与全量一致。",
]:
    add_para(doc, t, size=10)

add_heading(doc, "10. 后续如何接入和分析其他人的评测结果", 1)
for t in [
    "1）检查其他组提交文件是否符合规范：含 model_id/model_version/run_id/split/config/summary/predictions；predictions 覆盖全部 9,996 个 test ID 且 id 唯一。",
    "2）把其他组文件放入 评测工程\\output\\ 或统一目录；4 道暂缓题不算漏答。",
    "3）取所有被比较模型的共同有效题目交集，在交集上重算准确率和宏平均，注明共同样本量及各模型缺失题数。",
    "4）分学段、分学科、分题型拆解；关注其他模型异常率（parse_error/invalid_format 过高会影响可信度）。",
    "5）使用 scripts/compare_submissions.py 合并任意数量的提交文件，输出对比表与可比得分。",
]:
    add_para(doc, t, size=10)

add_heading(doc, "附录 A. 分学科准确率（%）", 1)
rows = []
for s in order:
    rows.append([name_of[s]] + [f"{subj_matrix[sub][s]*100:.1f}" for sub in subject_order])
add_table(doc, ["模型"] + subject_order, rows, font_size=7.2)
add_heading(doc, "附录 B. 分学段准确率（%）", 1)
rows = []
for s in order:
    rows.append([name_of[s], f"{stage_matrix['初中'][s]*100:.2f}", f"{stage_matrix['高中'][s]*100:.2f}", f"{stage_gap[s]*100:+.2f}"])
add_table(doc, ["模型", "初中", "高中", "差值(初中-高中)"], rows, font_size=8)
add_para(doc, "交付文件：output/Predictions_<slug>_run-01.json（9 个模型）；output/summary_all_test_run-01.md/.csv；runs/<slug>/test.jsonl 原始响应；分析汇报/figures/ 全部图表；analysis_tables.csv 全量指标。", size=8.5, color=(0x66, 0x66, 0x66))

docx_path = os.path.join(OUTDIR, "评测结果分析报告.docx")
doc.save(docx_path)
print("docx saved:", docx_path)

# ---------- PPT ----------
prs = Presentation()
prs.slide_width = PInches(13.333)
prs.slide_height = PInches(7.5)
blank = prs.slide_layouts[6]
NAVY = PRGB(0x1F, 0x4E, 0x79)
DARK = PRGB(0x19, 0x19, 0x19)
GRAY = PRGB(0x66, 0x66, 0x66)
WHITE = PRGB(0xFF, 0xFF, 0xFF)


def add_slide(title, subtitle=""):
    slide = prs.slides.add_slide(blank)
    bar = slide.shapes.add_shape(1, PInches(0), PInches(0), PInches(13.333), PInches(0.12))
    bar.fill.solid(); bar.fill.fore_color.rgb = NAVY; bar.line.fill.background()
    tb = slide.shapes.add_textbox(PInches(0.55), PInches(0.28), PInches(12.2), PInches(0.7))
    tf = tb.text_frame; tf.word_wrap = True
    p = tf.paragraphs[0]; r = p.add_run(); r.text = title
    r.font.size = PPt(26); r.font.bold = True; r.font.color.rgb = NAVY; r.font.name = "Microsoft YaHei"
    if subtitle:
        tb2 = slide.shapes.add_textbox(PInches(0.57), PInches(0.9), PInches(12.2), PInches(0.4))
        p2 = tb2.text_frame.paragraphs[0]; r2 = p2.add_run(); r2.text = subtitle
        r2.font.size = PPt(12.5); r2.font.color.rgb = GRAY; r2.font.name = "Microsoft YaHei"
    return slide


def add_bullets(slide, items, left, top, width, height, font_size=14):
    tb = slide.shapes.add_textbox(PInches(left), PInches(top), PInches(width), PInches(height))
    tf = tb.text_frame; tf.word_wrap = True
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = PPt(6)
        r = p.add_run(); r.text = "• " + item
        r.font.size = PPt(font_size); r.font.color.rgb = DARK; r.font.name = "Microsoft YaHei"


def add_img(slide, name, left, top, max_w, max_h):
    from PIL import Image
    path = os.path.join(FIGDIR, name)
    with Image.open(path) as im:
        w, h = im.size
    ratio = w / h
    width = max_w
    height = width / ratio
    if height > max_h:
        height = max_h; width = height * ratio
    slide.shapes.add_picture(path, PInches(left + (max_w - width) / 2), PInches(top + (max_h - height) / 2),
                             width=PInches(width), height=PInches(height))


def add_footer(slide, idx):
    tb = slide.shapes.add_textbox(PInches(0.55), PInches(7.05), PInches(12.2), PInches(0.3))
    p = tb.text_frame.paragraphs[0]
    r = p.add_run(); r.text = f"期末大作业 · 商用模型评测与数据分析    |    {idx}"
    r.font.size = PPt(9); r.font.color.rgb = GRAY; r.font.name = "Microsoft YaHei"


# Slide 1 封面
s = prs.slides.add_slide(blank)
bg = s.shapes.add_shape(1, PInches(0), PInches(0), PInches(13.333), PInches(7.5))
bg.fill.solid(); bg.fill.fore_color.rgb = NAVY; bg.line.fill.background()
tb = s.shapes.add_textbox(PInches(0.9), PInches(1.8), PInches(11.5), PInches(1.4))
p = tb.text_frame.paragraphs[0]; r = p.add_run(); r.text = "商用大模型学科题库评测结果分析"
r.font.size = PPt(40); r.font.bold = True; r.font.color.rgb = WHITE; r.font.name = "Microsoft YaHei"
tb = s.shapes.add_textbox(PInches(0.95), PInches(3.3), PInches(11.5), PInches(1.2))
tf = tb.text_frame
p = tf.paragraphs[0]; r = p.add_run(); r.text = "9 个商用模型 × 9,996 道测试题（2026-12-15）"
r.font.size = PPt(22); r.font.color.rgb = PRGB(0xD9, 0xE2, 0xEA); r.font.name = "Microsoft YaHei"
p = tf.add_paragraph(); r = p.add_run(); r.text = "期末大作业 · 商用模型评测与数据分析  |  农晓红"
r.font.size = PPt(15); r.font.color.rgb = PRGB(0xBF, 0xD0, 0xE0); r.font.name = "Microsoft YaHei"

# Slide 2 设计
s = add_slide("评测设计：统一数据、提示词与评分口径", "9 个商用模型 · 4 家厂商 · 3 个档位")
add_bullets(s, [
    "数据：dev 1,000 题用于调试；test 9,996 题（9,587 单选 / 147 多选 / 262 填空）；4 道复核暂缓题剔除，不计漏答",
    "模型：阿里云百炼 Qwen×4、DeepSeek×2、智谱×2、Kimi×1；覆盖轻量/中档/旗舰三个档位",
    "统一提示词 mt5-prompt-v1，要求只输出 {\"prediction\":[...]}；配置冻结后跑全量 test",
    "流程：5 题冒烟 → dev 1,000 题 → 覆盖率≥95% 门槛 → 冻结配置 → test 9,996 题 → 解析评分 → 校验汇总",
    "评分：单选键匹配；多选集合完全匹配（漏选/多选细分）；填空规范化逐空匹配；异常如实记为 null 并统计覆盖率/异常率",
], 0.7, 1.45, 6.6, 5.2, font_size=13)
add_img(s, "fig05_cost_vs_macro.png", 7.2, 1.55, 5.7, 4.6)
add_bullets(s, ["主成绩 = 三种题型得分率的宏平均（各占 1/3），避免单选占比 95.9% 掩盖多选/填空表现"], 7.2, 6.2, 5.6, 0.7, font_size=11)
add_footer(s, 2)

# Slide 3 总体
s = add_slide("总体结果：Kimi 与 GLM 系列领先", "按主成绩题型宏平均排序（test · 9,996 题）")
add_img(s, "fig01_macro_ranking.png", 0.5, 1.4, 8.3, 5.4)
add_bullets(s, [
    f"Kimi K3.1-Pro {f2(best_macro)} 第一，GLM-5.4 {f2(docs['glm-54']['summary']['macro_by_type'])} 第二，GLM-5.3-Flash {f2(docs['glm-53-flash']['summary']['macro_by_type'])} 第三",
    f"Qwen4-Max {f2(docs['qwen4-max']['summary']['macro_by_type'])} 是 Qwen 家族最好；Qwen3.8-Flash {f2(worst_macro)} 最低，极差 {(best_macro-worst_macro)*100:.1f}pp",
    f"总体准确率：Kimi {f2(docs['kimi-k31-pro']['summary']['accuracy'])}、Qwen4-Max {f2(docs['qwen4-max']['summary']['accuracy'])}、GLM-5.4 {f2(docs['glm-54']['summary']['accuracy'])}",
    "旗舰档平均宏平均 72.6%，轻量 65.8%；GLM-5.3-Flash 轻量超过多个旗舰",
], 8.95, 1.6, 4.0, 5.1, font_size=12)
add_footer(s, 3)

# Slide 4 题型
s = add_slide("分题型：单选强、多选/填空弱", "横轴为准确率（%），按模型题型宏平均排序")
add_img(s, "fig02_type_accuracy.png", 0.5, 1.45, 9.2, 5.3)
add_bullets(s, [
    "单选 90.1%～97.3%，接近饱和",
    "多选 46.6%～91.8%，极差 45.2pp：Kimi 91.8%、GLM-5.4 81.5% 最强；Qwen/DeepSeek 多数 48%～63%",
    "填空 42.4%～59.2%，是保守口径下的最低项；数学/LaTeX 写法差异被判错",
    "提升重点：多选选全/避免多选 + 填空规范化表达",
], 9.85, 1.6, 3.2, 5.0, font_size=11.5)
add_footer(s, 4)

# Slide 5 学科
s = add_slide("分学科：数学是所有模型的共同短板", "颜色越深准确率越高；学科按平均难度从难到易从左到右")
add_img(s, "fig03_subject_heatmap.png", 0.45, 1.35, 9.5, 5.6)
add_bullets(s, [
    f"数学均值仅 {subject_mean['数学']*100:.1f}%，范围 73.0%～94.5%",
    f"英语 {subject_mean['英语']*100:.1f}% 次难；其余学科 92%～100%",
    "GLM-5.3-Flash 数学 89.3%、GLM-5.4 89.9%，超过 Qwen4-Max 85.8%",
    "Kimi 数学 94.5% 最高，学科覆盖最均衡",
], 10.0, 1.7, 3.0, 4.5, font_size=11.5)
add_footer(s, 5)

# Slide 6 学段 + 厂商
s = add_slide("分学段与厂商/档位：初中普遍高于高中", "左：各模型初中 vs 高中准确率；右：厂商与档位平均")
add_img(s, "fig04_stage.png", 0.45, 1.45, 7.6, 5.3)
add_bullets(s, [
    f"9 个模型全部初中 > 高中，平均高 {avg_gap*100:.1f}pp",
    "高中题目占 62.6%，推理更深，是主要失分来源",
    f"厂商平均宏平均：智谱 {prov_avg['智谱 BigModel']['macro']*100:.1f}%、Kimi {prov_avg['Kimi 开放平台']['macro']*100:.1f}%、Qwen {prov_avg['阿里云百炼']['macro']*100:.1f}%、DeepSeek {prov_avg['DeepSeek 开放平台']['macro']*100:.1f}%",
    f"档位：轻量 {tier_avg['轻量']['macro']*100:.1f}%、中档(1个) {tier_avg['中档']['macro']*100:.1f}%、旗舰 {tier_avg['旗舰']['macro']*100:.1f}%",
], 8.25, 1.6, 4.65, 4.8, font_size=11.5)
add_footer(s, 6)

# Slide 7 费用
s = add_slide("性价比：GLM-5.3-Flash 是明显甜点", "横轴为 test 估算费用（对数轴），纵轴题型宏平均")
add_img(s, "fig05_cost_vs_macro.png", 0.5, 1.4, 8.2, 5.4)
add_bullets(s, [
    f"9 模型 test 估算合计约 ¥{total_cost:.1f}（不含 dev）",
    f"GLM-5.3-Flash ¥{metrics['glm-53-flash']['cost']:.2f} → {f2(docs['glm-53-flash']['summary']['macro_by_type'])}，性价比最高",
    f"GLM-5.4 ¥{metrics['glm-54']['cost']:.2f} → {f2(docs['glm-54']['summary']['macro_by_type'])}，最强性价比旗舰",
    f"Kimi ¥{metrics['kimi-k31-pro']['cost']:.2f} → {f2(best_macro)}，能力最强但约为 GLM-5.4 的 {metrics['kimi-k31-pro']['cost']/metrics['glm-54']['cost']:.1f} 倍费用",
    "低预算可选：Qwen3.8-Flash ¥1.86 / DeepSeek Flash ¥2.22",
], 8.9, 1.6, 4.0, 5.0, font_size=11.5)
add_footer(s, 7)

# Slide 8 多选 + 难度
s = add_slide("多选题错误模式与题目难度分布", "左：多选错误类型；右：一道题被多少个模型答对")
add_img(s, "fig08_multichoice_errors.png", 0.4, 1.45, 6.4, 4.6)
add_img(s, "fig07_difficulty.png", 6.9, 1.45, 6.0, 4.6)
add_bullets(s, [
    "多选：DeepSeek Flash 74 错中 35 为多选；Qwen 系漏选/混合为主；GLM/Kimi 明显更稳",
    f"难度：{all_correct:,} 题（{all_correct/len(ids)*100:.1f}%）9 个模型全对；{len(zero_ids)} 题（{len(zero_ids)/len(ids)*100:.1f}%）全错（数学 {hard_math}、英语 {hard_eng}、填空 {hard_fill}）",
], 0.6, 6.2, 12.3, 0.9, font_size=11.5)
add_footer(s, 8)

# Slide 9 异常
s = add_slide("异常分析：0.071%，不是数据集问题", f"9 模型合计异常 {total_anoms} / {total_expected:,} 条；所有应测 id 均已提交记录")
add_img(s, "fig06_anomalies.png", 0.45, 1.4, 8.2, 5.2)
add_bullets(s, [
    "思考超长截断 34（GLM 为主，max_tokens 用完）",
    "非 JSON 文本 11（Qwen4-Max 为主）",
    "格式不合规 9；内容审核拦截 10（历史/政治题与英语阅读被安全审核拒绝）",
    "5 个题号被 2 个模型同时异常：个别题目稳定触发模型/平台边界",
    "按规则如实记录 null + loss_reason，计入覆盖率/异常率，不构成“未完整评测”",
], 8.85, 1.6, 4.1, 5.0, font_size=11.3)
add_footer(s, 9)

# Slide 10 共同样本
s = add_slide("共同有效样本可比性：结论稳健", f"9 个模型共同有效样本 {common_n:,} 题（剔除异常题号并集 59 题）")
rows = []
for sslug in order[:5]:
    a = docs[sslug]["summary"]["accuracy"]; c = metrics[sslug]["common_acc"]
    rows.append([name_of[sslug], f2(a), f2(c), f"{(c-a)*100:+.2f}pp"])
tbl_shape = s.shapes.add_table(len(rows) + 1, 4, PInches(0.7), PInches(1.6), PInches(6.6), PInches(3.0))
tbl = tbl_shape.table
for j, h in enumerate(["模型", "全量准确率", "共同样本准确率", "差异"]):
    cell = tbl.cell(0, j); cell.text = h
    for p in cell.text_frame.paragraphs:
        for r in p.runs:
            r.font.size = PPt(12); r.font.bold = True; r.font.color.rgb = WHITE; r.font.name = "Microsoft YaHei"
    cell.fill.solid(); cell.fill.fore_color.rgb = NAVY
for i, row in enumerate(rows, 1):
    for j, v in enumerate(row):
        cell = tbl.cell(i, j); cell.text = v
        for p in cell.text_frame.paragraphs:
            for r in p.runs:
                r.font.size = PPt(11); r.font.color.rgb = DARK; r.font.name = "Microsoft YaHei"
add_bullets(s, [
    "按评测要求，比较不同模型时用共同有效题目重算可比得分",
    "各模型差异均 < 0.2pp，排名顺序完全不变",
    "后续汇总其他组模型时也必须用共同有效样本，并注明共同样本量和缺失数",
], 7.7, 1.8, 5.0, 4.0, font_size=13)
add_footer(s, 10)

# Slide 11 结论
s = add_slide("结论与建议", "能力、题型、学科、成本、评分口径")
add_bullets(s, [
    f"能力格局：Kimi K3.1-Pro 主成绩 {f2(best_macro)} 最高；GLM-5.4（{f2(docs['glm-54']['summary']['macro_by_type'])}）是最强性价比旗舰；GLM-5.3-Flash（{f2(docs['glm-53-flash']['summary']['macro_by_type'])}，¥{metrics['glm-53-flash']['cost']:.2f}）是轻量黑马",
    "题型：单选接近饱和；提升关键是多选题选全/避免多选和填空题规范化表达",
    "学科：数学最难且差异最大（73.0%～94.5%），英语次之；文科类已接近满分",
    "成本：预算敏感优先 GLM-5.3-Flash / DeepSeek Flash；旗舰选 GLM-5.4 或 Qwen4-Max；Kimi 仅在追求最高分且预算充足时用",
    "评分口径：等课程组公布统一填空规则后，用原始输出重新判分，无需重新调用 API",
    "评测规范：完整评测 = 全部 9,996 id 有记录；异常已如实纳入指标，不影响合规性",
], 0.8, 1.5, 11.8, 5.2, font_size=14)
add_footer(s, 11)

# Slide 12 后续
s = add_slide("后续：接入并分析其他组的评测结果", "用统一口径做班级级整体分析")
add_bullets(s, [
    "1. 收集其他组的 Predictions_<模型>_<轮次>.json，检查字段完整、覆盖 9,996 个 test ID 且 id 唯一",
    "2. 放入统一目录，用 scripts/compare_submissions.py 自动校验并合并",
    "3. 在所有被比较模型的共同有效题目交集上重算准确率与宏平均，注明共同样本量、缺失数",
    "4. 输出班级级对比：模型 × 题型 / 学段 / 学科、性价比、异常率、硬题清单",
    "5. 结合本组的 9 个模型结果形成最终整体数据分析汇报",
], 0.8, 1.6, 11.8, 4.8, font_size=15)
add_footer(s, 12)

pptx_path = os.path.join(OUTDIR, "评测结果汇报.pptx")
prs.save(pptx_path)
print("pptx saved:", pptx_path)
