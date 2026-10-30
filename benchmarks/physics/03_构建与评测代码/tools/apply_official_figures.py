#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把官网卷重裁后的插图按**题干内容**应用到主数据集。

为什么不能按 id 直接对应：official.jsonl 里的 id 是那批 83 题的临时编号，
主数据集的 id 是 1200 题的全局编号，两者会错位（踩过坑：直接按 id 裁图会覆盖
掉 3 道教辅题的图）。所以这里以题干归一化文本为匹配键。

用法：python apply_official_figures.py [--assets ../assets] [--dry-run]
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POPPLER = r"C:\Users\12522\.cache\codex-runtimes\codex-primary-runtime\dependencies\native\poppler\Library\bin"
STRIP = re.compile(r"[\s，。、；：？！“”‘’（）()\[\]【】,.．:;?!/\\|\-—_*#]+")


def norm(s):
    return STRIP.sub("", s or "").lower()


def grams(s, n=3):
    s = norm(s)
    return {s[i:i + n] for i in range(len(s) - n + 1)} if len(s) >= n else {s}


def best_match(text, pool, threshold=0.82):
    """精确匹配失败时退到字符 3-gram Jaccard。

    同一份卷子前后两次 OCR（换了 dpi 或阈值）会产出个别字不同的题干，
    精确匹配会漏掉（实测漏了 8 题）。这里用相似度兜底。
    """
    g = grams(text)
    best, best_s = None, 0.0
    for key, val in pool.items():
        g2 = grams(key)
        if not g or not g2:
            continue
        inter = len(g & g2)
        if inter == 0:
            continue
        s = inter / len(g | g2)
        if s > best_s:
            best, best_s = val, s
    return (best, best_s) if best_s >= threshold else (None, best_s)


