#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""按方案 §7 划分调试集 / 主测试集 / 较新年份切片。

三条硬约束：
  1. **同一套试卷不拆开** —— 以「来源单元」（真题＝一套卷，教辅＝一份文件）为单位整体分配
  2. **近重复题进同一切分** —— 先做字符 n-gram 近重复聚类，再用并查集把相关的来源单元绑在一起
  3. **较新切片** —— 按年份从新到旧整卷取，凑够约 10%；只声称「相对较新」，不声称无污染

比例参照方案 §7（调试 10% / 主测 80% / 较新 10%），物理 1200 题对应 120 / 960 / 120。

用法：python make_split.py [--items ../data/physics_mcq.jsonl]
"""

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STRIP = re.compile(r"[\s，。、；：？！“”‘’（）()\[\]【】,.．:;?!/\\|\-—_*#]+")
SIM_THRESHOLD = 0.80


def norm(s: str) -> str:
    return STRIP.sub("", s or "")


def grams(s: str, n: int = 3):
    s = norm(s)
    return {s[i:i + n] for i in range(len(s) - n + 1)} if len(s) >= n else {s}


class DSU:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", default=os.path.join(BASE, "data", "physics_mcq.jsonl"))
    ap.add_argument("--out-report", default=os.path.join(BASE, "docs", "划分说明.csv"))
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(a.items, encoding="utf-8") if l.strip()]

    # 来源单元：真题=一套卷，教辅=一份文件
    def unit_of(r):
        return (r.get("kind") or "?", r.get("paper") or r.get("src_file") or r["id"])

    dsu = DSU()
    for r in rows:
        dsu.find(unit_of(r))

    # 近重复聚类：字符 3-gram Jaccard ≥ 0.80 视为同一道题的变体
    gs = [grams(r.get("question", "")) for r in rows]
    near_pairs = 0
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            A, B = gs[i], gs[j]
            if not A or not B:
                continue
            inter = len(A & B)
            if inter == 0:
                continue
            if inter / len(A | B) >= SIM_THRESHOLD:
                if dsu.find(unit_of(rows[i])) != dsu.find(unit_of(rows[j])):
                    dsu.union(unit_of(rows[i]), unit_of(rows[j]))
                    near_pairs += 1

    groups = defaultdict(list)
    for r in rows:
        groups[dsu.find(unit_of(r))].append(r)

    def year_of(items):
        ys = [int(x["year"]) for x in items if str(x.get("year") or "").isdigit()]
        return max(ys) if ys else 0

    # 较新切片：按年份从新到旧整组取，凑够 ~10%
    total = len(rows)
    target_recent = round(total * 0.10)
    ordered = sorted(groups.items(), key=lambda kv: -year_of(kv[1]))
    recent, rest = [], []
    for _, items in ordered:
        (recent if len(recent) < target_recent else rest).extend(items)

    # 调试集：从剩余组里按年份轮转取，保证覆盖不同年份而不是全拿旧的
    target_dev = round(total * 0.10)
    recent_ids = {x["id"] for x in recent}
    rest_groups = [kv for kv in ordered
                   if kv[1] and kv[1][0]["id"] not in recent_ids]
    by_year = defaultdict(list)
    for _, items in rest_groups:
        by_year[year_of(items)].append(items)
    dev, test = [], []
    progress = True
    while len(dev) < target_dev and progress:
        progress = False
        for y in sorted(by_year, reverse=True):
            pool = by_year[y]
            if not pool:
                continue
            items = pool.pop(0)
            dev.extend(items)
            progress = True
            if len(dev) >= target_dev:
                break
    for y in by_year:
        for items in by_year[y]:
            test.extend(items)

    for r in rows:
        r["split"] = ""
    for r in recent:
        r["split"] = "recent"
    for r in dev:
        r["split"] = "dev"
    for r in test:
        r["split"] = "test"

    with open(a.items, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    dist = Counter(r["split"] for r in rows)
    print(f"划分完成：{len(rows)} 题")
    for k in ("dev", "test", "recent"):
        print(f"   {k:<7} {dist[k]:>4}  ({dist[k] / len(rows):.1%})")
    print(f"   近重复合并 {near_pairs} 对（阈值 Jaccard ≥ {SIM_THRESHOLD}）")
    print(f"   来源单元 {len(dsu.p)} 个 → 合并后 {len(groups)} 组")

    # 校验：同卷不拆、近重复不拆
    bad_unit = sum(1 for u in {unit_of(r) for r in rows}
                   if len({r["split"] for r in rows if unit_of(r) == u}) > 1)
    print(f"   同卷跨切分的来源单元：{bad_unit} 个（应为 0）")

    with open(a.out_report, "w", encoding="utf-8-sig", newline="") as fh:
        import csv
        w = csv.writer(fh)
        w.writerow(["切分", "题量", "来源单元数", "年份范围", "来源数(真题/教辅)"])
        for k in ("dev", "test", "recent"):
            sub = [r for r in rows if r["split"] == k]
            ys = sorted({str(r["year"]) for r in sub if r.get("year")})
            kinds = Counter(r.get("kind") for r in sub)
            w.writerow([k, len(sub), len({unit_of(r) for r in sub}),
                        f"{ys[0]}–{ys[-1]}" if ys else "-",
                        f"{kinds.get('真题', 0)}/{kinds.get('教辅', 0)}"])
    print(f"   报告 → {a.out_report}")


if __name__ == "__main__":
    main()
