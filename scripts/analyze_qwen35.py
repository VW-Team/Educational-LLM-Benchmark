# -*- coding: utf-8 -*-
"""分析任务1.1（王彭锐）Qwen3.5 0.8B~27B 五模型评测结果包：核验、统计与图表。"""
import glob
import json
import os
import sys
from collections import Counter, defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.patches import Patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from common import load_split, extract_json_object, validate_and_normalize_prediction, score_prediction

SRC = os.path.abspath(os.path.join(ROOT, "..", "_other_tasks", "qwen35_wangpengrui"))
OUTDIR = os.path.join(ROOT, "分析汇报", "任务1.1_Qwen3.5五模型分析")
FIGDIR = os.path.join(OUTDIR, "figures")
os.makedirs(FIGDIR, exist_ok=True)

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Arial Unicode MS"]
plt.rcParams["axes.unicode_minus"] = False
TEXT = "#191919"; SECONDARY = "#666666"; GRID = "#e6e6e6"; SURFACE = "#ffffff"
CAT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
SEQ_CMAP = LinearSegmentedColormap.from_list(
    "seq_blue", ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#257de0", "#1757ac", "#0e3d7e"]
)

RUNS = [
    ("0.8B", "qwen35_08b_int8_test_batch16_v1"),
    ("2B", "qwen35_2b_int8_test_batch16_v1"),
    ("4B", "qwen35_4b_int8_test_batch16_v1"),
    ("9B", "qwen35_9b_int8_test_batch16_v1"),
    ("27B", "qwen35_27b_int8_test_batch16_v1"),
]
SIZES = [s for s, _ in RUNS]
SIZE_LABEL = {"0.8B": "0.8B", "2B": "2B", "4B": "4B", "9B": "9B", "27B": "27B"}

our_mt5, our_keys, meta = load_split("test")
mt5 = {x["id"]: x for x in our_mt5}
expected_ids = [x["id"] for x in our_mt5]

