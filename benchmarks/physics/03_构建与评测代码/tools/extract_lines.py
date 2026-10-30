#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把试卷原件转成统一的「页面行」结构，供切题脚本消费。

输出（JSONL，一行一页）：
  {"page":1,"source":"...","unit":"pt",
   "lines":[{"text":"...","x0":..,"x1":..,"top":..,"bottom":..}, ...],
   "figures":[[x0,top,x1,bottom], ...]}

两条路径，输出结构完全一致：
  text —— 文本层 PDF。不能直接 extract_text()：这类 PDF 的字符流是乱序的，且上下标
          （R0、W1）会被排成单独一行。这里取字符级坐标，按 y 聚类成行、行内按 x 排序
          拼接；同时剔除落在图形外接框内的字符（电路图里的 R0、S 等标注），避免混进题干。
  ocr  —— 扫描件 / 图片。poppler 渲染成 PNG，page_ocr.py 做识别 + 图形检测，
          图内文字同样剔除。

用法：
  python extract_lines.py text <pdf> <out.jsonl> [--pages 1-4]
  python extract_lines.py ocr  <pdf> <out.jsonl> [--pages 1-4] [--dpi 200]
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")

TOOLS = os.path.dirname(os.path.abspath(__file__))
POPPLER = r"C:\Users\12522\.cache\codex-runtimes\codex-primary-runtime\dependencies\native\poppler\Library\bin"
VENV_PY = os.path.join(TOOLS, ".venv", "Scripts", "python.exe")
PAGE_OCR = os.path.join(TOOLS, "page_ocr.py")

LINE_TOL = 6.0      # 一行内的基线容差（pt），行距通常 13–14pt
FIG_PAD = 2.0       # 图形框外扩，避免边缘字符漏网
# 一个图形框内的字符数超过这个数，判定为表格/方框而非插图（表格里是正文，不能删）
MAX_CHARS_IN_FIGURE = 20

# 图形周围的独立标注/题注行，不属于题干
CAPTION_RE = re.compile(r"^第\s*\d+\s*题?图$|^图\s*\d+$|^[（(]?[甲乙丙丁][）)]?$")
# 整行由题注拼成，如「第3题图第4题图第5题图」
CAPTION_ONLY_RE = re.compile(r"^(?:第\s*\d+\s*题?图|图\s*\d+)+$")
# 带编号的图注，如「图1」「第3题图」。**不能丢**——它是把插图绑定到题目的唯一可靠依据，
# 早先当成页眉页脚删掉了，结果只能靠「最近的上一题」猜，出现了把「篆字煮」配给
# 「安全用电」这种错配。现在保留下来并打上 cap 标记，切题时按图号精确对应。
FIGNUM_RE = re.compile(r"^(?:第\s*(\d+)\s*题图|图\s*(\d+))$")
# 行尾挂着的题注，如「D．像是虚像第5题图」
CAPTION_TAIL_RE = re.compile(r"第\s*\d+\s*题图\s*$")
# OCR 把图形里的刻度/影线读成一串重复字符，如「77777777777777」
REPEAT_RE = re.compile(r"(.)\1{3,}")
LABEL_CHARS = set("甲乙丙丁ABCDabcd0123456789 　、,，.．")
# 页眉页脚：如「物理试题 第1页（共4页）」「· 37 ·」
FOOTER_RE = re.compile(r"(试题|试卷|物理)\s*第\s*\d+\s*页|共\s*\d+\s*页|^[·•\s]*\d{1,3}[·•\s]*$")


def drop_page_furniture(lines):
    """去掉页眉页脚与装饰性行——它们会被误并进最后一道题的选项。"""
    out = []
    for ln in lines:
        t = ln["text"].strip()
        if FOOTER_RE.search(t) or REPEAT_RE.search(t):
            continue
        m = FIGNUM_RE.match(t)
        if m:
            out.append({**ln, "cap": f"图{m.group(1) or m.group(2)}"})
            continue
        if CAPTION_ONLY_RE.match(t):
            continue
        t2 = CAPTION_TAIL_RE.sub("", t).strip()
        if not t2:
            continue
        out.append({**ln, "text": t2})
    return out


def drop_figure_labels(lines, figures):
    """去掉图形周围的题注与分图标注（如「第4题图」「甲乙丙丁」）。

    这些是排版在插图里的独立文字对象，位置通常紧贴或略低于图形外接框，
    容易被误当成题干内容。
    """
    kept = []
    for ln in lines:
        t = ln["text"].strip()
        if CAPTION_RE.match(t):
            continue
        near = any(
            f[1] - 30 <= ln["top"] <= f[3] + 30 and ln["x1"] > f[0] - 20 and ln["x0"] < f[2] + 20
            for f in figures
        )
        if near and len(t) <= 8 and set(t) <= LABEL_CHARS:
            continue
        kept.append(ln)
    return kept


def parse_pages(spec, total):
    if not spec:
        return list(range(1, total + 1))
    out = []
    for part in spec.split(","):
        if "-" in part:
            a, b = part.split("-")
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return [p for p in out if 1 <= p <= total]


def in_box(cx, cy, box):
    return (box[0] - FIG_PAD <= cx <= box[2] + FIG_PAD
            and box[1] - FIG_PAD <= cy <= box[3] + FIG_PAD)


def cluster_lines(chars):
    """按 y 聚类成行，行内按 x 排序拼接；上下标因此会被并回同一行。"""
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


