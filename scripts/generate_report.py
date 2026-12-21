# -*- coding: utf-8 -*-
"""基于 output/Predictions_*_run-01.json 生成分析报告（Markdown / Word / PPT）和图表。"""
import json
import os
from collections import Counter, defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from pptx import Presentation
from pptx.util import Inches as PInches, Pt as PPt
from pptx.dml.color import RGBColor as PRGB

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(ROOT, "分析汇报")
FIGDIR = os.path.join(OUTDIR, "figures")
os.makedirs(FIGDIR, exist_ok=True)

# ---------- 绘图样式 ----------
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Arial Unicode MS"]
plt.rcParams["axes.unicode_minus"] = False
TEXT = "#191919"
SECONDARY = "#666666"
GRID = "#e6e6e6"
SURFACE = "#ffffff"
CAT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
PROVIDER_COLOR = {
    "阿里云百炼": CAT[0],
    "DeepSeek 开放平台": CAT[1],
    "智谱 BigModel": CAT[2],
    "Kimi 开放平台": CAT[3],
}
SEQ_CMAP = LinearSegmentedColormap.from_list(
    "seq_blue", ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#257de0", "#1757ac", "#0e3d7e"]
)

# ---------- 加载数据 ----------
cfg = json.load(open(os.path.join(ROOT, "configs", "models.json"), encoding="utf-8"))
mt5 = json.load(open(os.path.join(ROOT, "data", "mt5", "test.json"), encoding="utf-8"))
mt5_dev = json.load(open(os.path.join(ROOT, "data", "mt5", "dev.json"), encoding="utf-8"))
meta = {x["id"]: x for x in json.load(open(os.path.join(ROOT, "data", "meta", "test.json"), encoding="utf-8"))}
keys = {x["id"]: x for x in json.load(open(os.path.join(ROOT, "data", "keys", "test.json"), encoding="utf-8"))}
ids = [x["id"] for x in mt5]
qtype_by_id = {x["id"]: x["question_type"] for x in mt5}
blank_by_id = {x["id"]: x.get("blank_count") for x in mt5}

models = []
docs = {}
for m in cfg["models"]:
    p = os.path.join(ROOT, "output", f"Predictions_{m['slug']}_run-01.json")
    if os.path.exists(p):
        models.append(m)
        docs[m["slug"]] = json.load(open(p, encoding="utf-8"))

order = sorted(docs.keys(), key=lambda s: docs[s]["summary"]["macro_by_type"], reverse=True)
name_of = {m["slug"]: m.get("display_name", m["slug"]) for m in models}
provider_of = {m["slug"]: m.get("provider", "") for m in models}
tier_of = {m["slug"]: m.get("tier", "") for m in models}
modelid_of = {m["slug"]: m.get("model_id", "") for m in models}

# dev 结果（如有）
dev_docs = {}
for m in models:
    p = os.path.join(ROOT, "output", f"DevSummary_{m['slug']}_dev-v1.json")
    if os.path.exists(p):
        dev_docs[m["slug"]] = json.load(open(p, encoding="utf-8"))

score_map = {s: {p["id"]: p["score"] for p in docs[s]["predictions"]} for s in docs}
common_ids = [i for i in ids if all(score_map[s].get(i) in (0, 1) for s in docs)]
common_n = len(common_ids)

