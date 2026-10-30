#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""由「物理知识点体系.csv」生成「物理主题覆盖表.csv」。

覆盖表是本周交付物之一：按 年级 → 领域 → 主题 汇总候选题的采集进度。
每次采集完候选题后重新运行本脚本，即可刷新覆盖表的「已采集/题量分布」两列。

用法：
    python build_coverage.py                 # 只用知识点体系生成空表
    python build_coverage.py --candidates ../data/物理候选题.csv
"""

import argparse
import csv
import json
import os
from collections import OrderedDict

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAXONOMY = os.path.join(BASE, "docs", "物理知识点体系.csv")
OUT = os.path.join(BASE, "docs", "物理主题覆盖表.csv")
DEFAULT_CAND = os.path.join(BASE, "data", "physics_mcq.jsonl")

COLS = [
    "年级", "领域", "主题", "知识点数",
    "目标候选数", "已采集", "单选", "多选",
    "无图", "图像辅助", "图像必需",
    "覆盖年级数", "状态",
]
# 物理正式集 1200 题（960 单选 + 240 多选），候选池建议 1500~1700；按主题数平摊后取整。
TARGET_TOTAL = 1600


def load_taxonomy() -> "OrderedDict[tuple, dict]":
    rows = OrderedDict()
    with open(TAXONOMY, encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            key = (r["年级"], r["领域"], r["主题"])
            rows.setdefault(key, {"n_kp": 0, "章节": set()})["n_kp"] += 1
            rows[key]["章节"].add(r["人教版章节"])
    return rows


def count_candidates(path: str) -> dict:
    stats: dict = {}
    if not os.path.exists(path):
        return stats
    if path.endswith(".jsonl"):
        # 主数据集格式：领域已初标，主题待标；没有主题时按领域归并
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                r = json.loads(line)
                key = (r.get("grade") or "未标年级", r.get("domain") or "未标领域",
                       r.get("topic") or "")
                s = stats.setdefault(key, {"已采集": 0, "单选": 0, "多选": 0,
                                           "无图": 0, "图像辅助": 0, "图像必需": 0})
                s["已采集"] += 1
                s["单选"] += 1
                lvl = {"none": "无图", "auxiliary": "图像辅助",
                       "required": "图像必需"}.get(r.get("figure_level"), "无图")
                s[lvl] += 1
        return stats
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            key = (r.get("年级", ""), r.get("领域", ""), r.get("主题", ""))
            s = stats.setdefault(key, {"已采集": 0, "单选": 0, "多选": 0,
                                       "无图": 0, "图像辅助": 0, "图像必需": 0})
            s["已采集"] += 1
            s["单选" if r.get("题型") == "单选" else "多选"] += (
                1 if r.get("题型") in ("单选", "多选") else 0
            )
            lvl = r.get("图像依赖等级") or "无图"
            if lvl in s:
                s[lvl] += 1
    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", default=DEFAULT_CAND)
    a = ap.parse_args()

    tax = load_taxonomy()
    stats = count_candidates(a.candidates)
    per_topic = max(1, round(TARGET_TOTAL / max(1, len(tax))))

    out_rows = []
    for (grade, domain, topic), meta in tax.items():
        s = stats.get((grade, domain, topic), {})
        got = s.get("已采集", 0)
        out_rows.append({
            "年级": grade, "领域": domain, "主题": topic,
            "知识点数": meta["n_kp"],
            "目标候选数": per_topic,
            "已采集": got,
            "单选": s.get("单选", 0), "多选": s.get("多选", 0),
            "无图": s.get("无图", 0),
            "图像辅助": s.get("图像辅助", 0),
            "图像必需": s.get("图像必需", 0),
            "覆盖年级数": 1,
            "状态": "未开始" if got == 0 else ("达标" if got >= per_topic else "进行中"),
        })

    with open(OUT, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        w.writerows(out_rows)

    total = sum(r["已采集"] for r in out_rows)
    print(f"主题数={len(out_rows)} 每主题目标候选数={per_topic} 已采集={total}")
    print(f"saved={OUT}")

    # 主题还没标注时，主题表全是 0；额外输出一张按领域汇总的表，便于看当前进度
    dom = {}
    for (grade, domain, topic), s in stats.items():
        d = dom.setdefault(domain, {"已采集": 0, "无图": 0, "图像辅助": 0, "图像必需": 0})
        d["已采集"] += s["已采集"]
        for k in ("无图", "图像辅助", "图像必需"):
            d[k] += s.get(k, 0)
    if dom:
        dom_path = os.path.join(BASE, "docs", "物理领域覆盖表.csv")
        with open(dom_path, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["领域", "已采集", "无图", "图像辅助", "图像必需"])
            for k, v in sorted(dom.items(), key=lambda x: -x[1]["已采集"]):
                w.writerow([k, v["已采集"], v["无图"], v["图像辅助"], v["图像必需"]])
        print(f"saved={dom_path}")


if __name__ == "__main__":
    main()
