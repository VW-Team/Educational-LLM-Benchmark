#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成人工核对清单（Markdown）与批次统计。

用法：python make_report.py [--items ../data/physics_mcq.jsonl] [--out ../docs/首批候选核对清单.md]
"""

import argparse
import json
import os
import sys
from collections import Counter, defaultdict

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", default=os.path.join(BASE, "data", "physics_mcq.jsonl"))
    ap.add_argument("--out", default=os.path.join(BASE, "docs", "首批候选核对清单.md"))
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(a.items, encoding="utf-8") if l.strip()]
    by_paper = defaultdict(list)
    for r in rows:
        by_paper[(r["year"], r["region"], r["paper"])].append(r)

    lines = ["# 物理单选首批候选 · 人工核对清单", ""]
    lines.append(f"共 **{len(rows)} 题**，来自 **{len(by_paper)} 套官方试卷**。"
                 "每题给出题号、答案与原文，请对照 `raw_sources/` 里的原件逐题核对。")
    lines.append("")
    lines.append("| 项目 | 数值 |")
    lines.append("| --- | --- |")
    lines.append(f"| 总题数 | {len(rows)} |")
    lines.append(f"| 答案分布 | " + "、".join(f"{k} {v}" for k, v in sorted(Counter(r["answer"] for r in rows).items())) + " |")
    lines.append(f"| 含图题 | {sum(1 for r in rows if r['has_figure'])}（已裁图 {sum(1 for r in rows if r['figure_path'])}） |")
    lines.append(f"| 自动检测有疑问 | {sum(1 for r in rows if r['flags'])} |")
    lines.append(f"| 领域分布 | " + "、".join(f"{k} {v}" for k, v in Counter(r["domain"] or "未定" for r in rows).most_common()) + " |")
    lines.append("")

    for (year, region, paper), items in sorted(by_paper.items()):
        lines.append(f"## {paper}（{year}，{region}，{len(items)} 题）")
        lines.append("")
        lines.append("| id | 原题号 | 答案 | 领域 | 图 | 题干 | A | B | C | D | 备注 |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for r in items:
            fig = {"none": "—", "auxiliary": "辅助", "required": "必需"}.get(r["figure_level"], "")
            q = r["question"].replace("|", "丨")
            cells = [r["id"], r["orig_no"], r["answer"], r["domain"] or "未定", fig, q,
                     r["A"], r["B"], r["C"], r["D"], "；".join(r["flags"])]
            lines.append("| " + " | ".join(c.replace("\n", " ") for c in cells) + " |")
        lines.append("")

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print(f"写入 {a.out}（{len(rows)} 题）")


if __name__ == "__main__":
    main()