# 异常细分（从原始响应判断原因）
raw_by_slug = {}
for m in models:
    slug = m["slug"]
    p = os.path.join(ROOT, "runs", slug, "test.jsonl")
    last = {}
    if os.path.exists(p):
        for line in open(p, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                last[r["id"]] = r
    raw_by_slug[slug] = last

def classify_anomalies(slug):
    doc = docs[slug]
    bad = [p for p in doc["predictions"] if p["score"] is None]
    c = Counter()
    for p in bad:
        r = raw_by_slug[slug].get(p["id"], {})
        if r.get("ok") is False:
            e = r.get("error") or ""
            if "inappropriate" in e or "high risk" in e or "敏感" in e or "不安全" in e:
                c["content_filter"] += 1
            elif "insufficient balance" in e:
                c["balance"] += 1
            else:
                c["other_request_failed"] += 1
        else:
            fr = r.get("finish_reason")
            content = r.get("content") or ""
            if fr == "length":
                c["truncated"] += 1
            elif p["loss_reason"] == "invalid_format":
                c["invalid_format"] += 1
            elif p["loss_reason"] == "parse_error":
                c["non_json_text"] += 1
            else:
                c[p["loss_reason"]] += 1
    return c

anom_detail = {s: classify_anomalies(s) for s in order}

# 多选题错误类型
multi_ids = [x["id"] for x in mt5 if x["question_type"] == "multiple_choice"]
multi_loss = {}
for s in order:
    c = Counter()
    for p in docs[s]["predictions"]:
        if p["id"] in multi_ids:
            lr = p["loss_reason"]
            if p["score"] == 0:
                if lr == "missing_options":
                    c["missing_options"] += 1
                elif lr == "extra_options":
                    c["extra_options"] += 1
                elif lr == "missing_and_extra_options":
                    c["missing_and_extra"] += 1
                else:
                    c["other_wrong"] += 1
            elif p["score"] is None:
                c["anomaly"] += 1
    multi_loss[s] = c

# 题目难度分布
correct_count_by_q = Counter()
for i in ids:
    c = sum(1 for s in docs if score_map[s].get(i) == 1)
    correct_count_by_q[c] += 1
zero_ids = [i for i in ids if all(score_map[s].get(i) != 1 for s in docs)]
sole_correct_by_model = Counter()
for i in ids:
    winners = [s for s in docs if score_map[s].get(i) == 1]
    if len(winners) == 1:
        sole_correct_by_model[winners[0]] += 1

# 分学科 & 学段
subjects = sorted(set(x["subject"] for x in meta.values()))
stages = sorted(set(x["school_stage"] for x in meta.values()))
subject_ids = {sub: [i for i in ids if meta[i]["subject"] == sub] for sub in subjects}
stage_ids = {st: [i for i in ids if meta[i]["school_stage"] == st] for st in stages}

def acc_on(slug, subset):
    vals = [score_map[slug].get(i) for i in subset]
    valid = [v for v in vals if v in (0, 1)]
    return (sum(1 for v in valid if v == 1) / len(valid)) if valid else None

subj_matrix = {sub: {s: acc_on(s, subject_ids[sub]) for s in order} for sub in subjects}
stage_matrix = {st: {s: acc_on(s, stage_ids[st]) for s in order} for st in stages}
# 学科按平均准确率升序（越难越靠左）
subject_order = sorted(subjects, key=lambda sub: np.mean([subj_matrix[sub][s] for s in order if subj_matrix[sub][s] is not None]))

# 费用 / token
def model_cost_usage(slug):
    # 从 runs jsonl 统计，每题取最后一次成功
    p = os.path.join(ROOT, "runs", slug, "test.jsonl")
    last = {}
    if os.path.exists(p):
        for line in open(p, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                if r.get("ok"):
                    last[r["id"]] = r
    pt = sum(((r.get("usage") or {}).get("prompt_tokens") or 0) for r in last.values())
    ct = sum(((r.get("usage") or {}).get("completion_tokens") or 0) for r in last.values())
    mc = next(m for m in models if m["slug"] == slug)
    pr = mc.get("prices_cny_per_m") or {}
    cost = pt / 1e6 * pr.get("input", 0) + ct / 1e6 * pr.get("output", 0)
    return pt, ct, cost

metrics = {}
for s in order:
    summ = docs[s]["summary"]
    pt, ct, cost = model_cost_usage(s)
    corr_common = sum(1 for i in common_ids if score_map[s].get(i) == 1)
    metrics[s] = {
        "name": name_of[s],
        "slug": s,
        "model_id": modelid_of[s],
        "provider": provider_of[s],
        "tier": tier_of[s],
        "summary": summ,
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "cost": cost,
        "common_acc": corr_common / common_n if common_n else None,
        "common_missing": len(ids) - common_n,
        "anom_detail": dict(anom_detail[s]),
        "multi_loss": dict(multi_loss[s]),
        "dev": dev_docs.get(s, {}).get("summary"),
    }
total_cost = sum(metrics[s]["cost"] for s in order)

# ---------- 图表 ----------
def pct(x, nd=1):
    return "-" if x is None else f"{x*100:.{nd}f}%"

def style_ax(ax):
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#bfbfbf")
    ax.spines["bottom"].set_color("#bfbfbf")
    ax.tick_params(colors=SECONDARY, labelsize=9)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)

# fig1 macro ranking
fig, ax = plt.subplots(figsize=(10, 5.6), dpi=200)
rev = list(reversed(order))
vals = [docs[s]["summary"]["macro_by_type"] for s in rev]
colors = [PROVIDER_COLOR.get(provider_of[s], CAT[0]) for s in rev]
bars = ax.barh([name_of[s] for s in rev], vals, color=colors, height=0.62)
for b, v in zip(bars, vals):
    ax.text(v + 0.008, b.get_y() + b.get_height()/2, pct(v), va="center", fontsize=9, color=TEXT)
ax.set_xlim(0, 0.93)
ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
ax.set_title("9 个模型题型宏平均（test · 9,996 题）", fontsize=13, color=TEXT, pad=12)
style_ax(ax)
from matplotlib.patches import Patch
provs = list(PROVIDER_COLOR.keys())
handles = [Patch(color=PROVIDER_COLOR[p], label=p) for p in provs if any(provider_of[s] == p for s in order)]
ax.legend(handles=handles, loc="lower right", frameon=False, fontsize=8.5, ncol=1)
fig.tight_layout()
fig.savefig(os.path.join(FIGDIR, "fig01_macro_ranking.png"), facecolor=SURFACE)
plt.close(fig)

# fig2 type small multiples
fig, axes = plt.subplots(1, 3, figsize=(12.5, 5.8), dpi=200, sharey=True)
type_specs = [("single_choice", "单项选择题", CAT[0]), ("multiple_choice", "多项选择题", CAT[1]), ("fill_blank", "填空题", CAT[2])]
for ax, (t, title, color) in zip(axes, type_specs):
    vals = [docs[s]["summary"]["by_type"][t]["accuracy"] for s in rev]
    bars = ax.barh([name_of[s] for s in rev], vals, color=color, height=0.58)
    for b, v in zip(bars, vals):
        if v is not None:
            ax.text(v + 0.012, b.get_y() + b.get_height()/2, f"{v*100:.1f}", va="center", fontsize=7.5, color=TEXT)
    ax.set_title(f"{title}准确率（%）", fontsize=11.5, color=TEXT, pad=8)
    ax.set_xlim(0, 1.08)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0])
    ax.set_xticklabels(["0", "25", "50", "75", "100"])
    style_ax(ax)
