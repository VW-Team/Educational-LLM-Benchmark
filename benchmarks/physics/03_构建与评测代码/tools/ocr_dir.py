#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""对一个图片目录逐张 OCR，输出与 extract_lines.py 完全一致的「页面行」JSONL。

用于网页图片版试卷（一张图 = 一页）。图形检测与图内文字剔除复用 page_ocr.py。

用法：python ocr_dir.py <图片目录> <out.jsonl> [--pattern *.jpg] [--dpi 200]
"""

import argparse
import glob
import json
import os
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")

TOOLS = os.path.dirname(os.path.abspath(__file__))
VENV_PY = os.path.join(TOOLS, ".venv", "Scripts", "python.exe")
PAGE_OCR = os.path.join(TOOLS, "page_ocr.py")
LINE_TOL = 6.0


def cluster_lines(chars):
    chars = [c for c in chars if c["text"].strip()]
    chars.sort(key=lambda c: (c["top"], c["x0"]))
    lines = []
    for c in chars:
        if lines and abs(c["top"] - lines[-1][0]["top"]) <= LINE_TOL:
            lines[-1].append(c)
            continue
        lines.append([c])
    out = []
    for ln in lines:
        ln.sort(key=lambda c: c["x0"])
        out.append({
            "text": "".join(c["text"] for c in ln).strip(),
            "x0": round(min(c["x0"] for c in ln), 1),
            "x1": round(max(c["x1"] for c in ln), 1),
            "top": round(min(c["top"] for c in ln), 1),
            "bottom": round(max(c["bottom"] for c in ln), 1),
        })
    return [x for x in out if x["text"]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("imgdir")
    ap.add_argument("out")
    ap.add_argument("--pattern", default="*.jpg")
    ap.add_argument("--start", type=int, help="只处理第 N 张及之后（1 起）")
    ap.add_argument("--end", type=int, help="只处理到第 N 张")
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(a.imgdir, a.pattern)))
    if a.start:
        files = files[a.start - 1:]
    if a.end:
        files = files[: a.end - (a.start or 1) + 1]
    recs = []
    for idx, f in enumerate(files, 1):
        proc = subprocess.run([VENV_PY, PAGE_OCR, f],
                              capture_output=True, text=True, encoding="utf-8")
        if proc.returncode != 0:
            print(f"  跳过 {os.path.basename(f)}: {proc.stderr[-200:]}", file=sys.stderr)
            continue
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        chars = [{"text": i["text"], "x0": i["x0"], "x1": i["x1"],
                  "top": i["top"], "bottom": i["bottom"]}
                 for i in data["items"] if not i.get("in_figure")]
        recs.append({"page": idx, "source": os.path.basename(f), "unit": "px",
                     "lines": cluster_lines(chars), "figures": data["figures"]})
        head = recs[-1]["lines"][0]["text"][:40] if recs[-1]["lines"] else ""
        print(f"  [{idx:>3}] {os.path.basename(f)}  {head}")

    with open(a.out, "w", encoding="utf-8") as fh:
        for r in recs:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"pages={len(recs)} saved={a.out}")


if __name__ == "__main__":
    main()
