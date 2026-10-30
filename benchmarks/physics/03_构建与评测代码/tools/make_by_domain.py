#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""按领域拆分数据集（发布物清单要求 `data/by_domain/*.csv`）。

列名与主兼容版一致（id, question, A–D, answer, explanation），另按领域分文件，便于按科/按板块分发。
用法：python make_by_domain.py
"""

import csv
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ITEMS = os.path.join(BASE, "data", "physics_mcq.jsonl")
OUTDIR = os.path.join(BASE, "data", "by_domain")


def safe(name):
    return re.sub(r'[\\/:*?"<>|\s]+', "_", name).strip("_") or "未标注"


def main():
    rows = [json.loads(l) for l in open(ITEMS, encoding="utf-8") if l.strip()]
    os.makedirs(OUTDIR, exist_ok=True)
    by = {}
    for r in rows:
        by.setdefault(r.get("domain") or "未标注", []).append(r)
    for dom, rs in sorted(by.items(), key=lambda x: -len(x[1])):
        out = os.path.join(OUTDIR, safe(dom) + ".csv")
        with open(out, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["id", "question", "A", "B", "C", "D", "answer", "explanation"])
            for r in rs:
                w.writerow([r["id"], r.get("question", ""), r.get("A", ""), r.get("B", ""),
                            r.get("C", ""), r.get("D", ""), r.get("answer", ""), r.get("explanation", "")])
        print(f"  {len(rs):4}  {os.path.relpath(out, BASE)}")
    print(f"共 {len(by)} 个领域 → {os.path.relpath(OUTDIR, BASE)}")


if __name__ == "__main__":
    main()