axes[0].tick_params(axis="y", labelsize=9)
fig.suptitle("分题型表现：单选最高，多选和填空是主要失分点", fontsize=13, color=TEXT, y=0.99)
fig.tight_layout(rect=[0, 0, 1, 0.95])
fig.savefig(os.path.join(FIGDIR, "fig02_type_accuracy.png"), facecolor=SURFACE)
plt.close(fig)

# fig3 subject heatmap
mat = np.array([[subj_matrix[sub][s] for sub in subject_order] for s in order], dtype=float)
fig, ax = plt.subplots(figsize=(11.5, 5.8), dpi=200)
im = ax.imshow(mat, aspect="auto", cmap=SEQ_CMAP, vmin=0.40, vmax=1.0)
ax.set_xticks(range(len(subject_order)))
ax.set_xticklabels(subject_order, fontsize=10, color=TEXT)
ax.set_yticks(range(len(order)))
ax.set_yticklabels([name_of[s] for s in order], fontsize=9.5, color=TEXT)
for i in range(mat.shape[0]):
    for j in range(mat.shape[1]):
        v = mat[i, j]
        color = "white" if v > 0.86 else TEXT
        ax.text(j, i, f"{v*100:.1f}", ha="center", va="center", fontsize=8.3, color=color)
ax.set_title("分学科准确率热力图（%，学科按平均难度从难到易从左到右）", fontsize=12.5, color=TEXT, pad=10)
ax.set_xticks(np.arange(-0.5, len(subject_order), 1), minor=True)
ax.set_yticks(np.arange(-0.5, len(order), 1), minor=True)
ax.grid(which="minor", color="white", linewidth=1.5)
ax.tick_params(which="both", length=0)
cbar = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.02)
cbar.ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
cbar.ax.tick_params(labelsize=8, colors=SECONDARY)
fig.tight_layout()
fig.savefig(os.path.join(FIGDIR, "fig03_subject_heatmap.png"), facecolor=SURFACE)
plt.close(fig)