def merge_boxes(boxes, gap=12.0):
    boxes = [list(b) for b in boxes]
    changed = True
    while changed:
        changed = False
        out = []
        for b in boxes:
            for o in out:
                if not (b[2] < o[0] - gap or b[0] > o[2] + gap
                        or b[3] < o[1] - gap or b[1] > o[3] + gap):
                    o[0], o[1] = min(o[0], b[0]), min(o[1], b[1])
                    o[2], o[3] = max(o[2], b[2]), max(o[3], b[3])
                    changed = True
                    break
            else:
                out.append(list(b))
        boxes = out
    return [[round(v, 1) for v in b] for b in boxes]


def graphic_boxes(pg):
    """返回细粒度图形元素框（用于遮罩图内文字，避免误伤紧邻的选项文字）。"""
    boxes = []
    for coll in (pg.images, pg.curves, pg.lines, pg.rects):
        for g in coll:
            w = g["x1"] - g["x0"]
            h = g["bottom"] - g["top"]
            if w >= 8 and h >= 8:  # 滤掉下划线一类的细长元素
                boxes.append([g["x0"], g["top"], g["x1"], g["bottom"]])
    return boxes


def extract_text_pdf(pdf_path, pages, source):
    import pdfplumber

    out = []
    with pdfplumber.open(pdf_path) as pdf:
        for pno in pages:
            pg = pdf.pages[pno - 1]
            fine = graphic_boxes(pg)
            figs = merge_boxes(fine)          # 合并后的大框只用于裁图

            centers = [((c["x0"] + c["x1"]) / 2, (c["top"] + c["bottom"]) / 2)
                       for c in pg.chars]

            def chars_in(box):
                return sum(1 for cx, cy in centers if in_box(cx, cy, box))

            # 表格边框也是图形；若框内塞满正文，说明这是表格，不是插图
            figs = [b for b in figs if chars_in(b) <= MAX_CHARS_IN_FIGURE]
            # 单元格边框：框内字符数少才算“图内标注”，否则是表格线，不能用来遮罩文字
            mask_boxes = [b for b in fine if chars_in(b) <= 4]

            kept = []
            for c, (cx, cy) in zip(pg.chars, centers):
                if any(in_box(cx, cy, b) for b in mask_boxes):
                    continue
                kept.append(c)
            lines = drop_page_furniture(drop_figure_labels(cluster_lines(kept), figs))
            out.append({"page": pno, "source": source, "unit": "pt",
                        "lines": lines,
                        "figures": figs})
    return out


def extract_ocr_pdf(pdf_path, pages, source, dpi):
    out = []
    scale = 72.0 / dpi  # OCR 坐标是像素，换算回 pt 便于统一阅读
    with tempfile.TemporaryDirectory() as tmp:
        for pno in pages:
            prefix = os.path.join(tmp, f"p{pno:04d}")
            subprocess.run(
                [os.path.join(POPPLER, "pdftoppm.exe"), "-r", str(dpi), "-png",
                 "-f", str(pno), "-l", str(pno), pdf_path, prefix],
                check=True, capture_output=True,
            )
            pngs = [os.path.join(tmp, f) for f in os.listdir(tmp)
                    if f.startswith(f"p{pno:04d}-")]
            if not pngs:
                raise RuntimeError(f"page {pno} render failed")
            proc = subprocess.run([VENV_PY, PAGE_OCR, pngs[0]],
                                  capture_output=True, text=True, encoding="utf-8")
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr[-800:])
            data = json.loads(proc.stdout.strip().splitlines()[-1])

            chars = [{"text": i["text"], "x0": i["x0"], "x1": i["x1"],
                      "top": i["top"], "bottom": i["bottom"]}
                     for i in data["items"] if not i.get("in_figure")]
            lines = cluster_lines(chars)
            for ln in lines:
                for k in ("x0", "x1", "top", "bottom"):
                    ln[k] = round(ln[k] * scale, 1)
            figs = [[round(v * scale, 1) for v in b] for b in data["figures"]]
            lines = drop_page_furniture(drop_figure_labels(lines, figs))
            out.append({"page": pno, "source": source, "unit": "pt",
                        "dpi": dpi, "lines": lines, "figures": figs})
            print(f"  page {pno}: {len(lines)} lines, {len(figs)} figures", file=sys.stderr)
    return out


def count_pages(pdf, mode):
    if mode == "text":
        import pdfplumber
        with pdfplumber.open(pdf) as p:
            return len(p.pages)
    from pypdf import PdfReader
    return len(PdfReader(pdf).pages)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["text", "ocr"])
    ap.add_argument("pdf")
    ap.add_argument("out")
    ap.add_argument("--pages")
    ap.add_argument("--dpi", type=int, default=200)
    a = ap.parse_args()

    source = os.path.splitext(os.path.basename(a.pdf))[0]
    pages = parse_pages(a.pages, count_pages(a.pdf, a.mode))
    if a.mode == "text":
        recs = extract_text_pdf(a.pdf, pages, source)
    else:
        recs = extract_ocr_pdf(a.pdf, pages, source, a.dpi)

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        for r in recs:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"pages={len(recs)} lines={sum(len(r['lines']) for r in recs)} "
          f"figures={sum(len(r['figures']) for r in recs)} saved={a.out}")


if __name__ == "__main__":
    main()
