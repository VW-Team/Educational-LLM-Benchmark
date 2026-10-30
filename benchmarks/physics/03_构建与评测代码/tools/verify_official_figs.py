#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""官网题配图复核：把「当前题图」和「原件里这道题所在的整段版面」并排画出来，人工比对。

起因：phy-0010（海南2022 第10题）的题图被配成了别处的电动机电路——
两轮自动核对都没抓住（尺寸正常、内容错），说明官网图必须「图 vs 原卷题区」并排看。

做法：
  1. 用 OCR 行定位这道题的题干首行（与数据集题干做相似度匹配）；
  2. 题区 = 从题干首行到下一题首行（或本页末尾）；
  3. 从原件渲染该题区，与 assets 里的当前图并排成一张对照表；
  4. 顺带标出该题区里 OCR 检出的图形框数量，供判断「该裁剪哪一块」。

用法：python verify_official_figs.py [--per-sheet 12] [--dpi 150]
"""

import argparse
import csv
import difflib
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
from collections import defaultdict

from PIL import Image, ImageDraw, ImageFont

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POPPLER = r"C:\Users\12522\.cache\codex-runtimes\codex-primary-runtime\dependencies\native\poppler\Library\bin"
STRIP = re.compile(r"[\s，。、；：？！“”‘’（）()\[\]【】,.．:;?!/\\|\-—_*#]+")
QSTART = re.compile(r"^\s*(\d{1,2})\s*[.．、]\s*\S")
CELL_W, CELL_H, COLS, PAD = 760, 420, 3, 11
# papers.csv 给海南2019 挂的是「答案卷」的行文件（hl2019_ans_ocr.jsonl），
# 核对题干要用试题卷的文本层（hl2019_text.jsonl）
LINES_OVERRIDE = {"海南省2019年初中学业水平考试物理": "hl2019_text.jsonl"}


def norm(s):
    return STRIP.sub("", s or "")


def get_font(size):
    for p in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def render_page(pdf, page, dpi, cache):
    key = f"{os.path.basename(pdf)}_p{page}_{dpi}.png"
    out = os.path.join(cache, key)
    if os.path.exists(out):
        im = Image.open(out); im.load(); return im
    with tempfile.TemporaryDirectory() as tmp:
        pfx = os.path.join(tmp, "p")
        subprocess.run([os.path.join(POPPLER, "pdftoppm.exe"), "-r", str(dpi), "-png",
                        "-f", str(page), "-l", str(page), pdf, pfx],
                       check=True, capture_output=True)
        f = [x for x in os.listdir(tmp) if x.startswith("p")][0]
        im = Image.open(os.path.join(tmp, f)); im.load()
        im.save(out)
        return im


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", default=os.path.join(BASE, "data", "physics_mcq.jsonl"))
    ap.add_argument("--papers", default=os.path.join(BASE, "data", "papers.csv"))
    ap.add_argument("--per-sheet", type=int, default=12)
    ap.add_argument("--dpi", type=int, default=150)
    ap.add_argument("--outdir", default=os.path.join(BASE, "_work", "cache", "official_verify"))
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    cache = os.path.join(BASE, "_work", "cache", "fix7", "pages")
    os.makedirs(cache, exist_ok=True)

    papers = {p["title"]: p for p in csv.DictReader(open(a.papers, encoding="utf-8-sig"))}
    lines_cache, boxes_cache = {}, {}
    rows = [json.loads(l) for l in open(a.items, encoding="utf-8") if l.strip()]
    rows = [r for r in rows if (r.get("src_file") or "").startswith("[官网]")]

    f_id, f_q, f_meta = get_font(15), get_font(12), get_font(11)
    sheet_rows = []
    report = []
    for r in rows:
        paper = r["src_file"].replace("[官网]", "", 1).strip()
        info = papers.get(paper)
        if not info:
            print("  ! 没有该卷:", paper); continue
        if paper not in lines_cache:
            lp = os.path.join(BASE, "_work", "step2_lines",
                              LINES_OVERRIDE.get(paper, info["lines_jsonl"]))
            data = [json.loads(l) for l in open(lp, encoding="utf-8")]
            lines_cache[paper] = data
            boxes_cache[paper] = {pg["page"]: (pg.get("figures") or []) for pg in data}
        pages = lines_cache[paper]
        # 1) 找题干首行
        key = norm(r["question"])[:14]
        best, best_ratio, best_pg = None, 0.0, None
        for pg in pages:
            for ln in pg["lines"]:
                t = norm(ln["text"])
                if not t:
                    continue
                ratio = difflib.SequenceMatcher(None, key, t[:len(key) + 8]).ratio()
                if ratio > best_ratio:
                    best, best_ratio, best_pg = ln, ratio, pg["page"]
        if best is None or best_ratio < 0.55:
            report.append([r["id"], paper, r.get("orig_no"), "?", "题干定位失败"])
            continue
        # 2) 题区
        page_lines = [ln for pg in pages if pg["page"] == best_pg for ln in pg["lines"]]
        nxt = None
        for ln in page_lines:
            if ln["top"] > best["top"] + 6 and QSTART.match(ln["text"]):
                nxt = ln["top"]; break
        y0, y1 = best["top"] - 5, (nxt - 5) if nxt else (best["bottom"] + 260)
        boxes = [b for b in boxes_cache[paper][best_pg] if b[1] >= y0 - 4 and b[3] <= y1 + 60]
        # 3) 渲染题区
        pdf = os.path.join(BASE, "raw_sources", info["pdf"])
        im = render_page(pdf, best_pg, a.dpi, cache)
        s = a.dpi / 72.0
        bx0 = max(0, int(6 * s)); bx1 = im.width
        by0 = max(0, int(y0 * s)); by1 = min(im.height, int(y1 * s))
        region = im.crop((bx0, by0, bx1, by1))
        region.thumbnail((330, 250))
        cur = None
        rel = r.get("figure_path") or r.get("options_image")
        if rel:
            cp = os.path.join(BASE, rel.replace("/", os.sep))
            if os.path.exists(cp):
                cur = Image.open(cp).convert("RGB")
                cur.thumbnail((300, 250))
        sheet_rows.append((r, cur, region, best_pg, len(boxes), best_ratio))
        report.append([r["id"], paper, r.get("orig_no"), best_pg,
                       f"题区图框 {len(boxes)} 个；当前图 {rel or '无'}"])

    sheets = []
    for si in range(0, len(sheet_rows), a.per_sheet):
        batch = sheet_rows[si:si + a.per_sheet]
        nrow = (len(batch) + COLS - 1) // COLS
        sheet = Image.new("RGB", (COLS * CELL_W, nrow * CELL_H), "white")
        dr = ImageDraw.Draw(sheet)
        for i, (r, cur, region, pg, nbox, ratio) in enumerate(batch):
            cx, cy = (i % COLS) * CELL_W, (i // COLS) * CELL_H
            dr.rectangle([cx, cy, cx + CELL_W - 1, cy + CELL_H - 1], outline="#bbbbbb")
            dr.text((cx + PAD, cy + 8), f"{r['id']}  {r.get('region','')} {r.get('year','')}  "
                                        f"第{pg}页  原卷题区图框 {nbox} 个",
                    font=f_id, fill="#0033aa")
            if cur is not None:
                sheet.paste(cur, (cx + PAD, cy + 32))
                dr.rectangle([cx + PAD - 1, cy + 31, cx + PAD + cur.width, cy + 32 + cur.height],
                             outline="#999999")
                dr.text((cx + PAD, cy + 34 + cur.height), "↑ 当前图", font=f_meta, fill="#aa0000")
            else:
                dr.text((cx + PAD, cy + 40), "（本题没有图）", font=f_meta, fill="#aa0000")
            rx = cx + 340
            sheet.paste(region, (rx, cy + 32))
            dr.rectangle([rx - 1, cy + 31, rx + region.width, cy + 32 + region.height],
                         outline="#009900")
            dr.text((rx, cy + 34 + region.height), "↑ 原卷题区", font=f_meta, fill="#006600")
            y = cy + 34
            for line in textwrap.wrap(r.get("question", "").replace("\n", " "), 30)[:6]:
                dr.text((cx + PAD, cy + CELL_H - 120 + (y - cy - 34) // 20 * 20), line,
                        font=f_q, fill="#222222")
                y += 20
        out = os.path.join(a.outdir, f"verify_{si // a.per_sheet + 1:02d}.png")
        sheet.save(out)
        sheets.append(out)
        print(f"  {out} （{len(batch)} 题）")
    with open(os.path.join(a.outdir, "report.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["item_id", "paper", "orig_no", "page", "说明"])
        w.writerows(report)
    print(f"\n共 {len(sheet_rows)} 题官网题 → {len(sheets)} 张对照表 → {a.outdir}")


if __name__ == "__main__":
    main()