# fig4 stage dot plot
fig, ax = plt.subplots(figsize=(9.5, 5.4), dpi=200)
ys = np.arange(len(order))
st_colors = {"初中": CAT[0], "高中": CAT[1]}
for k, st in enumerate(stages):
    vals = [stage_matrix[st][s] for s in order]
    ax.scatter(vals, ys, s=46, color=st_colors.get(st, CAT[k]), label=st, zorder=3, edgecolor="white", linewidth=1.2)
for y, s in zip(ys, order):
    a, b = stage_matrix[stages[0]][s], stage_matrix[stages[1]][s]
    ax.plot([a, b], [y, y], color="#bfbfbf", linewidth=1.2, zorder=1)
    ax.text(a - 0.004, y + 0.20, f"{a*100:.1f}", fontsize=7.3, color=TEXT, ha="right")
    ax.text(b + 0.004, y + 0.20, f"{b*100:.1f}", fontsize=7.3, color=TEXT, ha="left")
ax.set_yticks(ys)
ax.set_yticklabels([name_of[s] for s in order], fontsize=9)
ax.set_xlim(0.84, 0.99)
ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
ax.set_title("分学段准确率：初中 vs 高中（横轴 84%–99%）", fontsize=12.5, color=TEXT, pad=10)
ax.grid(axis="x", color=GRID, linewidth=0.8)
ax.set_axisbelow(True)
ax.spines["top"].set_visible(False); ax.spines["right"].set_visible(False)
ax.spines["left"].set_color("#bfbfbf"); ax.spines["bottom"].set_color("#bfbfbf")
ax.tick_params(colors=SECONDARY, labelsize=9)
ax.legend(loc="lower right", frameon=False, fontsize=9)
fig.tight_layout()
fig.savefig(os.path.join(FIGDIR, "fig04_stage.png"), facecolor=SURFACE)
plt.close(fig)

# fig5 cost vs macro scatter
fig, ax = plt.subplots(figsize=(9.5, 5.4), dpi=200)
xs = [metrics[s]["cost"] for s in order]
ysv = [docs[s]["summary"]["macro_by_type"] for s in order]
ax.scatter(xs, ysv, s=70, color=CAT[0], edgecolor="white", linewidth=1.5, zorder=3)
offsets = {
    "kimi-k31-pro": (-10, -14), "glm-54": (8, -12), "glm-53-flash": (8, -3),
    "qwen4-max": (-8, 10), "qwen38-max": (8, -12), "qwen37-plus": (8, -3),
    "deepseek-v4-pro": (-10, 8), "deepseek-v41-flash": (8, -3), "qwen38-flash": (8, -3),
}
for s, x, y in zip(order, xs, ysv):
    dx, dy = offsets.get(s, (8, 4))
    ax.annotate(name_of[s], (x, y), xytext=(dx, dy), textcoords="offset points", fontsize=8.5, color=TEXT)
