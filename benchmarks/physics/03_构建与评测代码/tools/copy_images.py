#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把选定题目的插图从 docx 里复制到 assets/，并回填 figure_path。

每道题的 `img_targets` 是 docx 包内的图片路径（抽取阶段已按段落区间精确绑定到题），
这里只负责落地第一张图。第一张通常是题干图；若题目另有选项图，记在 figure_extra。

用法：python copy_images.py <items.jsonl> [--assets ../assets]
"""

import argparse
import json
import os
import sys
import zipfile

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OK_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("items")
    ap.add_argument("--assets", default=os.path.join(BASE, "assets"))
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(a.items, encoding="utf-8") if l.strip()]
    os.makedirs(a.assets, exist_ok=True)
    zips, copied, skipped, missing_file = {}, 0, 0, 0
    for r in rows:
        if r.get("figure_path") or r.get("options_image"):
            continue                              # 官网来源的图已经裁好了
        targets = r.get("img_targets") or []
        src = r.get("src_abs") or ""
        if not targets or not os.path.exists(src):
            if targets:
                missing_file += 1
            skipped += 1
            continue
        if src not in zips:
            try:
                zips[src] = zipfile.ZipFile(src)
            except Exception:  # noqa: BLE001
                zips[src] = None
        z = zips[src]
        if z is None:
            skipped += 1
            continue
        # 不能直接取第一张：Word 里常夹着 4×4 的装饰点、项目符号之类的小对象，
        # 真正的插图往往是同题里最大的那张。按字节大小挑最大的可用图。
        best, best_size, best_ext = None, 0, ".png"
        for t in targets:
            e = os.path.splitext(t)[1].lower()
            if e not in OK_EXT:
                continue
            try:
                d = z.read("word/" + t.lstrip("/"))
            except KeyError:
                continue
            if len(d) > best_size:
                best, best_size, best_ext = d, len(d), e
        data, ext = best, best_ext
        if data is None:
            skipped += 1
            continue
        fn = f"{r['id']}{ext}"
        with open(os.path.join(a.assets, fn), "wb") as fh:
            fh.write(data)
        r["figure_path"] = f"assets/{fn}"
        if len(targets) > 1:
            r["figure_extra"] = len(targets) - 1
        copied += 1

    for z in zips.values():
        if z:
            z.close()
    with open(a.items, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"复制题图 {copied} 张；无图可复制 {skipped} 条；源文件缺失 {missing_file} 条")


if __name__ == "__main__":
    main()
