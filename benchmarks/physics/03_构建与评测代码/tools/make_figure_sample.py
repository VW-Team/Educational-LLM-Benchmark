#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""教辅插图 15% 人工抽检：分层抽样 + 生成对照表（JPEG，防 413）。

- 总体：来自教辅合集（src_file 非 "[官网]" 开头，含合集里的赠中考真题）且有题图的题，共 421 题；
- 抽样：按年级分层、固定随机种子（20261013），默认比例 15%；
- 产出：
    audit/教辅插图抽检_清单.csv                抽样清单（含待填的 结论/备注/复核人/日期）
    _work/cache/figure_sample/sample_XX.jpg   对照表：左=题图，右=题干+选项，12 题/张
    _work/cache/figure_sample/manifest.csv    第几张 = 哪些题号
用法：python make_figure_sample.py [--ratio 0.15] [--per-sheet 12] [--width 1600]
"""

import argparse
import csv
import json
import os
import random
import sys
import textwrap
from collections import defaultdict

from PIL import Image, ImageDraw, ImageFont

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CELL_W, CELL_H, COLS, PAD = 640, 400, 3, 10
SEED = 20261013


def get_font(size):
    for p in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf",
              r"C:\Windows\Fonts\simsun.ttc"):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:  # noqa: BLE001
                continue
    return ImageFont.load_default()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ratio", type=float, default=0.15)
    ap.add_argument("--per-sheet", type=int, default=12)
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--outdir", default=os.path.join(BASE, "_work", "cache", "figure_sample"))
    ap.add_argument("--list-out", default=os.path.join(BASE, "audit", "教辅插图抽检_清单.csv"))
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(os.path.join(BASE, "data", "physics_mcq.jsonl"),
                                        encoding="utf-8") if l.strip()]
    pop = [r for r in rows
           if not (r.get("src_file") or "").startswith("[官网]") and r.get("figure_path")]
    by_grade = defaultdict(list)
    for r in pop:
        by_grade[r.get("grade") or "(未标)"].append(r)

    rng = random.Random(SEED)
    picked = []
    for g in sorted(by_grade):
        items = sorted(by_grade[g], key=lambda r: r["id"])
        k = max(1, round(len(items) * a.ratio))
        picked += rng.sample(items, min(k, len(items)))
    picked.sort(key=lambda r: r["id"])
    print(f"总体 {len(pop)} 题；按年级分层抽样 {len(picked)} 题"
          f"（{a.ratio:.0%}）：" + "、".join(f"{g} {k}/{len(by_grade[g])}"
                                             for g, k in ((g, max(1, round(len(v) * a.ratio)))
                                                          for g, v in sorted(by_grade.items()))))

    f_id, f_q, f_meta = get_font(17), get_font(14), get_font(12)
    os.makedirs(a.outdir, exist_ok=True)
    manifest = []
    for si in range(0, len(picked), a.per_sheet):
        batch = picked[si:si + a.per_sheet]
        nrow = (len(batch) + COLS - 1) // COLS
        W, H = COLS * CELL_W, nrow * CELL_H
        sheet = Image.new("RGB", (W, H), "white")
        dr = ImageDraw.Draw(sheet)
        for i, r in enumerate(batch):
            cx, cy = (i % COLS) * CELL_W, (i // COLS) * CELL_H
            dr.rectangle([cx, cy, cx + CELL_W - 1, cy + CELL_H - 1], outline="#cccccc")
            fp = os.path.join(BASE, r["figure_path"].replace("/", os.sep))
            try:
                im = Image.open(fp).convert("RGB")
                im.thumbnail((260, 250))
                sheet.paste(im, (cx + PAD, cy + 44))
                dr.rectangle([cx + PAD - 1, cy + 43, cx + PAD + im.width, cy + 44 + im.height],
                             outline="#999999")
            except Exception as e:  # noqa: BLE001
                dr.text((cx + PAD, cy + 50), f"读取失败 {e}", font=f_meta, fill="red")
            src = os.path.basename(r.get("src_file") or "")
            dr.text((cx + PAD, cy + 8), f"{r['id']}  {r.get('grade','')}  {r.get('domain','')}",
                    font=f_id, fill="#0033aa")
            dr.text((cx + PAD, cy + 26), f"[{r.get('figure_level','')}] {src[:46]}", font=f_meta,
                    fill="#666666")
            tx, y = cx + 282, cy + 12
            for line in textwrap.wrap((r.get("question") or "").replace("\n", " "), 21)[:12]:
                dr.text((tx, y), line, font=f_q, fill="black")
                y += 19
            y += 4
            for c in "ABCD":
                v = (r.get(c) or "").strip()
                if v:
                    for line in textwrap.wrap(f"{c}. " + v, 24)[:2]:
                        dr.text((tx, y), line, font=f_meta, fill="#333333")
                        y += 16
                    y += 1
            dr.text((cx + PAD, cy + CELL_H - 18),
                    f"答案 {r.get('answer','')} | 图 {os.path.basename(r['figure_path'])}",
                    font=f_meta, fill="#666666")
        out = os.path.join(a.outdir, f"sample_{si // a.per_sheet + 1:02d}.jpg")
        if sheet.width > a.width:
            sheet = sheet.resize((a.width, round(sheet.height * a.width / sheet.width)),
                                 Image.LANCZOS)
        sheet.save(out, quality=82)
        manifest.append([os.path.basename(out)] + [r["id"] for r in batch])
        print(f"  {os.path.basename(out)}  {os.path.getsize(out)//1024} KB  （{len(batch)} 题）")

    with open(os.path.join(a.outdir, "manifest.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows([["sheet", "item_ids..."]] + manifest)
    with open(a.list_out, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["序号", "item_id", "年级", "领域", "图等级", "来源文件", "图文件",
                    "题干", "A", "B", "C", "D", "答案", "结论", "问题说明", "复核人", "日期"])
        for i, r in enumerate(picked, 1):
            w.writerow([i, r["id"], r.get("grade", ""), r.get("domain", ""), r.get("figure_level", ""),
                        r.get("src_file", ""), r.get("figure_path", ""), r.get("question", ""),
                        r.get("A", ""), r.get("B", ""), r.get("C", ""), r.get("D", ""), r.get("answer", ""),
                        "", "", "", ""])
    print(f"\n抽样清单 → {os.path.relpath(a.list_out, BASE)}（{len(picked)} 行，待填结论）")
    print(f"对照表 → {os.path.relpath(a.outdir, BASE)}")


if __name__ == "__main__":
    main()
