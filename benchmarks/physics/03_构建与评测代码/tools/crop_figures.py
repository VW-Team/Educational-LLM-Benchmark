#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""按题目记录里的 figure_box 从试卷原图上裁出插图，存成 assets/<id>.png。

figure_box 是 extract_lines.py 记录的页面坐标（单位 pt）。这里按同样的 dpi
重新渲染对应页，再按比例换算成像素裁剪，四周留一点白边。

用法：python crop_figures.py <physics_mcq.jsonl> [--dpi 200]
"""

import argparse
import json
import os
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POPPLER = r"C:\Users\12522\.cache\codex-runtimes\codex-primary-runtime\dependencies\native\poppler\Library\bin"
PAD_PT = 6.0


def union(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def crop(img, box, scale, pad=PAD_PT):
    x0 = max(0, int((box[0] - pad) * scale))
    y0 = max(0, int((box[1] - pad) * scale))
    x1 = min(img.width, int((box[2] + pad) * scale))
    y1 = min(img.height, int((box[3] + pad) * scale))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    return img.crop((x0, y0, x1, y1))


def render_page(pdf, page, dpi, out_prefix):
    subprocess.run(
        [os.path.join(POPPLER, "pdftoppm.exe"), "-r", str(dpi), "-png",
         "-f", str(page), "-l", str(page), pdf, out_prefix],
        check=True, capture_output=True,
    )
    matches = [p for p in os.listdir(os.path.dirname(out_prefix))
               if os.path.basename(out_prefix) in p]
    return os.path.join(os.path.dirname(out_prefix), matches[0])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("items")
    ap.add_argument("--papers", default=os.path.join(BASE, "data", "papers.csv"))
    ap.add_argument("--assets", default=os.path.join(BASE, "assets"))
    ap.add_argument("--dpi", type=int, default=200)
    a = ap.parse_args()

    import csv
    from PIL import Image

    with open(a.papers, encoding="utf-8-sig", newline="") as fh:
        papers = {p["source_id"]: p for p in csv.DictReader(fh)}
    rows = [json.loads(l) for l in open(a.items, encoding="utf-8") if l.strip()]

    os.makedirs(a.assets, exist_ok=True)
    cache_dir = os.path.join(BASE, "_work", "cache", "render")
    os.makedirs(cache_dir, exist_ok=True)
    done = skipped = 0
    # 渲染缓存放在工作目录里，不用临时目录：Windows 上 PIL 会占住文件句柄，
    # TemporaryDirectory 退出时删不掉，会抛 PermissionError。
    cache = {}
    for r in rows:
        meta = papers.get(r["source_id"])
        if not meta:
            skipped += 1
            continue
        pdf = os.path.join(BASE, "raw_sources", meta["pdf"])
        if not os.path.exists(pdf):
            skipped += 1
            continue
        fbox = r.get("figure_box")
        if not fbox:
            skipped += 1
            continue
        key = (pdf, r["page"])
        if key not in cache:
            stem = os.path.splitext(os.path.basename(pdf))[0]
            pfx = os.path.join(cache_dir, f"{stem}_p{r['page']:03d}")
            cache[key] = render_page(pdf, r["page"], a.dpi, pfx)
        scale = a.dpi / 72.0
        with Image.open(cache[key]) as img:
            piece = crop(img, fbox, scale)
            if piece is None:      # 版面异常的框（宽高为负或过小）直接跳过
                skipped += 1
                continue
            out = os.path.join(a.assets, f"{r['id']}.png")
            piece.save(out)
        r["figure_path"] = f"assets/{r['id']}.png"
        done += 1

        # 选项本身是插图的题（如四个电路图当 A/B/C/D）：
        # 四个选项的图会被图形检测分别框出来，这里整体裁一张 options 图交给多模态模型读。
        if not any(r.get(c) for c in "ABCD") and r.get("figure_boxes"):
            ub = union(r["figure_boxes"])
            with Image.open(cache[key]) as img:
                piece = crop(img, ub, scale, pad=10.0)
                if piece is not None:
                    op = os.path.join(a.assets, f"{r['id']}_options.png")
                    piece.save(op)
                    r["options_image"] = f"assets/{r['id']}_options.png"

    with open(a.items, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"裁图 {done} 张，跳过 {skipped} 条")


if __name__ == "__main__":
    main()
