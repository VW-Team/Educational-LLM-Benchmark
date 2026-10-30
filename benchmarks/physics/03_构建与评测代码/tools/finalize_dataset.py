#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""定稿：判图像依赖等级、编最终 id、写主文件与兼容 CSV、打印体检报告。

图像依赖等级按「题干是否真的提到图」+「是否真的拿到了图」两个条件判定，
不能只看文件里有没有图片对象——Word 文档里常夹带公式或装饰用的 wmf 对象。

  required  ：题干提到图，且拿到了图  → 必须看图才能答
  auxiliary ：拿到了图但题干没提图    → 图是辅助信息
  none      ：没有图                  → 纯文本可答

用法：python finalize_dataset.py <cand.jsonl> <out.jsonl>
"""

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")

FIG_REF = re.compile(r"如?图|图中|图示|下图|上图|图\s*\d+|[（(]图")
MIN_W, MIN_H = 40, 30      # 小于这个尺寸的多半是装饰点/项目符号，不是插图


def image_size(base, rel):
    try:
        from PIL import Image
        with Image.open(os.path.join(base, rel.replace("/", os.sep))) as im:
            return im.size
    except Exception:  # noqa: BLE001
        return None


def level_of(r) -> str:
    has_img = bool(r.get("figure_path") or r.get("options_image"))
    ref = bool(FIG_REF.search(r.get("question", "")))
    if has_img and ref:
        return "required"
    if has_img:
        return "auxiliary"
    return "none"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cand")
    ap.add_argument("out")
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(a.cand, encoding="utf-8") if l.strip()]
    base = os.path.dirname(os.path.dirname(os.path.abspath(a.out)))
    demoted, pending = 0, 0
    for i, r in enumerate(rows, 1):
        r["id"] = f"phy-{i:04d}"
        r["subject"] = "physics"
        r["figure_level"] = level_of(r)
        # 过小的「图」是装饰对象，不算插图；必需图缺失的单独记一笔待补
        fp = r.get("figure_path")
        if fp:
            size = image_size(base, fp)
            if size and (size[0] < MIN_W or size[1] < MIN_H):
                if r["figure_level"] == "required":
                    r["figure_pending"] = True
                    r["figure_level"] = "required"
                    pending += 1
                else:
                    r["figure_level"] = "none"
                    demoted += 1
                if r["figure_level"] == "none":
                    r["figure_path"] = None
        r.setdefault("domain", "")
        r.setdefault("topic", "")
        r.setdefault("knowledge_points", [])
        r.setdefault("cognitive", "")
        r.pop("img_targets", None)        # 过程字段，不进交付文件
        r.pop("src_abs", None)

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(os.path.splitext(a.out)[0] + ".csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "question", "A", "B", "C", "D", "answer", "explanation"])
        for r in rows:
            w.writerow([r["id"], r["question"], r.get("A", ""), r.get("B", ""),
                        r.get("C", ""), r.get("D", ""), r.get("answer", ""),
                        r.get("explanation", "")])

    base = os.path.dirname(os.path.dirname(os.path.abspath(a.out)))
    dangling = [r["id"] for r in rows for k in ("figure_path", "options_image")
                if r.get(k) and not os.path.exists(os.path.join(base, r[k].replace("/", os.sep)))]
    print(f"写入 {len(rows)} 题 → {a.out}")
    print("  来源 :", dict(Counter(r.get("kind") for r in rows)))
    print("  图像 :", dict(Counter(r["figure_level"] for r in rows)))
    print("  答案 :", dict(Counter(r.get("answer") for r in rows)))
    print(f"  带图题 {sum(1 for r in rows if r['figure_level'] != 'none')} 题"
          f"（其中选项为插图 {sum(1 for r in rows if r.get('options_image'))} 题）")
    print(f"  装饰性小图降级为无图 {demoted} 条；必需图缺失待补 {pending} 条")
    print(f"  失效图片引用 {len(dangling)} 条")


if __name__ == "__main__":
    main()
