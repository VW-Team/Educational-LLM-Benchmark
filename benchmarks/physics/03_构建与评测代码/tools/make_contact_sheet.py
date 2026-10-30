#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把所有带图题渲染成对照大图（左边题图、右边题干），用于人工逐张核对配图是否正确。

为什么要这个：几何检查抓不到「尺寸正常但内容错」的图（实测 phy-0050 就是
尺寸正常、内容抓错）。只有把图和题摆在一起看，才能发现配错。

用法：python make_contact_sheet.py --ids official|all [--per-sheet 12] [--outdir ...]
      python make_contact_sheet.py --what options      # 只看选项图题（每题选项就是图）

--what figure  只出「有题图」的题（figure_path 非空）
--what options 只出「选项本身是图」的题（options_image 非空），核对的是选项带
--what all     两者都出，每题一张（优先题图）

同时把「第几张对照表 = 哪些题号」写进 manifest.csv，便于把目视核对结论追溯到具体题。
"""

import argparse
import csv
import json
import os
import sys
import textwrap

from PIL import Image, ImageDraw, ImageFont

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CELL_W, CELL_H = 640, 400
PAD = 10
COLS = 3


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
    ap.add_argument("--ids", default="all", choices=["official", "all"])
    ap.add_argument("--what", default="all", choices=["figure", "options", "all", "aux"],
                    help="figure=只出题图题；options=只出选项图题；all=每题一张（优先题图）；"
                         "aux=有图但题干没提图的题（配错风险最高的一类）")
    ap.add_argument("--per-sheet", type=int, default=12)
    ap.add_argument("--outdir", default=os.path.join(BASE, "_work", "cache", "sheets"))
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(os.path.join(BASE, "data", "physics_mcq.jsonl"),
                                        encoding="utf-8") if l.strip()]
    if a.ids == "official":
        # 判据用 src_file 前缀，不能用 official.jsonl 的 id——
        # 那批 id 是临时编号，和主数据集的全局 id 会错位。
        rows = [r for r in rows if (r.get("src_file") or "").startswith("[官网]")]
    if a.what == "figure":
        rows = [r for r in rows if r.get("figure_path")]
    elif a.what == "options":
        rows = [r for r in rows if r.get("options_image")]
    elif a.what == "aux":
        import re as _re
        rows = [r for r in rows if r.get("figure_path") and not _re.search(
            r"如?图|图中|图示|下图|上图|图\s*\d+|[（(]图", r.get("question", ""))]
    else:
        rows = [r for r in rows if r.get("figure_path") or r.get("options_image")]

    f_id, f_q, f_meta = get_font(17), get_font(14), get_font(12)
    os.makedirs(a.outdir, exist_ok=True)
    sheets = []
    manifest = []
    for si in range(0, len(rows), a.per_sheet):
        batch = rows[si:si + a.per_sheet]
        nrow = (len(batch) + COLS - 1) // COLS
        W, H = COLS * CELL_W, nrow * CELL_H
        sheet = Image.new("RGB", (W, H), "white")
        dr = ImageDraw.Draw(sheet)
        for i, r in enumerate(batch):
            cx, cy = (i % COLS) * CELL_W, (i // COLS) * CELL_H
            dr.rectangle([cx, cy, cx + CELL_W - 1, cy + CELL_H - 1], outline="#cccccc")
            # 左：题图（options 分册强制用选项图，否则带题图的题会显示错图——
            # 实测 phy-0053 在选项分册里显示成了题图）
            if a.what == "options":
                rel = r.get("options_image")
            else:
                rel = r.get("figure_path") or r.get("options_image")
            tag = "选项图" if (r.get("options_image") and not r.get("figure_path")) else "题图"
            fp = os.path.join(BASE, rel.replace("/", os.sep))
            try:
                im = Image.open(fp).convert("RGB")
                im.thumbnail((260, 240))
                sheet.paste(im, (cx + PAD, cy + 40))
                dr.rectangle([cx + PAD - 1, cy + 39, cx + PAD + im.width, cy + 40 + im.height],
                             outline="#999999")
            except Exception as e:  # noqa: BLE001
                dr.text((cx + PAD, cy + 40), f"读取失败 {e}", font=f_meta, fill="red")
            dr.text((cx + PAD, cy + 10), f"{r['id']}  [{tag}]  {r.get('kind','')} "
                                         f"{r.get('region','')} {r.get('year','')}  "
                                         f"{r.get('grade','')}",
                    font=f_id, fill="#0033aa")
            # 右：题干 + 选项
            tx = cx + 282
            y = cy + 12
            for line in textwrap.wrap(r.get("question", "").replace("\n", " "), 21)[:11]:
                dr.text((tx, y), line, font=f_q, fill="black"); y += 19
            y += 4
            for c in "ABCD":
                v = (r.get(c) or "").strip()
                if v:
                    for line in textwrap.wrap(f"{c}. " + v, 24)[:2]:
                        dr.text((tx, y), line, font=f_meta, fill="#333333"); y += 16
                    y += 1
            dr.text((cx + PAD, cy + CELL_H - 18),
                    f"答案 {r.get('answer','')} | 图像等级 {r.get('figure_level','')}",
                    font=f_meta, fill="#666666")
        out = os.path.join(a.outdir, f"sheet_{si // a.per_sheet + 1:02d}.png")
        sheet.save(out)
        sheets.append(out)
        manifest.append([os.path.basename(out)] + [r["id"] for r in batch])
        print(f"  {out}  （{len(batch)} 题）")

    with open(os.path.join(a.outdir, "manifest.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sheet", "item_ids..."])
        w.writerows(manifest)
    print(f"\n共 {len(rows)} 题，{len(sheets)} 张对照图 → {a.outdir}")
    print(f"清单 → {os.path.join(a.outdir, 'manifest.csv')}")


if __name__ == "__main__":
    main()
