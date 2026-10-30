#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""复核大图 → 小图，供模型目视核对（413 事故后的标准做法）。

背景：目视核对要往对话里塞图，整页 PNG（0.5–5 MB/张）几十张就会把请求体撑爆
（DeepSeek 网关 413）。以后一律先压小再喂给模型：
  · 单张 JPEG ≤ 约 200 KB；
  · 一批 ≤ 8 张，看完立刻把结论写回磁盘；
  · 一个线程只做一个批次，做完换新线程（状态从磁盘恢复）。

两种模式：
  --official ID [ID ...]   从 official_verify_v2 的对照表按 (表号, 格号) 裁出这些题的格子
  --aux                    把 sheets_aux 的整张对照表缩放成 JPEG

用法：
  python prep_verify_images.py --official phy-0010 phy-0031 phy-0037 phy-0058
  python prep_verify_images.py --aux --width 1600
输出目录：_work/cache/verify_small/
"""

import argparse
import csv
import os
import sys

from PIL import Image

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CELL_W, CELL_H, COLS, PER_SHEET = 760, 420, 3, 12


def official(ids, outdir):
    """从 official_verify_v2 的对照表里裁出指定题目的格子。"""
    rep = os.path.join(BASE, "_work", "cache", "official_verify_v2", "report.csv")
    rows = list(csv.DictReader(open(rep, encoding="utf-8-sig")))
    # 注意：定位失败的题只进 report、不进对照表，算格号时要跳过，否则会错位一格
    placed = [r for r in rows if "定位失败" not in (r.get("说明") or "")]
    skipped = len(rows) - len(placed)
    if skipped:
        print(f"  （report 里 {skipped} 题定位失败，未上对照表，已跳过）")
    index = {r["item_id"]: i for i, r in enumerate(placed)}
    made = []
    for iid in ids:
        i = index.get(iid)
        if i is None:
            print(f"  ! {iid} 不在对照表里，跳过")
            continue
        sheet = i // PER_SHEET + 1
        cell = i % PER_SHEET
        r, c = cell // COLS, cell % COLS
        src = os.path.join(os.path.dirname(rep), f"verify_{sheet:02d}.png")
        if not os.path.exists(src):
            print(f"  ! 缺对照表 {src}，跳过 {iid}")
            continue
        im = Image.open(src)
        box = (c * CELL_W, r * CELL_H, (c + 1) * CELL_W, (r + 1) * CELL_H)
        out = os.path.join(outdir, f"of_{iid}.jpg")
        im.crop(box).convert("RGB").save(out, quality=88)
        made.append(out)
    return made


def aux(outdir, width):
    """把 sheets_aux 的整张对照表缩成 JPEG。"""
    src_dir = os.path.join(BASE, "_work", "cache", "sheets_aux")
    made = []
    for name in sorted(os.listdir(src_dir)):
        if not name.lower().endswith(".png"):
            continue
        im = Image.open(os.path.join(src_dir, name))
        if im.width > width:
            im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        out = os.path.join(outdir, "aux_" + os.path.splitext(name)[0] + ".jpg")
        im.convert("RGB").save(out, quality=78)
        made.append(out)
    return made


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--official", nargs="*", default=None,
                    help="要裁格子的题号，如 phy-0010 phy-0031")
    ap.add_argument("--aux", action="store_true", help="把 aux 对照表整体缩小")
    ap.add_argument("--width", type=int, default=1600, help="aux 缩放后的宽度（默认 1600）")
    ap.add_argument("--outdir", default=os.path.join(BASE, "_work", "cache", "verify_small"))
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    made = []
    if a.official is not None:
        made += official(a.official, a.outdir)
    if a.aux:
        made += aux(a.outdir, a.width)
    total = 0.0
    for p in made:
        kb = os.path.getsize(p) / 1024
        total += kb
        print(f"  {kb:6.1f} KB  {os.path.relpath(p, BASE)}")
    print(f"\n共 {len(made)} 张，合计 {total:.0f} KB → {a.outdir}")


if __name__ == "__main__":
    main()