docs = {}
preds = {}
raw_resp = {}
for size, run in RUNS:
    p = glob.glob(os.path.join(SRC, "runs", run, "Predictions_*.json"))[0]
    d = json.load(open(p, encoding="utf-8"))
    docs[size] = d
    preds[size] = {x["id"]: x for x in d["predictions"]}
    raws = {}
    with open(os.path.join(SRC, "runs", run, "responses.jsonl"), encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            raws[r["id"]] = r
    raw_resp[size] = raws

# ---------- 1. 独立核验 ----------
verify = {}
for size, run in RUNS:
    d = docs[size]
    ps = d["predictions"]
    ids_in_file = [x["id"] for x in ps]
    missing = set(expected_ids) - set(ids_in_file)
    extra = set(ids_in_file) - set(expected_ids)
    dups = len(ids_in_file) - len(set(ids_in_file))
    mism = []
    for qid, k in our_keys.items():
        r = preds[size].get(qid)
        if r is None or r.get("score") is None:
            continue
        sc, lr = score_prediction(k["question_type"], r["prediction"], k)
        if sc != r["score"]:
            mism.append({"id": qid, "qtype": k["question_type"], "pred": r["prediction"],
                         "pkg_score": r["score"], "our_score": sc,
                         "gold": k.get("accepted_per_blank") or k.get("canonical_prediction")})
    verify[size] = {"n": len(ps), "missing": len(missing), "extra": len(extra), "dups": dups,
                    "score_mismatch": len(mism), "mismatch_examples": mism[:5]}

# ---------- 2. 基本指标 & 增量 ----------
summary = {s: docs[s]["summary"] for s in SIZES}
incremental = {}
for a, b in zip(SIZES, SIZES[1:]):
    sa, sb = summary[a], summary[b]
    incremental[f"{a}->{b}"] = {
        "acc": sb["accuracy"] - sa["accuracy"],
        "macro": sb["macro_by_type"] - sa["macro_by_type"],
        "single": sb["by_type"]["single_choice"]["accuracy"] - sa["by_type"]["single_choice"]["accuracy"],
        "multi": sb["by_type"]["multiple_choice"]["accuracy"] - sa["by_type"]["multiple_choice"]["accuracy"],
        "fill": sb["by_type"]["fill_blank"]["accuracy"] - sa["by_type"]["fill_blank"]["accuracy"],
    }

# ---------- 3. 多选题错误类型 ----------
multi_loss = {}
for s in SIZES:
    c = Counter()
    for qid, x in preds[s].items():
        if mt5[qid]["question_type"] != "multiple_choice":
            continue
        if x["score"] == 0:
            c[x["loss_reason"]] += 1
        elif x["score"] is None:
            c["anomaly"] += 1
    multi_loss[s] = dict(c)

# ---------- 4. 填空题分空数 ----------
fill_blank_groups = {}
for s in SIZES:
    d = defaultdict(lambda: [0, 0])
    for qid, x in preds[s].items():
        if mt5[qid]["question_type"] != "fill_blank":
            continue
        bc = mt5[qid].get("blank_count")
        k = "1空" if bc == 1 else ("2-5空" if bc <= 5 else "10+空")
        if x["score"] in (0, 1):
            d[k][1] += 1
            d[k][0] += x["score"]
    fill_blank_groups[s] = {k: {"correct": v[0], "valid": v[1], "accuracy": v[0] / v[1] if v[1] else None}
                            for k, v in d.items()}

# ---------- 5. 异常剖析与宽容解析可恢复性 ----------
anomaly_stats = {}
for size, run in RUNS:
    anom = [x for x in docs[size]["predictions"] if x["score"] is None]
    raw_by_id = raw_resp[size]
    pat = {"code_fence": 0, "other_text_or_malformed": 0, "empty": 0}
    rec_valid = rec_correct = 0
    remain = Counter()
    by_type = Counter()
    by_reason = Counter()
    for x in anom:
        qid = x["id"]
        by_type[x["question_type"]] += 1
        by_reason[x["loss_reason"]] += 1
        txt = (raw_by_id.get(qid, {}).get("raw_response") or "")
        t = txt.strip()
        if not t:
            pat["empty"] += 1
        elif t.startswith("```"):
            pat["code_fence"] += 1
        else:
            pat["other_text_or_malformed"] += 1
        obj, err = extract_json_object(txt)
        if obj is not None:
            pred, verr = validate_and_normalize_prediction(obj, x["question_type"], meta.get(qid, {}), mt5[qid].get("blank_count"))
        else:
            pred, verr = None, "parse_error"
        if pred is not None:
            sc, lr = score_prediction(x["question_type"], pred, our_keys[qid])
            rec_valid += 1
            if sc == 1:
                rec_correct += 1
        else:
            remain[verr] += 1
    anomaly_stats[size] = {
        "anomalies": len(anom), "by_type": dict(by_type), "by_reason": dict(by_reason),
        "patterns": pat, "recoverable_valid": rec_valid, "recoverable_correct": rec_correct,
        "remain_after_lenient": dict(remain),
    }

# ---------- 6. 共同有效样本 ----------
common_ids = [i for i in expected_ids if all(preds[s].get(i, {}).get("score") in (0, 1) for s in SIZES)]
common_n = len(common_ids)
common = {}
for s in SIZES:
    corr = sum(1 for qid in common_ids if preds[s][qid]["score"] == 1)
    bt = {}
    for t in ["single_choice", "multiple_choice", "fill_blank"]:
        qs = [qid for qid in common_ids if mt5[qid]["question_type"] == t]
        bt[t] = sum(1 for qid in qs if preds[s][qid]["score"] == 1) / len(qs) if qs else None
    common[s] = {"common_n": common_n, "accuracy": corr / common_n, "by_type": bt,
                 "invalid_or_missing": 9996 - summary[s]["valid"],
                 "valid_excluded": summary[s]["valid"] - len([qid for qid in common_ids if preds[s][qid]["score"] in (0, 1)])}

# 逐对共同有效（复算并与包内对照）
pairwise = []
for i, a in enumerate(SIZES):
    for b in SIZES[i + 1:]:
        cids = [qid for qid in expected_ids if preds[a].get(qid, {}).get("score") in (0, 1) and preds[b].get(qid, {}).get("score") in (0, 1)]
        ca = sum(1 for qid in cids if preds[a][qid]["score"] == 1) / len(cids)
        cb = sum(1 for qid in cids if preds[b][qid]["score"] == 1) / len(cids)
        pairwise.append({"left": a, "right": b, "common_valid": len(cids), "left_accuracy": ca, "right_accuracy": cb})

# 共同有效样本上的分学科准确率（更严格的可比口径）
subjects = sorted(set(x["subject"] for x in meta.values()))
common_subject = {}
for sub in subjects:
    qs = [qid for qid in common_ids if meta[qid]["subject"] == sub]
    common_subject[sub] = {"n": len(qs), **{s: sum(1 for qid in qs if preds[s][qid]["score"] == 1) / len(qs) for s in SIZES}}

# ---------- 7. 9B vs 27B 逐题变化 ----------
change_by_subject = {}
for sub in subjects:
    qs = [qid for qid in expected_ids if meta[qid]["subject"] == sub]
    c = Counter()
    for qid in qs:
        a = preds["9B"][qid]["score"]; b = preds["27B"][qid]["score"]
        if a == 1 and b == 1:
            c["both_correct"] += 1
        elif a == 0 and b == 1:
            c["improve"] += 1
        elif a == 1 and b == 0:
            c["regress"] += 1
        elif a == 0 and b == 0:
            c["both_wrong"] += 1
        else:
            c["anomaly"] += 1
    change_by_subject[sub] = dict(c)
change_by_stage = {}
for st in ["初中", "高中"]:
    qs = [qid for qid in expected_ids if meta[qid]["school_stage"] == st]
    c = Counter()
    for qid in qs:
        a = preds["9B"][qid]["score"]; b = preds["27B"][qid]["score"]
        if a == 1 and b == 1:
            c["both_correct"] += 1
        elif a == 0 and b == 1:
            c["improve"] += 1
        elif a == 1 and b == 0:
            c["regress"] += 1
        elif a == 0 and b == 0:
            c["both_wrong"] += 1
        else:
            c["anomaly"] += 1
    change_by_stage[st] = dict(c)

# ---------- 8. 运行环境信息 ----------
recheck = json.load(open(os.path.join(SRC, "结果复核记录.json"), encoding="utf-8"))
runtime_info = {}
for size, run in RUNS:
    rt = json.load(open(os.path.join(SRC, "runs", run, "runtime.json"), encoding="utf-8"))
    cfg = json.load(open(os.path.join(SRC, "runs", run, "config.json"), encoding="utf-8"))
    rc = next((x for x in recheck.get("validated_completed_models", []) if x.get("size") == size), {})
    runtime_info[size] = {"runtime": rt, "config": cfg,
                          "generation_seconds": rc.get("generation_seconds"),
                          "batch_sizes": rc.get("rows_by_actual_batch_size")}
platform_info = json.load(open(os.path.join(SRC, "platform_observation.json"), encoding="utf-8"))

# ---------- 保存基础分析 JSON ----------
all_metrics = {
    "sizes": SIZES, "summary": summary, "incremental": incremental, "multi_loss": multi_loss,
    "fill_blank_groups": fill_blank_groups, "anomaly_stats": anomaly_stats, "common_n": common_n,
    "common": common, "pairwise": pairwise, "common_subject": common_subject,
    "change_by_subject": change_by_subject, "change_by_stage": change_by_stage,
    "verify": verify, "runtime_info": runtime_info, "platform_info": platform_info,
}
json.dump(all_metrics, open(os.path.join(OUTDIR, "qwen35_analysis_metrics.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=2, default=str)

# ---------- 图表 ----------
def style(ax, grid_axis="x"):
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    ax.spines["left"].set_color("#bfbfbf"); ax.spines["bottom"].set_color("#bfbfbf")
    ax.tick_params(colors=SECONDARY, labelsize=9)
    ax.grid(axis=grid_axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)

def pct(v, nd=1):
    return "-" if v is None else f"{v*100:.{nd}f}%"

x = np.arange(len(SIZES))

# fig01 总体 scaling + coverage
fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.6), dpi=200)
ax = axes[0]
acc = [summary[s]["accuracy"] * 100 for s in SIZES]
macro = [summary[s]["macro_by_type"] * 100 for s in SIZES]
ax.plot(x, acc, color=CAT[0], marker="o", linewidth=2, markersize=6, label="总体准确率")
ax.plot(x, macro, color=CAT[1], marker="o", linewidth=2, markersize=6, label="题型宏平均（暂定）")
for i, v in enumerate(acc):
    ax.annotate(f"{v:.1f}", (i, v), textcoords="offset points", xytext=(0, 9), ha="center", fontsize=8.5, color=CAT[0])
for i, v in enumerate(macro):
    ax.annotate(f"{v:.1f}", (i, v), textcoords="offset points", xytext=(0, -14), ha="center", fontsize=8.5, color=CAT[1])
ax.set_xticks(x); ax.set_xticklabels(SIZES)
ax.set_ylim(0, 100)
ax.set_ylabel("百分比（%）", fontsize=9.5, color=SECONDARY)
ax.set_title("随参数规模变化的总体准确率与题型宏平均", fontsize=11.5, color=TEXT, pad=10)
ax.legend(loc="lower right", frameon=False, fontsize=9)
style(ax, "y")

ax = axes[1]
cov = [summary[s]["coverage"] * 100 for s in SIZES]
bars = ax.bar(x, cov, color=CAT[2], width=0.55)
for i, v in enumerate(cov):
    ax.annotate(f"{v:.2f}%", (i, v), textcoords="offset points", xytext=(0, 4), ha="center", fontsize=8.5, color=TEXT)
ax.set_xticks(x); ax.set_xticklabels(SIZES)
ax.set_ylim(90, 100.8)
ax.set_ylabel("有效覆盖率（%）", fontsize=9.5, color=SECONDARY)
ax.set_title("有效覆盖率：0.8B 与 2B 有较多格式异常", fontsize=11.5, color=TEXT, pad=10)
style(ax, "y")
fig.tight_layout()
fig.savefig(os.path.join(FIGDIR, "fig01_scaling_overall.png"), facecolor=SURFACE)
plt.close(fig)

# fig02 分题型 scaling
fig, axes = plt.subplots(1, 3, figsize=(13.2, 4.4), dpi=200, sharey=True)
specs = [("single_choice", "单项选择题", CAT[0]), ("multiple_choice", "多项选择题", CAT[1]), ("fill_blank", "填空题（暂定）", CAT[2])]
for ax, (t, title, color) in zip(axes, specs):
    vals = [summary[s]["by_type"][t]["accuracy"] * 100 for s in SIZES]
    bars = ax.bar(x, vals, color=color, width=0.55)
    for i, v in enumerate(vals):
        ax.annotate(f"{v:.1f}", (i, v), textcoords="offset points", xytext=(0, 4), ha="center", fontsize=8, color=TEXT)
    ax.set_xticks(x); ax.set_xticklabels(SIZES)
    ax.set_ylim(0, 100)
    ax.set_title(title, fontsize=11, color=TEXT, pad=8)
    style(ax, "y")
axes[0].set_ylabel("得分率（%）", fontsize=9.5, color=SECONDARY)
fig.suptitle("分题型得分率随参数规模变化：多选直到 27B 才明显起量", fontsize=12.5, color=TEXT, y=0.99)
fig.tight_layout(rect=[0, 0, 1, 0.95])
fig.savefig(os.path.join(FIGDIR, "fig02_type_scaling.png"), facecolor=SURFACE)
plt.close(fig)

# fig03 subject heatmap
# 直接从预测重算，与包内 CSV 一致
subj_acc = {}
for s in SIZES:
    d = {}
    for sub in subjects:
        qs = [qid for qid in expected_ids if meta[qid]["subject"] == sub and preds[s][qid]["score"] in (0, 1)]
        d[sub] = sum(1 for qid in qs if preds[s][qid]["score"] == 1) / len(qs) if qs else None
    subj_acc[s] = d
subject_order = sorted(subjects, key=lambda sub: np.mean([subj_acc[s][sub] for s in SIZES]))
mat = np.array([[subj_acc[s][sub] for sub in subject_order] for s in SIZES])
fig, ax = plt.subplots(figsize=(11.5, 4.4), dpi=200)
im = ax.imshow(mat, aspect="auto", cmap=SEQ_CMAP, vmin=0.3, vmax=1.0)
ax.set_xticks(range(len(subject_order))); ax.set_xticklabels(subject_order, fontsize=10, color=TEXT)
ax.set_yticks(range(len(SIZES))); ax.set_yticklabels(SIZES, fontsize=10, color=TEXT)
for i in range(mat.shape[0]):
    for j in range(mat.shape[1]):
        v = mat[i, j]
        ax.text(j, i, f"{v*100:.1f}", ha="center", va="center", fontsize=8.5,
                color="white" if v > 0.85 else TEXT)
ax.set_title("分学科准确率热力图（%，学科按平均难度从难到易从左到右）", fontsize=12.5, color=TEXT, pad=10)
ax.set_xticks(np.arange(-0.5, len(subject_order), 1), minor=True)
ax.set_yticks(np.arange(-0.5, len(SIZES), 1), minor=True)
ax.grid(which="minor", color="white", linewidth=1.5)
ax.tick_params(which="both", length=0)
cb = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.02)
cb.ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
cb.ax.tick_params(labelsize=8, colors=SECONDARY)
fig.tight_layout()
fig.savefig(os.path.join(FIGDIR, "fig03_subject_heatmap.png"), facecolor=SURFACE)
plt.close(fig)

# fig04 stage
stage_acc = {}
for st in ["初中", "高中"]:
    stage_acc[st] = {}
    for s in SIZES:
        qs = [qid for qid in expected_ids if meta[qid]["school_stage"] == st and preds[s][qid]["score"] in (0, 1)]
        stage_acc[st][s] = sum(1 for qid in qs if preds[s][qid]["score"] == 1) / len(qs) if qs else None
fig, ax = plt.subplots(figsize=(9.5, 4.2), dpi=200)
w = 0.36
jun = [stage_acc["初中"][s] * 100 for s in SIZES]
sen = [stage_acc["高中"][s] * 100 for s in SIZES]
b1 = ax.bar(x - w/2, jun, width=w, color=CAT[0], label="初中")
b2 = ax.bar(x + w/2, sen, width=w, color=CAT[1], label="高中")
for bars in (b1, b2):
    for b in bars:
        v = b.get_height()
        ax.annotate(f"{v:.1f}", (b.get_x() + b.get_width()/2, v), textcoords="offset points", xytext=(0, 3),
                    ha="center", fontsize=8, color=TEXT)
ax.set_xticks(x); ax.set_xticklabels(SIZES)
ax.set_ylim(0, 100)
ax.set_ylabel("准确率（%）", fontsize=9.5, color=SECONDARY)
ax.set_title("分学段准确率：所有规模均为初中高于高中", fontsize=12, color=TEXT, pad=10)
ax.legend(loc="upper left", frameon=False, fontsize=9)
style(ax, "y")
fig.tight_layout()
fig.savefig(os.path.join(FIGDIR, "fig04_stage.png"), facecolor=SURFACE)
plt.close(fig)

# fig05 anomalies
fig, ax = plt.subplots(figsize=(9.2, 4.2), dpi=200)
invalid = np.array([anomaly_stats[s]["by_reason"].get("invalid_format", 0) for s in SIZES], dtype=float)
parse = np.array([anomaly_stats[s]["by_reason"].get("parse_error", 0) for s in SIZES], dtype=float)
b1 = ax.bar(x, invalid, color=CAT[0], width=0.55, label="invalid_format（格式不合规）")
b2 = ax.bar(x, parse, bottom=invalid, color=CAT[1], width=0.55, label="parse_error（解析失败）")
for i, s in enumerate(SIZES):
    total = int(invalid[i] + parse[i])
    ax.annotate(f"{total}\n({total/9996*100:.2f}%)", (i, total), textcoords="offset points", xytext=(0, 4),
                ha="center", fontsize=8.5, color=TEXT)
ax.set_xticks(x); ax.set_xticklabels(SIZES)
ax.set_ylabel("异常题数", fontsize=9.5, color=SECONDARY)
ax.set_title("异常输出数量与构成随规模急剧下降（共 5×9,996 条记录）", fontsize=12, color=TEXT, pad=10)
ax.legend(loc="upper right", frameon=False, fontsize=8.5)
style(ax, "y")
fig.tight_layout()
fig.savefig(os.path.join(FIGDIR, "fig05_anomalies.png"), facecolor=SURFACE)
plt.close(fig)

# fig06 multi choice loss
fig, ax = plt.subplots(figsize=(9.2, 4.2), dpi=200)
ml_cats = [("missing_options", "漏选", CAT[0]), ("extra_options", "多选", CAT[1]),
           ("missing_and_extra_options", "漏选且多选", CAT[2]), ("anomaly", "异常", "#999999")]
left = np.zeros(len(SIZES))
for key, label, color in ml_cats:
    vals = np.array([multi_loss[s].get(key, 0) for s in SIZES], dtype=float)
    ax.bar(x, vals, bottom=left, color=color, width=0.55, label=label)
    left += vals
for i, s in enumerate(SIZES):
    ax.annotate(f"错/异常 {int(left[i])}\n答对 {summary[s]['by_type']['multiple_choice']['correct']}",
                (i, left[i]), textcoords="offset points", xytext=(0, 4), ha="center", fontsize=7.8, color=TEXT)
ax.set_xticks(x); ax.set_xticklabels(SIZES)
ax.set_ylabel("多选题题数（共 147 题）", fontsize=9.5, color=SECONDARY)
ax.set_title("多选题：各规模的错误类型构成", fontsize=12, color=TEXT, pad=10)
ax.set_ylim(0, 150)
ax.legend(loc="upper right", frameon=False, fontsize=8)
style(ax, "y")
fig.tight_layout()
fig.savefig(os.path.join(FIGDIR, "fig06_multi_errors.png"), facecolor=SURFACE)
plt.close(fig)

# fig07 9B -> 27B dumbbell by subject
subj27 = {sub: subj_acc["27B"][sub] for sub in subjects}
subj9 = {sub: subj_acc["9B"][sub] for sub in subjects}
sub_order2 = sorted(subjects, key=lambda sub: subj27[sub])
fig, ax = plt.subplots(figsize=(9.5, 4.6), dpi=200)
ys = np.arange(len(sub_order2))
for i, sub in enumerate(sub_order2):
    a, b = subj9[sub] * 100, subj27[sub] * 100
    ax.plot([a, b], [i, i], color="#bfbfbf", linewidth=1.4, zorder=1)
    ax.scatter([a], [i], color=CAT[0], s=46, zorder=3, edgecolor="white", linewidth=1.2)
    ax.scatter([b], [i], color=CAT[1], s=46, zorder=3, edgecolor="white", linewidth=1.2)
    ax.annotate(f"{a:.1f} → {b:.1f}（+{b-a:.1f}pp）", (b + 1.2, i), va="center", fontsize=8.3, color=TEXT)
ax.set_yticks(ys); ax.set_yticklabels(sub_order2, fontsize=9.5)
ax.set_xlim(45, 108)
ax.set_xlabel("准确率（%）", fontsize=9.5, color=SECONDARY)
ax.set_title("9B → 27B 各学科准确率变化（27B 全部学科提升）", fontsize=12, color=TEXT, pad=10)
ax.scatter([], [], color=CAT[0], label="9B"); ax.scatter([], [], color=CAT[1], label="27B")
ax.legend(loc="lower right", frameon=False, fontsize=9)
style(ax, "x")
fig.tight_layout()
fig.savefig(os.path.join(FIGDIR, "fig07_change_9b_27b.png"), facecolor=SURFACE)
plt.close(fig)

print("Qwen3.5 figures saved to", FIGDIR)
print("verification mismatches:", {s: verify[s]["score_mismatch"] for s in SIZES})
print("common valid:", common_n)
print("anomaly stats:", {s: {k: anomaly_stats[s][k] for k in ("anomalies", "by_reason", "recoverable_valid", "recoverable_correct")} for s in SIZES})
