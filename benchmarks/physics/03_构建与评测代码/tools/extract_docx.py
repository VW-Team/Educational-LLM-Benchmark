#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""从本地教辅 docx（解析版）里解析单选题：题干 + A/B/C/D + 答案 + 题图。

关键设计：**用「【答案】」当锚点回溯定位题目**，而不是顺着题号往下切。
因为卷首的「考生注意 1. 2. 3.」在文本上跟题号一模一样，顺切会把整段卷首
并进第 1 题（实测踩过）。以答案为锚点则每题都被「上一题的解析」和
「本题的答案」夹住，边界天然正确。

只做机械抽取，不改写任何文字。判定为单选题的条件：
  · 【答案】恰好是一个字母（多字母=多选，空=填空，都跳过）
  · 题块里 A/B/C/D 四个选项标记齐全且都非空

题图关联：docx 里每个图片挂在某个段落上。解析时记录每题覆盖的段落区间，
落在区间内的图片就是这道题的插图——比「文件里有图就算有图」精确得多，
也能真实区分「这题确实有图」和「这题只是嘴上说了如图」。

用法：python extract_docx.py <docx或目录> <out.jsonl> [--limit N] [--copy-images <assets目录>]
"""

import argparse
import bisect
import json
import os
import re
import sys
import zipfile

sys.stdout.reconfigure(encoding="utf-8")

QNUM = re.compile(r"^\s*(\d{1,2})\s*[.．、]\s*(?=\S)", re.M)
OPT = re.compile(r"(?:(?<=\n)|(?<=\s)|^)([ABCD])\s*[.．、:：]\s*")
ANS = re.compile(r"【答案】\s*([A-D]{0,4})")
FIG = re.compile(r"如?图|图中|图示|下图|上图|图\s*\d+|[（(]图")
FORMULA = re.compile(r"[=≈×÷²³√]|\d\s*(kg|g|cm|mm|m/s|N|J|W|V|A|Ω|℃)")
HEADER = re.compile(r"注意事项|考生注意|答题卡|本场考试|试卷共|满分|考试时间")
# 教辅讲义/解析里，题干前面常粘着多种非题目文本：
#   ① 讲义标题 + 知识点讲解 + 【例题N】【典例N】【变式训练N】
#   ② 上一题的【答案】/【解析】/故答案为/故选X + 下一题
#   ③ 裸例号，如「例1．」
# 以「【答案】」为锚点回溯时会把它们一起并进题干，这里统一切掉。
# 实测全池 8763 道题里有 382 道被这样污染过，另有典例/变式训练/裸例号等漏网格式。
NOTE = re.compile(r"【\s*(?:例题|典例|针对练习|变式(?:训练)?|练习|例)"
                  r"\s*\d*(?:\s*[-－]\s*\d+)?\s*】")
PLAIN_NOTE = re.compile(r"(?:^|\n)\s*(?:例|例题|典例|变式)\s*\d+\s*[、.．]")
SOL_TAIL = re.compile(r"【解答】|【解析】|故答案为[：:]?|故选[：:]?\s*[A-D]?")
ANS_LINE = re.compile(r"【答案】[^\n]*")
Q_CUE = re.compile(r"（\s*）|\(\s*\)|下列|正确的是|错误的是|不正确的|求|多少|"
                   r"是$|为$|的是|？|\?|说法|判断|计算|作图")


def looks_like_question(text: str) -> bool:
    """题干（可能多行）是否像一道真正的设问。

    物理选择题的设问常在首行（末尾带「（ ）」），①②③④判断句在后续行，
    所以不能只看最后一行；但纯讲义/解析碎片首行和末行都不含设问特征，会被拦下。
    """
    lines = [ln.strip() for ln in (text or "").split("\n") if ln.strip()]
    if not lines:
        return False
    if Q_CUE.search(lines[0]) or Q_CUE.search(lines[-1]):
        return True
    return len(lines) >= 3 and bool(Q_CUE.search("\n".join(lines[:2])))


def strip_lecture(stem: str) -> str:
    """切掉题干前面粘着的讲义讲解 / 上一题解析，保留真正的题目。"""
    # ① 上一题的答案之后若还有一道完整设问（填空 + 解析 + 选择题连排）
    hits = list(ANS_LINE.finditer(stem))
    if hits:
        tail = stem[hits[-1].end():].strip()
        if len(tail) >= 8 and looks_like_question(tail):
            stem = tail
    # ② 讲义里的【例题N】【典例N】【变式训练N】/ 裸「例1．」
    hits = list(NOTE.finditer(stem)) + list(PLAIN_NOTE.finditer(stem))
    if hits:
        end = max(h.end() for h in hits)
        tail = stem[end:].strip()
        if len(tail) >= 6 and looks_like_question(tail):
            stem = tail
    # ③ 上一题的解析（【解答】【解析】/故答案为/故选X）
    hits = list(SOL_TAIL.finditer(stem))
    if hits:
        tail = stem[hits[-1].end():].strip()
        if len(tail) >= 8 and looks_like_question(tail):
            stem = tail
    return stem.strip()


def option_marks(seg: str):
    """在题块里找一组完整的 A→B→C→D 选项标记。

    讲义/解析里会混入单独的 A、B 字符（例如「线段OA」「A．AB段…」），
    只看第一个 A/B/C/D 会把题干截错。这里枚举完整的 A→B→C→D 序列，
    优先选「行首标记最多」的一组，同分时选整体跨度最小的一组。
    """
    marks = []
    for m in OPT.finditer(seg):
        line_start = m.start() == 0 or seg[m.start() - 1] == "\n"
        marks.append((m.start(), m.group(1), m.end(), line_start))
    by = {ch: [m for m in marks if m[1] == ch] for ch in "ABCD"}
    pos = {ch: [m[0] for m in by[ch]] for ch in "ABCD"}
    best, best_score = None, None
    for a in by["A"]:
        # 每个 A 只看紧随其后的少数 B/C/D：真正的选项标记是相邻的，
        # 全枚举会在「讲义+大量例题」的长题块里退化成 O(n^4)。
        bi = bisect.bisect_right(pos["B"], a[0])
        for b in by["B"][bi:bi + 3]:
            ci = bisect.bisect_right(pos["C"], b[0])
            for c in by["C"][ci:ci + 3]:
                di = bisect.bisect_right(pos["D"], c[0])
                for d in by["D"][di:di + 3]:
                    seq = [a, b, c, d]
                    gaps = [seq[j + 1][0] - seq[j][2] for j in range(3)]
                    gaps.append(len(seg) - d[2])
                    if any(g <= 0 or g > 400 for g in gaps):
                        continue
                    span = d[0] - a[0]
                    line_starts = sum(1 for m in seq if m[3])
                    score = (line_starts, -span)
                    if best_score is None or score > best_score:
                        best_score, best = score, seq
    return best


NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def para_items(path):
    """返回 [(段落序号, 文本, [图片在包内路径, ...])]，段落与表格单元格统一编号。"""
    import docx
    d = docx.Document(path)
    rels = d.part.rels
    out, idx = [], 0
    for p in d.paragraphs:
        imgs = []
        for node in p._p.iter():
            if node.tag.endswith("}blip"):
                rid = node.get(NS + "embed")
                if rid and rid in rels:
                    imgs.append(rels[rid].target_ref)
        t = p.text.strip()
        if t or imgs:
            out.append((idx, t, imgs))
        idx += 1
    for tb in d.tables:                      # 有的卷子把选项放进表格
        for row in tb.rows:
            for cell in row.cells:
                t = cell.text.strip()
                if t:
                    out.append((idx, re.sub(r"\s*\n\s*", " ", t), []))
                    idx += 1
    return out


def has_image(path) -> bool:
    try:
        with zipfile.ZipFile(path) as z:
            return any(n.startswith("word/media/") for n in z.namelist())
    except Exception:  # noqa: BLE001
        return False


def parse(path):
    items = para_items(path)
    full = "\n".join(t for _, t, _ in items if t)
    # 文本位置 → 段落序号
    pos2idx, pos = [], 0
    for idx, t, _ in items:
        if not t:
            continue
        pos2idx.append((pos, pos + len(t), idx))
        pos += len(t) + 1
    out = []
    nums = list(QNUM.finditer(full))
    for m in ANS.finditer(full):
        letter = m.group(1).strip()
        if len(letter) != 1:
            continue                                    # 多选 / 填空 / 无答案
        starts = [q for q in nums if q.start() < m.start()]
        if not starts:
            continue
        q = starts[-1]
        seg = full[q.start():m.start()]
        seq = option_marks(seg)
        if not seq:
            continue                                    # 选项不齐（图片选项走另一条路）
        stem = strip_lecture(QNUM.sub("", seg[: seq[0][0]], count=1).strip())
        opts = {}
        for i, (pos, ch, end, _line_start) in enumerate(seq):
            stop = seq[i + 1][0] if i + 1 < len(seq) else len(seg)
            opts[ch] = seg[end:stop].strip()
        if not all(opts.get(c) for c in "ABCD"):
            continue
        if not stem or len(stem) > 300 or HEADER.search(stem):
            continue
        # 兜底校验：题干必须像一道真正的设问，而不是讲义/解析碎片。
        # 首行或末行含设问特征即可；①②③④型多行题由首行判定，避免只看末行误杀。
        if re.search(r"（解析版）|（原卷版）|\(解析版\)", stem):
            continue
        if not looks_like_question(stem):
            continue
        # 本题覆盖的段落区间 → 落在里面的图片
        seg_end = m.start()
        covered = [idx for s, e, idx in pos2idx if s >= q.start() and e <= seg_end]
        imgs = []
        if covered:
            lo, hi = min(covered), max(covered)
            for idx, _t, im in items:
                if lo <= idx <= hi:
                    imgs.extend(im)
        out.append({
            "orig_no": q.group(1),
            "question": stem,
            "A": opts["A"], "B": opts["B"], "C": opts["C"], "D": opts["D"],
            "answer": letter,
            "has_figure": bool(imgs) or bool(FIG.search(stem)),
            "figure_missing": bool(FIG.search(stem)) and not imgs,
            "n_images": len(imgs),
            "img_targets": imgs,        # docx 包内路径，选定后由 copy 步骤落地
            "has_formula": bool(FORMULA.search(stem)),
        })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", default="解析版", help="只处理文件名含该串的 docx")
    a = ap.parse_args()

    if os.path.isdir(a.src):
        files = []
        for dp, _, fn in os.walk(a.src):
            for f in fn:
                if f.lower().endswith(".docx") and a.only in f:
                    files.append(os.path.join(dp, f))
        files.sort()
    else:
        files = [a.src]
    if a.limit:
        files = files[: a.limit]

    rows, fail, copied = [], 0, 0
    for i, f in enumerate(files, 1):
        try:
            qs = parse(f)
        except Exception as exc:  # noqa: BLE001
            fail += 1
            print(f"  ! {os.path.basename(f)[:56]}: {exc}", file=sys.stderr)
            continue
        rel = os.path.relpath(f, a.src) if os.path.isdir(a.src) else os.path.basename(f)
        for q in qs:
            q["src_file"] = rel
            q["src_abs"] = f          # 抽图时要用绝对路径回原文件
            rows.append(q)
        if i % 30 == 0:
            print(f"  ... {i}/{len(files)} 份，累计 {len(rows)} 题", file=sys.stderr)

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"文件 {len(files)} 份（失败 {fail}）→ 单选 {len(rows)} 题  saved={a.out}")


if __name__ == "__main__":
    main()
