#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把「页面行」切成一道一道的选择题。

输入：extract_lines.py 产出的 JSONL
输出：候选题目 JSONL，每题一条：
  {"orig_no":"4","question":"...","A":"...","B":"...","C":"...","D":"...",
   "page":1,"has_figure":true,"figure_level":"required","figure_box":[...],"flags":[...]}

只做机械切分，不做任何改写：题干与选项原文照录，切不动的地方打 flag 交人工。

用法：
  python split_questions.py <lines.jsonl> <out.jsonl> [--section 选择题]
"""

import argparse
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")

# 题号：1． / 1. / 12、 等。不能靠「后面不跟数字」来排除小数点——
# 题干里紧跟年份的情况很常见（如「6．2022年4月16日…」），
# 真正的防误切靠 group_questions 里的「题号必须递增」约束。
NUM_RE = re.compile(r"^(\d{1,2})\s*[．.、]\s*(?=\S)")
# 选项标记：A． / A. / A、
OPT_RE = re.compile(r"([ABCD])\s*[．.、]\s*")
# 小节标题
SEC_RE = re.compile(r"^[一二三四五六七八九十]+\s*[、.]\s*(.+)$")
FIG_REF_RE = re.compile(r"如?图|图中|图示|下图|上图|[（(]图")
# 行尾的页码标记，如「·39.」「…12」
TAIL_PAGE_RE = re.compile(r"[·•]\s*\d{1,3}\s*[.．]?$")
# 行尾孤立的单个拉丁字母，多半是图里的标注被 OCR 粘上来
TAIL_LETTER_RE = re.compile(r"[A-Za-z]$")


def load_lines(path):
    recs = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            recs.append(json.loads(line))
    return recs


def flatten(recs):
    """按页序铺平成 (page, line) 列表，并保留图形框信息。"""
    out = []
    for r in recs:
        for ln in r["lines"]:
            out.append({**ln, "page": r["page"], "figures": r["figures"]})
    return out


def page_filter(spec):
    """把 "1-8,10" 解析成页码集合；不传则不过滤。"""
    if not spec:
        return None
    keep = set()
    for part in spec.split(","):
        if "-" in part:
            a, b = part.split("-")
            keep.update(range(int(a), int(b) + 1))
        else:
            keep.add(int(part))
    return keep


def find_section(flat, keyword):
    start = None
    for i, ln in enumerate(flat):
        m = SEC_RE.match(ln["text"])
        if m and keyword in m.group(1):
            start = i
            break
    if start is None:
        # 有些来源的第一页缺失（如网页图片集漏了一张），没有「一、选择题」标题。
        # 这时退化为「从第一个题号开始，到下一个大题标题为止」。
        for i, ln in enumerate(flat):
            if NUM_RE.match(ln["text"]):
                start = i
                break
        if start is None:
            return None, None
    end = len(flat)
    for j in range(start + 1, len(flat)):
        if SEC_RE.match(flat[j]["text"]):
            end = j
            break
    return start, end


def group_questions(flat, start, end):
    """按题号顺序把行切成题块。题号必须递增，避免误切。"""
    blocks, cur, expect = [], None, None
    for ln in flat[start:end]:
        m = NUM_RE.match(ln["text"])
        num = int(m.group(1)) if m else None
        if num is not None and (expect is None or num == expect or num == expect + 1):
            if cur:
                blocks.append(cur)
            cur = {"orig_no": str(num), "lines": [ln]}
            expect = num + 1
        elif cur:
            cur["lines"].append(ln)
    if cur:
        blocks.append(cur)
    return blocks


def split_options(text):
    """返回 (题干, {A..D}) 与切分告警。"""
    flags = []
    marks = [(m.start(), m.group(1), m.end()) for m in OPT_RE.finditer(text)]
    # 取每个字母第一次出现的位置，再按位置排序。
    # 不能要求 A,B,C,D 严格先后：排版里「D」跑到「C」前面很常见
    # （如「A.微米 B.毫米 D.分米 C.厘米」），严格匹配会直接判失败。
    first: dict[str, tuple[int, str, int]] = {}
    for pos, letter, end in marks:
        first.setdefault(letter, (pos, letter, end))
    seq = sorted(first.values(), key=lambda x: x[0])
    if len(seq) < 2:
        has_fig = bool(FIG_REF_RE.search(text))
        # 选项本身是插图：本项目按多模态基准设计，这类题保留，选项图由 crop_figures.py
        # 单独裁成 <id>_options.png
        return text, {}, (["选项为插图"] if has_fig else ["选项无法切分"])

    stem = text[: seq[0][0]].strip()
    opts = {}
    for i, (pos, letter, end) in enumerate(seq):
        stop = seq[i + 1][0] if i + 1 < len(seq) else len(text)
        opts[letter] = text[end:stop].strip()
    missing = [c for c in "ABCD" if c not in opts]
    if missing:
        flags.append("缺选项" + "".join(missing))
    # 清理行尾页码，并标记可疑的孤立字母（图内标注误粘）
    if "D" in opts:
        cleaned = TAIL_PAGE_RE.sub("", opts["D"]).strip()
        if cleaned != opts["D"]:
            opts["D"] = cleaned
        if TAIL_LETTER_RE.search(opts["D"]) and not re.search(r"[A-Za-z]{2,}", opts["D"][-6:]):
            flags.append("选项尾部疑有图注噪声")
    if any(len(v) == 0 for v in opts.values()):
        flags.append("空选项")
    if any(len(v) > 60 for v in opts.values()):
        flags.append("选项过长_可能串行")
    # 题干末尾粘上的孤立拉丁字母（多为电路图里的元件标注，如「…电路图是S」）
    m = re.search(r"([\u4e00-\u9fff）)])([A-Za-z])$", stem)
    if m:
        stem = stem[: m.end(1)]
        flags.append("题干尾部疑有图注噪声")
    return stem, opts, flags


def is_option_row(boxes):
    """判断一组图形框是不是「一整排选项配图」。

    要求：≥2 张、几乎在同一行（top 差 <25pt）、尺寸相近（宽和高的比值都 <2）。
    中考卷里的选项配图（四张肖像、四张实验照片）都满足；而「旁边那道题的插图」
    通常是单独一张或大小悬殊，会被挡下。
    """
    if len(boxes) < 2:
        return False
    tops = [b[1] for b in boxes]
    if max(tops) - min(tops) > 25:
        return False
    ws = [b[2] - b[0] for b in boxes]
    hs = [b[3] - b[1] for b in boxes]
    if min(ws) <= 0 or min(hs) <= 0:
        return False
    if max(ws) / min(ws) >= 2 or max(hs) / min(hs) >= 2:
        return False
    return True


def assign_figures(blocks):
    """把图形框分配到题。

    大多数情况下图形紧跟题干，把图形归给「起点之前最近的那道题」即可。
    但中考卷里有一种排法：**多道题的插图并排放在同一行**，图注写成
    「第3题图 第4题图 第5题图」。这时若按「最近的上一题」分配，会把中间那张
    错分给第 3 题（实测踩过：冰壶的图被配给了按摩仪的题）。

    处理办法：当一个题的区间里有 k>1 张图、且从该题起有连续 k 道题都引用了图，
    就按 x 从左到右依次分给这 k 道题。
    """
    pages = {}
    for b in blocks:
        pages.setdefault(b["page"], []).append(b)
    for _page, bl in pages.items():
        bl.sort(key=lambda x: x["top"])
        # 先收图注：图注通常在插图正下方，「图N」对应的就是它上方那块图。
        captions = []
        for b in bl:
            for ln in b["lines"]:
                if ln.get("cap"):
                    captions.append((ln["cap"], ln["top"], ln["x0"], ln["x1"]))
        figs = []
        for b in bl:
            for ln in b["lines"]:
                figs.extend(ln["figures"])
        figs = sorted({tuple(f) for f in figs}, key=lambda f: (f[1], f[0]))
        # 尺寸下限：正文里的小斑点、下划线、表格碎线都会被连通域检测捞进来，
        # 实测出现过 5×5pt、8×9pt 这种「图形」。中考物理里真实插图一般不小于 1cm，
        # 换算约 28pt，这里取 35×25pt 作为门槛。
        figs = [f for f in figs if (f[2] - f[0]) >= 35 and (f[3] - f[1]) >= 25]

        # 图注 → 图形框：取图注上方 40pt 内、横向重叠的那块图
        cap2box = {}
        for cap, ctop, cx0, cx1 in captions:
            best, bestd = None, 1e9
            for f in figs:
                d = ctop - f[3]
                if -10 <= d <= 40 and f[0] < cx1 and f[2] > cx0:
                    if d < bestd:
                        best, bestd = f, d
            if best is not None:
                cap2box.setdefault(cap, best)
        bl[0]["_cap2box"] = cap2box

        # 题目里写了「图N」的，直接按图号取对应插图（比按位置猜可靠得多）
        for b in bl:
            nums = re.findall(r"图\s*(\d+)", b["text"])
            picked = [cap2box[f"图{n}"] for n in nums if f"图{n}" in cap2box]
            if picked:
                seen, uniq = set(), []
                for f in picked:
                    if f not in seen:
                        seen.add(f); uniq.append(f)
                b["figs"] = uniq
                for f in uniq:
                    if f in figs:
                        figs.remove(f)
                band[b["idx"]] = []
        band = {}
        for b in bl:
            band[b["idx"]] = []
        for f in figs:
            owner = None
            for b in bl:
                if b["top"] - 5 <= f[1]:
                    owner = b
                else:
                    break
            if owner is not None:
                band[owner["idx"]].append(f)

        # 多条题共用一条图带：按 x 顺序分给连续引用图的题
        for i, b in enumerate(bl):
            boxes = band[b["idx"]]
            if len(boxes) < 2 or not b["ref"]:
                continue
            run = 0
            for c in bl[i:]:
                if not c["ref"]:
                    break
                run += 1
            n = min(run, len(boxes))
            if n < 2:
                continue
            for j in range(n):
                bl[i + j]["figs"] = [sorted(boxes, key=lambda f: (f[0], f[1]))[j]]
                band[bl[i + j]["idx"]] = []
            band[b["idx"]] = []

        for b in bl:
            # 只有题干里真的提到图（「如图」「图N」「图中」）才给它配图。
            # 早先无条件按位置兜底，结果是「下列做法符合安全用电原则的是」这种
            # 纯文字题也被塞了一张图（实测抓到了旁边那道题的「篆字煮」）。
            # 题干里没有「如图」「图N」「图中」这类引用，就一律不配图。
            #
            # 曾经试过放宽：区间里有一整排尺寸相近的图就当「选项配图」。但实测挡不住——
            # 福建2024 第7题（安全用电，纯文字题）区间里落进了下一题那个篆字，
            # 篆字被连通域检测拆成好几个大小相近的小块，正好通过「一排」的判定，
            # 于是纯文字题又挂上了错图。宁缺毋滥：没有引用就不配。
            b["figs"] = b.get("figs") or (band[b["idx"]] if b["ref"] else [])
        for b in bl:
            b.pop("_cap2box", None)

    out = []
    for b in blocks:
        boxes = b.get("figs") or []
        box = boxes[0] if boxes else None
        ref = b["ref"]
        if box is not None:
            out.append((True, ("required" if ref else "auxiliary"), box, boxes))
        elif ref:
            out.append((True, "required", None, []))
        else:
            out.append((False, "none", None, []))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lines")
    ap.add_argument("out")
    ap.add_argument("--section", default="选择题")
    ap.add_argument("--pages", help="只在这些页里找题，如 1-8；不传则全文")
    a = ap.parse_args()

    keep = page_filter(a.pages)
    flat = [x for x in flatten(load_lines(a.lines)) if keep is None or x["page"] in keep]
    start, end = find_section(flat, a.section)
    if start is None:
        print("未找到选择题小节", file=sys.stderr)
        sys.exit(2)
    blocks = group_questions(flat, start, end)

    # 先给每个题块补上定位与「是否引用图」，再统一分配图形框
    for i, b in enumerate(blocks):
        b["idx"] = i
        b["page"] = b["lines"][0]["page"]
        b["top"] = min(ln["top"] for ln in b["lines"])
        # 图注行不进题干正文，只用来绑定插图
        b["text"] = "".join(ln["text"] for ln in b["lines"] if not ln.get("cap"))
        b["ref"] = bool(FIG_REF_RE.search(b["text"]))
    figs = assign_figures(blocks)

    out = []
    for bi, b in enumerate(blocks):
        raw = b["text"]
        body = NUM_RE.sub("", raw, count=1)
        stem, opts, flags = split_options(body)
        has_fig, level, box, boxes = figs[bi]
        out.append({
            "orig_no": b["orig_no"],
            "question": stem,
            "A": opts.get("A", ""), "B": opts.get("B", ""),
            "C": opts.get("C", ""), "D": opts.get("D", ""),
            "page": b["lines"][0]["page"],
            "has_figure": has_fig,
            "figure_level": level,
            "figure_box": box,
            "figure_boxes": boxes,
            "option_figs": bool(b.get("option_figs")),
            "flags": flags,
        })

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        for r in out:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    bad = sum(1 for r in out if r["flags"])
    print(f"题数={len(out)} 有告警={bad} saved={a.out}")
    for r in out:
        mark = "!" if r["flags"] else " "
        print(f" {mark} {r['orig_no']:>2} | {r['question'][:34]}  "
              f"A.{r['A'][:12]} B.{r['B'][:12]} C.{r['C'][:12]} D.{r['D'][:12]}  {','.join(r['flags'])}")


if __name__ == "__main__":
    main()
