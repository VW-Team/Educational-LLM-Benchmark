#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""含公式题回对原件：把 has_formula 题的题干与源 docx 段落逐条比对（含 OMML 公式文本）。

背景：文本抽取（python-docx 的 p.text）拿不到 Word 公式（OMML），导致「密度=？kg/m³」这类
数值在中转时丢失。本脚本用 XML 遍历按文档顺序重建段落文本（w:t + m:t），再与数据集的题干
做数值比对，产出需要人工处理/可直接修复的清单。

用法：python formula_check.py [--out ../audit/公式题回对_20261013.csv]
产出列：item_id / 源文件 / 数据集题干 / 原件题干(含公式) / 数据集缺少的数值 / 数据多出的数值 / 状态
"""

import argparse
import csv
import json
import os
import re
import sys
from difflib import SequenceMatcher

from docx import Document
from docx.oxml.ns import qn

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COLLECTION = r"D:\edu_benchmark\人教版初中物理试卷合集"
STRIP = re.compile(r"[\s，。、；：？！“”‘’（）()\[\]【】,.．:;?!/\\|\-—_*#]+")
# 数：整数/小数 + 可选 ×10^n（含 ³ 之类上标与 ^3 写法）
NUM = re.compile(r"\d+(?:\.\d+)?(?:\s*[×x*]\s*10\s*(?:\^?\s*-?\d+|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+))?")


def norm(s):
    return STRIP.sub("", s or "")


def align_region(src, ds_q):
    """把原件段落对齐到「数据集题干在原件里的实际起点」，返回该点之后的原文。

    原件段落常带前缀（题号、【例题1】、第N节/第N章目录行），直接比数字会全是假阳性；
    用数据集题干前 18 个有效字符在原文里定位，从那里开始截取即可。
    """
    probe = norm(ds_q)[:18]
    if not probe:
        return re.sub(r"\s+", " ", src).strip()
    for i in range(len(src)):
        if norm(src[i:])[:18] == probe:
            return re.sub(r"\s+", " ", src[i:]).strip()
    return re.sub(r"\s+", " ", src).strip()


def find_block(paras, ds_q):
    """找与题干最匹配的段落，并把 ①②③④ 陈述等后续段落并进来（遇到选项/答案/下一题停）。"""
    nq = norm(ds_q)
    best_size, best_i = 0, -1
    for i, t in enumerate(paras):
        nt = norm(t)
        if not nt:
            continue
        m = SequenceMatcher(None, nt, nq).find_longest_match(0, len(nt), 0, len(nq))
        if m.size > best_size:
            best_size, best_i = m.size, i
    need = min(20, max(8, int(len(nq) * 0.6)))   # 短题干按覆盖 60% 放宽
    if best_i < 0 or best_size < need:
        return None, best_size
    return _make_block(paras, best_i), best_size, best_i


def _make_block(paras, best_i):
    block = [paras[best_i]]
    for j in range(best_i + 1, min(best_i + 8, len(paras))):
        t = paras[j]
        if (re.match(r"^\s*[A-D]\s*[.．、]", t) or "【答案】" in t
                or "【解析】" in t or re.match(r"^\s*\d{1,3}\s*[.．、]", t)):
            break
        block.append(t)
    return "\n".join(block)


def find_options(paras, best_i):
    """取题干块之后的选项段落（到 【答案】/【解析】/下一题号为止，最多 9 段）。"""
    out = []
    for j in range(best_i + 1, min(best_i + 10, len(paras))):
        t = paras[j]
        if "【答案】" in t or "【解析】" in t or re.match(r"^\s*\d{1,3}\s*[.．、]", t):
            break
        if re.search(r"[A-D]\s*[.．、]", t):
            out.append(t)
    return "\n".join(out)


def para_text_with_math(p):
    """按文档顺序拼接 w:t 与 m:t（公式文本）。"""
    out = []
    for node in p._p.iter():
        if node.tag in (qn("w:t"), qn("m:t")):
            out.append(node.text or "")
    return "".join(out)


def build_index():
    """返回合集里全部 docx 的绝对路径列表（同名文件跨套很多，不能只按文件名索引）。"""
    entries = []
    for dirpath, _dirs, files in os.walk(COLLECTION):
        for f in files:
            if f.lower().endswith(".docx"):
                entries.append(os.path.join(dirpath, f))
    return entries


def resolve_source(entries, src_file):
    """优先按 src_file 的完整后缀匹配（含文件夹），退化才按文件名。"""
    target = (src_file or "").replace("/", "\\").strip().lower()
    if target:
        for p in entries:
            if p.lower().endswith(target):
                return p
    base = os.path.basename(src_file or "").lower()
    hits = [p for p in entries if os.path.basename(p).lower() == base]
    return hits[0] if hits else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", default=os.path.join(BASE, "data", "physics_mcq.jsonl"))
    ap.add_argument("--out", default=os.path.join(BASE, "audit", "公式题回对_20261013.csv"))
    ap.add_argument("--limit", type=int, default=0, help="只查前 N 题（调试用）")
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(a.items, encoding="utf-8") if l.strip()]
    todo = [r for r in rows if r.get("has_formula")]
    if a.limit:
        todo = todo[:a.limit]
    print(f"has_formula 共 {sum(1 for r in rows if r.get('has_formula'))} 题，本次检查 {len(todo)} 题")
    index = build_index()
    print(f"教辅合集 docx 索引：{len(index)} 个文件（按 src_file 后缀解析）")

    out_rows = []
    stat = {"一致": 0, "有差异": 0, "题干未定位": 0, "源文件未找到": 0}
    for r in todo:
        src = r.get("src_file") or ""
        path = resolve_source(index, src)
        if not path:
            stat["源文件未找到"] += 1
            out_rows.append([r["id"], src, r.get("question", ""), "", "", "", "源文件未找到"])
            continue
        doc = Document(path)
        paras = [para_text_with_math(p) for p in doc.paragraphs]
        block, match_size, best_i = find_block(paras, r.get("question") or "")
        if block is None:
            stat["题干未定位"] += 1
            out_rows.append([r["id"], src, r.get("question", ""), "", "", "", "", "", "",
                             f"题干未定位（最长匹配 {match_size} 字）"])
            continue
        stem = align_region(block, r.get("question") or "")
        ds_nums = set(NUM.findall(r.get("question") or ""))
        src_nums = set(NUM.findall(stem))
        missing = sorted(src_nums - ds_nums)
        extra = sorted(ds_nums - src_nums)
        # 选项数值比对
        opt_src_text = find_options(paras, best_i)
        ds_opt_nums = set(NUM.findall(" ".join((r.get(c) or "") for c in "ABCD")))
        src_opt_nums = set(NUM.findall(opt_src_text))
        opt_missing = sorted(src_opt_nums - ds_opt_nums)
        opt_extra = sorted(ds_opt_nums - src_opt_nums)
        # 空值占位（OLE 公式静默丢失的征兆）
        hole = re.search(r"(?:分别[是为]|为|是|等于)\s*[、，]\s*的?", stem + "\n" + opt_src_text)
        note = ""
        if hole:
            note = "源文出现空值占位（疑 OLE 公式）：" + (stem + " " + opt_src_text)[max(0, hole.start() - 12):hole.end() + 12]
        problems = bool(missing or extra or opt_missing or opt_extra)
        base = "有差异" if problems else "一致"
        status = base + f"（匹配 {match_size} 字）"
        stat[base] += 1
        out_rows.append([r["id"], src, r.get("question", ""), stem,
                         " / ".join(missing), " / ".join(extra),
                         " / ".join(opt_missing), " / ".join(opt_extra), note, status])

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["item_id", "源文件", "数据集题干", "原件比对块(含公式)",
                    "题干缺的数值", "题干多的数值", "选项缺的数值", "选项多的数值", "备注", "状态"])
        w.writerows(out_rows)
    print("状态统计:", stat)
    print(f"报告 → {os.path.relpath(a.out, BASE)}")
    # 屏幕预览：读起来最要紧的「数据缺失」
    shown = 0
    for row in out_rows:
        if row[4]:
            print(f"  ! {row[0]}  缺: {row[4][:60]}  | 原件: {row[3][:70]}")
            shown += 1
            if shown >= 12:
                break


if __name__ == "__main__":
    main()
