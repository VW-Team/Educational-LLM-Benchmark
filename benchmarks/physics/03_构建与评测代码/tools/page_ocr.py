#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""单页 OCR + 图形区域检测（在 tools/.venv 里运行，需要 rapidocr / cv2 / numpy）。

思路：
  1. RapidOCR 识别整页，拿到「文字 + 四角坐标」；
  2. 把识别到的文字框从二值化墨迹图上抹掉；
  3. 剩下的墨迹做连通域分析 —— 剩下的就是插图、电路图、坐标图这类图形；
  4. 合并邻近连通域，得到图形外接框。

这样两个问题一起解决：
  a) 图里的标注（如电路图中的 R0、S、甲乙）虽然被 OCR 认出来，但它的文字框落在图形框内，
     会被判定为「图内文字」而从题干里剔除；
  b) 图形框直接用来从原图上裁剪插图，存进 assets/。

用法：python page_ocr.py <page.png> [--scale 1.0]
输出：JSON 到 stdout，{"items": [...], "figures": [[x0,y0,x1,y1], ...]}
"""

import argparse
import json
import sys

import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

# 连通域面积阈值：200dpi A4 约 1654×2339，300 太小会把标点/噪声当图形
MIN_AREA = 400
MIN_SIDE = 10
MERGE_GAP = 18  # 同一插图的多个笔画离得近，合并半径
# 一个框内文字条数超过这个数，就判定为表格/边框而不是插图——
# 表格的边框也是墨迹，如果当成插图会把答案表里的文字一并删掉。
MAX_TEXT_IN_FIGURE = 4
# 判定「墨迹」的灰度阈值。不能取 200：福建各卷带「教育考试院」斜向水印，
# 水印灰度约 183–220，用 200 会让水印残留下来被当成插图（实测踩坑：
# 福建 2023 的 figure_box 出现 5×6pt 这种尺寸，裁出来就是水印笔画）。
# 取 150 可以把水印挡在外面，同时正文黑字（0–50）和真实插图都完整保留。
INK_THRESHOLD = 150


def ink_components(img: np.ndarray, items: list[dict]) -> list[list[int]]:
    """去掉文字后的剩余墨迹连通域（细粒度，用于判断“图内文字”）。"""
    h, w = img.shape
    ink = (img < INK_THRESHOLD).astype(np.uint8)

    # 抹掉文字区域（外扩一点，避免文字抗锯齿边缘残留）
    pad = 5
    for it in items:
        x0 = max(0, int(it["x0"]) - pad)
        x1 = min(w, int(it["x1"]) + pad)
        y0 = max(0, int(it["top"]) - pad)
        y1 = min(h, int(it["bottom"]) + pad)
        ink[y0:y1, x0:x1] = 0

    # 去掉页眉页脚与页面装饰边框
    ink[: int(h * 0.035), :] = 0
    ink[int(h * 0.965) :, :] = 0
    ink[:, : int(w * 0.05)] = 0
    ink[:, int(w * 0.95) :] = 0

    # 轻微膨胀，把断开的笔画连起来，再做连通域
    kernel = np.ones((3, 3), np.uint8)
    ink = cv2.dilate(ink, kernel, iterations=2)

    n, _, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    boxes = []
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area < MIN_AREA or bw < MIN_SIDE or bh < MIN_SIDE:
            continue
        boxes.append([int(x), int(y), int(x + bw), int(y + bh)])
    return boxes


def merge_boxes(boxes: list[list[int]]) -> list[list[int]]:
    """反复合并相交或距离小于 MERGE_GAP 的框，直到稳定。"""
    boxes = [list(b) for b in boxes]
    changed = True
    while changed:
        changed = False
        out: list[list[int]] = []
        for b in boxes:
            for o in out:
                if not (
                    b[2] < o[0] - MERGE_GAP
                    or b[0] > o[2] + MERGE_GAP
                    or b[3] < o[1] - MERGE_GAP
                    or b[1] > o[3] + MERGE_GAP
                ):
                    o[0] = min(o[0], b[0])
                    o[1] = min(o[1], b[1])
                    o[2] = max(o[2], b[2])
                    o[3] = max(o[3], b[3])
                    changed = True
                    break
            else:
                out.append(list(b))
        boxes = out
    return [b for b in boxes if (b[2] - b[0]) >= MIN_SIDE and (b[3] - b[1]) >= MIN_SIDE]


def inside(item: dict, box: list[int], ratio: float = 0.6) -> bool:
    """文字框有 ratio 以上的比例落在图形框内，就当作图内文字。"""
    x0 = max(item["x0"], box[0])
    x1 = min(item["x1"], box[2])
    y0 = max(item["top"], box[1])
    y1 = min(item["bottom"], box[3])
    if x1 <= x0 or y1 <= y0:
        return False
    inter = (x1 - x0) * (y1 - y0)
    whole = max(1.0, (item["x1"] - item["x0"]) * (item["bottom"] - item["top"]))
    return inter / whole >= ratio


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("png")
    a = ap.parse_args()

    engine = RapidOCR()
    res, _ = engine(a.png)
    items = []
    for box, txt, score in res or []:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        items.append({
            "text": str(txt),
            "x0": float(min(xs)), "x1": float(max(xs)),
            "top": float(min(ys)), "bottom": float(max(ys)),
            "score": float(score),
        })

    # cv2.imread 在 Windows 上读不了中文路径，改用 imdecode + fromfile
    img = cv2.imdecode(np.fromfile(a.png, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    blocks = ink_components(img, items)
    # 表格/方框 vs 插图：框内文字条数多的按表格处理，不算插图
    blocks = [b for b in blocks
              if sum(1 for it in items if inside(it, b)) <= MAX_TEXT_IN_FIGURE]
    figures = merge_boxes(blocks)
    # 判断“图内文字”用细粒度连通域：合并后的大框会把图形下方的选项文字一起框进去
    for it in items:
        it["in_figure"] = any(inside(it, b) for b in blocks)

    print(json.dumps({"items": items, "blocks": blocks, "figures": figures},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
