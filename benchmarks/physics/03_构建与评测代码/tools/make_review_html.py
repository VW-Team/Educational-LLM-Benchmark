#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把认知难度核对清单渲染成可填写、可导出、可回传的单文件 HTML。

  · 零外部依赖（不引 CDN），双击即可在浏览器打开
  · 图片走相对路径 assets/…，所以 HTML 必须放在 assets/ 的同级目录
  · 回答自动存浏览器 localStorage，关掉不丢
  · 导出 JSON 或 CSV，回传任意一个都能被 import_cognitive_review.py 读回

用法：python make_review_html.py
默认输出到工作区根目录的「认知难度核对表.html」，与 assets/ 同级。
"""

import argparse
import csv
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIERS = ["基础记忆", "应用推理", "综合探究"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", default=os.path.join(BASE, "data", "physics_mcq.jsonl"))
    ap.add_argument("--checklist", default=os.path.join(BASE, "docs", "认知难度核对清单.csv"))
    ap.add_argument("--template", default=os.path.join(BASE, "tools", "review_template.html"))
    ap.add_argument("--out", default=os.path.join(BASE, "认知难度核对表.html"))
    a = ap.parse_args()

    items = {r["id"]: r for r in
             (json.loads(l) for l in open(a.items, encoding="utf-8") if l.strip())}
    rows = list(csv.DictReader(open(a.checklist, encoding="utf-8-sig")))

    data = []
    for r in rows:
        it = items.get(r["item_id"], {})
        data.append({
            "id": r["item_id"], "machine": r["机器判定"], "why": r["命中判据"],
            "domain": r["领域"], "q": r["题干"],
            "opts": [r["A"], r["B"], r["C"], r["D"]],
            "fig": it.get("figure_path") or "",
            "optfig": it.get("options_image") or "",
        })

    tpl = open(a.template, encoding="utf-8").read()
    html = tpl.replace("__DATA__", json.dumps(data, ensure_ascii=False))
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write(html)

    print(f"已生成 {a.out}")
    print(f"  题量 {len(data)}：" + "、".join(
        f"{t} {sum(1 for d in data if d['machine'] == t)}" for t in TIERS))
    print(f"  带图题 {sum(1 for d in data if d['fig'] or d['optfig'])}")
    print(f"  大小 {os.path.getsize(a.out) / 1024:.0f} KB（图片走相对路径，需与 assets/ 同目录）")


if __name__ == "__main__":
    main()