def crop(src_pdf, page, box, dpi, out_path):
    from PIL import Image
    with tempfile.TemporaryDirectory() as tmp:
        pfx = os.path.join(tmp, "p")
        subprocess.run([os.path.join(POPPLER, "pdftoppm.exe"), "-r", str(dpi), "-png",
                        "-f", str(page), "-l", str(page), src_pdf, pfx],
                       check=True, capture_output=True)
        files = [f for f in os.listdir(tmp) if f.startswith("p")]
        if not files:
            return False
        with Image.open(os.path.join(tmp, files[0])) as im:
            s = dpi / 72.0
            x0 = max(0, int((box[0] - 6) * s)); y0 = max(0, int((box[1] - 6) * s))
            x1 = min(im.width, int((box[2] + 6) * s)); y1 = min(im.height, int((box[3] + 6) * s))
            if x1 - x0 < 8 or y1 - y0 < 8:
                return False
            im.crop((x0, y0, x1, y1)).save(out_path)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--official", default=os.path.join(BASE, "_work", "step4_candidates", "official.jsonl"))
    ap.add_argument("--items", default=os.path.join(BASE, "data", "physics_mcq.jsonl"))
    ap.add_argument("--papers", default=os.path.join(BASE, "data", "papers.csv"))
    ap.add_argument("--assets", default=os.path.join(BASE, "assets"))
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    import csv
    papers = {}
    for p in csv.DictReader(open(a.papers, encoding="utf-8-sig")):
        papers[p["title"]] = p

    off = [json.loads(l) for l in open(a.official, encoding="utf-8") if l.strip()]
    main_rows = [json.loads(l) for l in open(a.items, encoding="utf-8") if l.strip()]
    # 主键用「卷名 + 原题号」，不要用题干文本——
    # 不同年份的卷子会出现一模一样的题（实测福建2023 与福建2024 都有
    # 「下列做法符合安全用电原则的是」），按文本匹配会把 A 卷的图配到 B 卷的题上。
    by_key, by_text = {}, {}
    for r in main_rows:
        if (r.get("src_file") or "").startswith("[官网]"):
            paper = r["src_file"].replace("[官网]", "", 1).strip()
            by_key[(paper, str(r.get("orig_no")))] = [r]
        by_text.setdefault(norm(r["question"]), []).append(r)

    def lookup(rec):
        """先按 (卷名, 原题号) 精确取；取不到再退到题干文本（含模糊）。"""
        hit = by_key.get((rec.get("paper", ""), str(rec.get("orig_no"))))
        if hit:
            return hit, "卷+题号"
        hit = by_text.get(norm(rec["question"]))
        if hit:
            return hit, "题干"
        cand, score = best_match(rec["question"], {k: v for k, v in by_text.items()})
        if cand:
            return cand, f"模糊{score:.2f}"
        return [], "-"

    applied = nocrop = nomatch = 0
    fixed_ids = []
    for r in off:
        if not r.get("figure_box"):
            continue
        hits, how = lookup(r)
        if not hits:
            nomatch += 1
            print(f"  ! 主数据集里找不到对应题：{r['id']} {r['question'][:34]}")
            continue
        tgt = hits[0]
        pdf = papers.get(r["paper"], {}).get("pdf")
        src = os.path.join(BASE, "raw_sources", pdf) if pdf else None
        if not src or not os.path.exists(src):
            nocrop += 1
            print(f"  ! 找不到原件 {r['paper']}")
            continue
        out = os.path.join(a.assets, f"{tgt['id']}.png")
        if a.dry_run:
            print(f"  [dry] {r['id']} → {tgt['id']}  ({how})  box={[round(v) for v in r['figure_box']]}")
            fixed_ids.append(tgt["id"])
            applied += 1
            continue
        if crop(src, r["page"], r["figure_box"], a.dpi, out):
            tgt["figure_path"] = f"assets/{tgt['id']}.png"
            tgt["figure_level"] = "required" if re.search(r"如?图|图中", tgt.get("question", "")) else "auxiliary"
            tgt.pop("figure_pending", None)
            fixed_ids.append(tgt["id"])
            applied += 1
        else:
            nocrop += 1

    # 选项本身是图的题：把该题所有插图框的并集裁成 <id>_options.png。
    # 旧版的 options_image 是按官方那批的临时 id 命名的，和主数据集 id 错位，
    # 必须一并重做，否则会把 A 题选项图标成 B 题的。
    opt_done = 0
    opt_ids = []
    for r in off:
        boxes = r.get("figure_boxes") or []
        if len(boxes) < 2:
            continue
        hits, _ = lookup(r)
        if not hits:
            continue
        tgt = hits[0]
        if all(tgt.get(c) for c in "ABCD"):
            continue                       # 选项是文字，不需要 options 图
        ub = [min(b[0] for b in boxes), min(b[1] for b in boxes),
              max(b[2] for b in boxes), max(b[3] for b in boxes)]
        pdf = papers.get(r["paper"], {}).get("pdf")
        src = os.path.join(BASE, "raw_sources", pdf) if pdf else None
        if not src or not os.path.exists(src):
            continue
        out = os.path.join(a.assets, f"{tgt['id']}_options.png")
        if a.dry_run:
            print(f"  [dry] 选项图 {r['id']} → {tgt['id']}  并集 {[round(v) for v in ub]}")
            opt_done += 1
            continue
        if crop(src, r["page"], ub, a.dpi, out):
            tgt["options_image"] = f"assets/{tgt['id']}_options.png"
            opt_done += 1
            opt_ids.append(tgt["id"])

    # 重裁后仍无图的官网题：清掉旧引用，标为待补（旧图可能是错的，留着更糟）
    cleared = 0
    # 清图同样要能容忍新旧 OCR 的细微差异，否则会漏清（实测 phy-0033 的错图没被清掉）
    off_text = {norm(r["question"]): r for r in off}
    off_pool = {k: [v] for k, v in off_text.items()}
    off_key = {(r.get("paper", ""), str(r.get("orig_no"))): r for r in off}
    fixed_set = set(fixed_ids)
    opt_set = set(opt_ids)
    for tgt in main_rows:
        if not (tgt.get("src_file") or "").startswith("[官网]"):
            continue
        t = norm(tgt.get("question", ""))
        key = (tgt["src_file"].replace("[官网]", "", 1).strip(), str(tgt.get("orig_no")))
        if key not in off_key and t not in off_text:
            cand, _ = best_match(tgt.get("question", ""), off_pool)
            if not cand:
                continue
        if tgt.get("figure_path") and tgt["id"] not in fixed_set:
            tgt["figure_path"] = None
            tgt["figure_pending"] = True
            cleared += 1
        # options_image 是按官方那批的临时 id 裁的，id 会错位；这轮没重做的一律清掉
        if tgt.get("options_image") and tgt["id"] not in opt_set:
            tgt["options_image"] = None
            cleared += 1

    if not a.dry_run:
        with open(a.items, "w", encoding="utf-8") as fh:
            for r in main_rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\n重裁并绑定 {applied} 题；选项图 {opt_done} 题；裁图失败 {nocrop}；"
          f"文本匹配不到 {nomatch}；清掉旧错图 {cleared} 题")
    print(f"assets → {a.assets}")


if __name__ == "__main__":
    main()