ax.set_xscale("log")
ax.set_xticks([1, 2, 5, 10, 20, 50, 100, 200])
ax.set_xticklabels(["¥1", "¥2", "¥5", "¥10", "¥20", "¥50", "¥100", "¥200"])
ax.set_xlabel("test 估算费用（元，对数轴）", fontsize=9.5, color=SECONDARY)
ax.set_ylabel("题型宏平均（%）", fontsize=9.5, color=SECONDARY)
ax.set_ylim(0.56, 0.88)
ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
ax.set_title("题型宏平均与 test 估算费用", fontsize=12.5, color=TEXT, pad=10)
ax.grid(axis="both", color=GRID, linewidth=0.8)
ax.set_axisbelow(True)
ax.spines["top"].set_visible(False); ax.spines["right"].set_visible(False)
ax.spines["left"].set_color("#bfbfbf"); ax.spines["bottom"].set_color("#bfbfbf")
ax.tick_params(colors=SECONDARY, labelsize=9)
fig.tight_layout()
fig.savefig(os.path.join(FIGDIR, "fig05_cost_vs_macro.png"), facecolor=SURFACE)
plt.close(fig)

# fig6 anomaly composition
anom_models = [s for s in order if docs[s]["summary"]["anomalies"] > 0]
fig, ax = plt.subplots(figsize=(9.5, 4.4), dpi=200)
cat_map = [("truncated", "思考超长截断", CAT[0]), ("non_json_text", "非 JSON 文本", CAT[1]),
           ("invalid_format", "格式不合规", CAT[2]), ("content_filter", "内容审核拦截", CAT[3]),
           ("other_request_failed", "其他请求失败", CAT[4])]
left = np.zeros(len(anom_models))
for key, label, color in cat_map:
    vals = np.array([metrics[s]["anom_detail"].get(key, 0) for s in anom_models], dtype=float)
    if vals.sum() == 0:
        continue
    ax.barh([name_of[s] for s in anom_models], vals, left=left, color=color, height=0.55, label=label)
    left += vals
for i, s in enumerate(anom_models):
    total = int(left[i])
    ax.text(total + 0.5, i, str(total), va="center", fontsize=8.5, color=TEXT)
ax.set_xlabel("异常题数", fontsize=9.5, color=SECONDARY)
ax.set_title("各模型异常题构成（共 64 条 / 89,964 条，异常率 0.071%）", fontsize=12, color=TEXT, pad=10)
ax.grid(axis="x", color=GRID, linewidth=0.8); ax.set_axisbelow(True)
ax.spines["top"].set_visible(False); ax.spines["right"].set_visible(False)
ax.spines["left"].set_color("#bfbfbf"); ax.spines["bottom"].set_color("#bfbfbf")
ax.tick_params(colors=SECONDARY, labelsize=9)
ax.set_xlim(0, max(left) + 8)
ax.legend(loc="lower right", frameon=False, fontsize=8, ncol=2)
fig.tight_layout()
fig.savefig(os.path.join(FIGDIR, "fig06_anomalies.png"), facecolor=SURFACE)
plt.close(fig)

# fig7 difficulty distribution
fig, ax = plt.subplots(figsize=(9.0, 4.4), dpi=200)
ks = list(range(0, len(docs) + 1))
counts = [correct_count_by_q.get(k, 0) for k in ks]
bars = ax.bar([str(k) for k in ks], counts, color=CAT[0], width=0.62)
for b, v in zip(bars, counts):
    ax.text(b.get_x() + b.get_width()/2, v + 80, f"{v}\n({v/len(ids)*100:.1f}%)", ha="center", va="bottom", fontsize=7.6, color=TEXT)
ax.set_xlabel("答对该题的模型数", fontsize=9.5, color=SECONDARY)
ax.set_ylabel("题目数", fontsize=9.5, color=SECONDARY)
ax.set_title("题目难度分布：一道题被多少个模型答对", fontsize=12.5, color=TEXT, pad=10)
ax.set_ylim(0, max(counts) * 1.18)
ax.grid(axis="y", color=GRID, linewidth=0.8); ax.set_axisbelow(True)
ax.spines["top"].set_visible(False); ax.spines["right"].set_visible(False)
ax.spines["left"].set_color("#bfbfbf"); ax.spines["bottom"].set_color("#bfbfbf")
ax.tick_params(colors=SECONDARY, labelsize=9)
fig.tight_layout()
fig.savefig(os.path.join(FIGDIR, "fig07_difficulty.png"), facecolor=SURFACE)
plt.close(fig)

