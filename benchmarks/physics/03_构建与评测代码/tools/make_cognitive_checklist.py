#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成三档认知难度的人工核对清单。

范围按方案 §4.1：全部「基础记忆」「综合探究」逐题确认，加上「应用推理」分层抽 15%。
清单里给出题干、选项、机器判定和命中判据，复核人只需在「人工判定」列填正确档位。

用法：python make_cognitive_checklist.py [--items ../data/physics_mcq.jsonl] [--out ../docs/认知难度核对清单.csv]
"""

import argparse
import csv
import json
import os
import random
import sys
from collections import Counter, defaultdict

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIERS = ("基础记忆", "应用推理", "综合探究")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", default=os.path.join(BASE, "data", "physics_mcq.jsonl"))
    ap.add_argument("--audit", default=os.path.join(BASE, "audit", "认知难度标注轨迹.csv"))
    ap.add_argument("--out", default=os.path.join(BASE, "docs", "认知难度核对清单.csv"))
    ap.add_argument("--ratio", type=float, default=0.15, help="应用推理档的抽样比例")
    ap.add_argument("--seed", type=int, default=20261013)
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(a.items, encoding="utf-8") if l.strip()]
    trail = {t["item_id"]: t for t in csv.DictReader(open(a.audit, encoding="utf-8-sig"))}

    by_tier = defaultdict(list)
    for r in rows:
        by_tier[r.get("cognitive") or ""].append(r)

    random.seed(a.seed)
    picked = []
    for tier in TIERS:
        sub = by_tier.get(tier, [])
        if tier == "应用推理":
            # 按领域分层抽样，避免抽出来全是一两个领域
            by_dom = defaultdict(list)
            for r in sub:
                by_dom[r.get("domain") or "(未标)"].append(r)
            n = int(len(sub) * a.ratio)
            for dom, items in by_dom.items():
                k = max(1, round(n * len(items) / len(sub)))
                picked += random.sample(items, min(k, len(items)))
        else:
            picked += sub                      # 记忆档与综合档全量确认

    with open(a.out, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["item_id", "机器判定", "命中判据", "领域", "题干", "A", "B", "C", "D",
                    "人工判定", "改判理由", "复核人", "日期"])
        for r in picked:
            t = trail.get(r["id"], {})
            w.writerow([
                r["id"], r.get("cognitive", ""), t.get("判据", ""), r.get("domain", ""),
                r.get("question", ""), r.get("A", ""), r.get("B", ""),
                r.get("C", ""), r.get("D", ""), "", "", "", "",
            ])

    print(f"核对清单写入：{a.out}")
    print(f"  合计 {len(picked)} 题：" + "、".join(
        f"{t} {sum(1 for r in picked if r.get('cognitive') == t)}" for t in TIERS))
    print(f"  全量池：{dict(Counter(r.get('cognitive') for r in rows))}")
    print("  待填列：人工判定 / 改判理由 / 复核人 / 日期")


if __name__ == "__main__":
    main()
