#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""从教辅 docx 里按题抽取插图，存到 assets/，并回填进候选题记录。

关联逻辑：docx 里每个图片都挂在某个段落上。解析题目时记下每题覆盖的段落区间，
落在该区间内的图片就属于这道题。这样比「按出现顺序硬配」可靠得多。

用法：python extract_docx_images.py <cand.jsonl> <assets_dir> <out.jsonl>
"""

import argparse
import json
import os
import re
import sys
import zipfile

sys.stdout.reconfigure(encoding="utf-8")

QNUM = re.compile(r"^\s*(\d{1,2})\s*[.．、]\s*(?=\S)", re.M)
ANS = re.compile(r"【答案】\s*([A-D])\s*(?=[【\n]|$)")
NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def blocks_with_paras(path):
    """返回 {题号: (起始段落序号, 结束段落序号)}，与 extract_docx 的切块口径一致。"""
    import docx
    d = docx.Document(path)
    texts, pidx = [], []
    for i, p in enumerate(d.paragraphs):
        t = p.text.strip()
        if t:
            texts.append(t)
            pidx.append(i)
    full = "\n".join(texts)
    # 段落序号 → 该段落在 full 里的起止
    spans, pos = [], 0
    for t, i in zip(texts, pidx):
        spans.append((pos, pos + len(t), i))
        pos += len(t) + 1
    out = []
    nums = list(QNUM.finditer(full))
    for m in ANS.finditer(full):
        starts = [q for q in nums if q.start() < m.start()]
        if not starts:
            continue
        q = starts[-1]
        cover = [i for s, e, i in spans if s >= q.start() and e <= m.start()]
        if cover:
            out.append((q.group(1), min(cover), max(cover)))
    return out


def image_map(path):
    """段落序号 → 该段落里的图片在 docx 包内的真实路径。"""
    import docx
    d = docx.Document(path)
    rels = d.part.rels
    out = []
    for i, p in enumerate(d.paragraphs):
        for node in p._p.iter():
            if not node.tag.endswith("}blip"):
                continue
            rid = node.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
            if not rid or rid not in rels:
                continue
            out.append((i, rels[rid].target_ref))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cand")
    ap.add_argument("assets")
    ap.add_argument("out")
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(a.cand, encoding="utf-8") if l.strip()]
    os.makedirs(a.assets, exist_ok=True)

    cache_blocks, cache_imgs = {}, {}
    zips = {}
    done = 0
    for r in rows:
        if r.get("kind") != "教辅" or not r.get("has_figure"):
            continue
        path = r.get("src_abs") or ""
        if not path or not os.path.exists(path):
            continue
        try:
            if path not in cache_blocks:
                cache_blocks[path] = {n: (s, e) for n, s, e in blocks_with_paras(path)}
                cache_imgs[path] = image_map(path)
                zips[path] = zipfile.ZipFile(path)
        except Exception:  # noqa: BLE001
            continue
        rng = cache_blocks[path].get(str(r["orig_no"]))
        if not rng:
            continue
        imgs = [t for i, t in cache_imgs[path] if rng[0] <= i <= rng[1]]
        if not imgs:
            continue
        first = imgs[0]
        try:
            data = zips[path].read("word/" + first.lstrip("/"))
        except KeyError:
            continue
        ext = os.path.splitext(first)[1] or ".png"
        fn = f"{r['id']}{ext}"
        with open(os.path.join(a.assets, fn), "wb") as fh:
            fh.write(data)
        r["figure_path"] = f"assets/{fn}"
        r["figure_level"] = "required"
        if len(imgs) > 1:
            r["figure_extra"] = len(imgs) - 1
        done += 1

    with open(a.out, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"抽出并关联题图 {done} 张 → {a.assets}")
    print(f"saved={a.out}")


if __name__ == "__main__":
    main()