# fig8 multiple choice loss breakdown
fig, ax = plt.subplots(figsize=(9.5, 4.8), dpi=200)
ml_cats = [("missing_options", "漏选", CAT[0]), ("extra_options", "多选", CAT[1]),
           ("missing_and_extra", "漏选且多选", CAT[2]), ("anomaly", "异常", "#999999")]
left = np.zeros(len(order))
for key, label, color in ml_cats:
    vals = np.array([multi_loss[s].get(key, 0) for s in order], dtype=float)
    if vals.sum() == 0:
        continue
    ax.barh([name_of[s] for s in order], vals, left=left, color=color, height=0.55, label=label)
    left += vals
for i, s in enumerate(order):
    if left[i] > 0:
        ax.text(left[i] + 0.6, i, str(int(left[i])), va="center", fontsize=8.5, color=TEXT)
ax.set_xlabel("多选题答错/异常题数（共 147 题）", fontsize=9.5, color=SECONDARY)
ax.set_title("多选题错误类型：不同模型偏漏选或多选", fontsize=12, color=TEXT, pad=10)
ax.grid(axis="x", color=GRID, linewidth=0.8); ax.set_axisbelow(True)
ax.spines["top"].set_visible(False); ax.spines["right"].set_visible(False)
ax.spines["left"].set_color("#bfbfbf"); ax.spines["bottom"].set_color("#bfbfbf")
ax.tick_params(colors=SECONDARY, labelsize=9)
ax.legend(loc="lower right", frameon=False, fontsize=8)
fig.tight_layout()
fig.savefig(os.path.join(FIGDIR, "fig08_multichoice_errors.png"), facecolor=SURFACE)
plt.close(fig)

print("figures saved to", FIGDIR)

# ---------- 生成分析数据 JSON ----------
out_metrics = {
    "order": order,
    "metrics": {s: {k: v for k, v in metrics[s].items()} for s in order},
    "common_n": common_n,
    "zero_ids": zero_ids,
    "subject_order": subject_order,
    "subj_matrix": {sub: {s: (round(v, 6) if v is not None else None) for s, v in subj_matrix[sub].items()} for sub in subjects},
    "stage_matrix": {st: {s: (round(v, 6) if v is not None else None) for s, v in stage_matrix[st].items()} for st in stages},
    "difficulty_hist": {str(k): correct_count_by_q.get(k, 0) for k in range(len(docs) + 1)},
    "sole_correct_by_model": {s: sole_correct_by_model[s] for s in order},
    "total_cost": total_cost,
}
json.dump(out_metrics, open(os.path.join(OUTDIR, "analysis_metrics.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("metrics saved")

# 供报告正文使用的常用量
top = order[0]
tier_avg = {}
for tier in ["轻量", "中档", "旗舰"]:
    ss = [s for s in order if tier_of[s] == tier]
    if ss:
        tier_avg[tier] = {
            "n": len(ss),
            "macro": float(np.mean([docs[s]["summary"]["macro_by_type"] for s in ss])),
            "acc": float(np.mean([docs[s]["summary"]["accuracy"] for s in ss])),
        }
prov_avg = {}
for p in sorted(set(provider_of.values())):
    ss = [s for s in order if provider_of[s] == p]
    if ss:
        prov_avg[p] = {
            "n": len(ss),
            "macro": float(np.mean([docs[s]["summary"]["macro_by_type"] for s in ss])),
            "acc": float(np.mean([docs[s]["summary"]["accuracy"] for s in ss])),
        }
print("tier_avg", tier_avg)
print("prov_avg", prov_avg)
print("sole", out_metrics["sole_correct_by_model"])
print("stages", stage_matrix)
