#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""按题号回查教辅 docx 的「题干 → 选项 → 图 → 答案」段落布局，判断配图归属。

用途：目视复核时发现某题的图与题干不搭（如湖景照配「信息」题），
用它把原 docx 的相关段落打出来，看那张图是题干自带的，还是解析区/邻题的。

用法：python inspect_docx_binding.py phy-1053 phy-0222 phy-0250
"""

import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COLLECTION = r"D:\edu_benchmark\人教版初中物理试卷合集"
STRIP = re.compile(r"[\s，。、；：？！“”‘’（）()\[\]【】,.．:;?!/\\|\-—_*#]+")


def norm(s):
    return STRIP.sub("", s or "")


def keys_of(q):
    """题干去掉开头的（年份·地区·题型）标注后，取几个长度的定位键。"""
    n = norm(q)
    n = re.sub(r"^（?20\d\d[^）]{0,24}）?", "", n)
    return [n[:14], n[:10], n[:8]]


def resolve_source(rel):
    """src_file 是相对各自批次根目录的，直接按文件名在合集里找。"""
    want = os.path.basename(rel)
    hits = []
    for dirpath, _dirs, files in os.walk(COLLECTION):
        for f in files:
            if f == want:
                hits.append(os.path.join(dirpath, f))
    return hits


def main():
    import docx
    ids = sys.argv[1:]
    rows = {r["id"]: r for r in (json.loads(l) for l in
                                 open(os.path.join(BASE, "data", "physics_mcq.jsonl"),
                                      encoding="utf-8") if l.strip())}
    for iid in ids:
        r = rows.get(iid)
        print("=" * 30, iid)
        if not r:
            print("  数据里没有这个 id")
            continue
        print("  来源:", r["src_file"][-70:])
        hits = resolve_source(r["src_file"])
        path = hits[0] if hits else os.path.join(COLLECTION, r["src_file"])
        if len(hits) > 1:
            print("  同名文件 %d 个，取第一个" % len(hits))
        print("  原文存在:", os.path.exists(path))
        if not os.path.exists(path):
            continue
        d = docx.Document(path)
        paras = list(d.paragraphs)
        img_paras = set()
        for i, p in enumerate(paras):
            for node in p._p.iter():
                if node.tag.endswith("}blip"):
                    img_paras.add(i)
        hit = None
        for key in keys_of(r.get("question") or ""):
            if not key:
                continue
            hit = next((i for i, p in enumerate(paras) if key in norm(p.text)), None)
            if hit is not None:
                print("  命中键:", key)
                break
        if hit is None:
            print("  未定位到题干段落")
            continue
        print("  题干段 %d，展示前后 12 段：" % hit)
        for i in range(max(0, hit - 2), min(len(paras), hit + 13)):
            t = paras[i].text.strip().replace("\n", " ")
            mark = " [IMG]" if i in img_paras else ""
            print("   %4d%s  %s" % (i, mark, (t[:76] + ("…" if len(t) > 76 else "")) or "(空)"))
        try:
            from extract_docx_images import blocks_with_paras
            for no, a, b in blocks_with_paras(path):
                if a <= hit <= b:
                    inside = sorted(x for x in img_paras if a <= x <= b)
                    print("  题目块（以【答案】为锚点）: 题号 %s, 段落 %d–%d, 块内图段: %s"
                          % (no, a, b, inside))
                    break
        except Exception as e:  # noqa: BLE001
            print("  板块定位失败:", e)


if __name__ == "__main__":
    main()
