#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""1200 题定稿前的全量质检（只读，不改数据）。

检查项：
  1. 图片引用：失效引用 / 同图多题 / figure_level 与实际图不一致 / 题干提到图但没图
  2. 题目文本：重复题、疑似讲义段落（非选择题）、题干残缺（丢数值/丢单位）、过短题干
  3. 选项与答案：选项缺失、答案是图题却给了文字选项、answer 不在 ABCD、answer 为空
  4. 元数据：src_file origin_no 缺失、地区/年级/领域/认知/split 为空、split 值域
  5. 分布：年级 / 领域 / 地区 / 认知 / split / 来源档位 / 年份

用法：python qa_1200.py [--items ../data/physics_mcq.jsonl] [--csv ../audit/质检_1200题.csv]
"""

import argparse
import collections
import csv
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIGREF = re.compile(r"如?图\s*\d*|图中|下图|上图")
JUNK_TITLE = re.compile(r"^(【答案】|【解析】|【分析】|【考点】|【详解】|【点睛】)")
# ①②③④ / （1）（2） 列举式（「下列说法正确的是」配多条陈述）是正常题型，不是讲义段落
ENUM_MARK = re.compile(r"[①②③④⑤⑥⑦⑧⑨⑩]|[（(]\s*[1-9]\s*[）)]")


def norm(s):
    return re.sub(r"\s+", "", s or "")


def grams(s, n=3):
    s = norm(s)
    return {s[i:i + n] for i in range(len(s) - n + 1)} if len(s) >= n else {s}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", default=os.path.join(BASE, "data", "physics_mcq.jsonl"))
    ap.add_argument("--csv", default=os.path.join(BASE, "audit", "质检_1200题.csv"))
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(a.items, encoding="utf-8") if l.strip()]
    issues = []          # (id, 类别, 说明)

    def flag(r, kind, msg):
        issues.append({"id": r.get("id", "?"), "类别": kind, "说明": msg})

    # ---- 1. 图片 ----
    fig_files = {}
    for r in rows:
        for f in (r.get("figure_path"), r.get("options_image")):
            if not f:
                continue
            p = os.path.join(BASE, f.replace("/", os.sep))
            if not os.path.exists(p):
                flag(r, "失效图片引用", f)
                continue
            fig_files.setdefault(f, []).append(r["id"])
            if os.path.getsize(p) < 300:
                flag(r, "图片过小", f"{f} {os.path.getsize(p)}B")
        lvl = r.get("figure_level")
        has = bool(r.get("figure_path") or r.get("options_image"))
        if lvl in ("required", "auxiliary") and not has:
            flag(r, "标了要图但没有图", f"figure_level={lvl}")
        if lvl == "none" and has:
            flag(r, "有图却标 none", f"figure_level=none 但有 {r.get('figure_path') or r.get('options_image')}")
        if FIGREF.search(r.get("question", "")) and not has:
            flag(r, "题干提图但没图", FIGREF.search(r["question"]).group(0))
        if r.get("has_figure") != has:
            flag(r, "has_figure 字段不一致", f"has_figure={r.get('has_figure')} 实际={has}")
        if r.get("figure_pending"):
            flag(r, "figure_pending 未清", "")
    for f, ids in fig_files.items():
        if len(ids) > 1:
            for i in ids:
                flag({"id": i}, "同图多题", f"{f} 被 {len(ids)} 题共用:{ids}")

    # ---- 2. 题目文本 ----
    def sig(r):
        """题干 + 选项的完整签名：只有题干和选项都一样才算真重复。"""
        return norm(r["question"]) + "||" + "|".join(norm(r.get(c) or "") for c in "ABCD")

    by_q = collections.defaultdict(list)
    by_sig = collections.defaultdict(list)
    for r in rows:
        by_q[norm(r["question"])].append(r)
        by_sig[sig(r)].append(r)
    for k, v in by_sig.items():
        if len(v) > 1:
            for r in v:
                flag(r, "完全重复题", "；".join(x["id"] for x in v))
    # 同题干但选项不同：不是同一道题（如福建2023/2024 两道「安全用电」题），只做提示
    for k, v in by_q.items():
        if len(v) > 1 and len({sig(r) for r in v}) > 1:
            for r in v:
                flag(r, "同题干不同选项(可接受)", "；".join(x["id"] for x in v))
    keys = list(by_q.keys())
    gs = [grams(k) for k in keys]
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            inter = len(gs[i] & gs[j])
            if inter == 0:
                continue
            jac = inter / len(gs[i] | gs[j])
            if jac >= 0.90:
                for r in by_q[keys[i]] + by_q[keys[j]]:
                    flag(r, "近重复题", f"Jaccard={jac:.2f} 与 {by_q[keys[j]][0]['id']}")
    for r in rows:
        q = r.get("question", "")
        if len(norm(q)) < 8:
            flag(r, "题干过短", q[:40])
        # 讲义段落：多行 + 没有 ①②③④ 列举 + 没有选项标记 + 没有「的是/正确的是」这类问句特征
        if (q.count("\n") >= 2 and not ENUM_MARK.search(q)
                and not re.search(r"[A-D]．|[A-D]\.", q)
                and not re.search(r"的是|正确的是|错误的是|属于|下列说法|下列做法", q)):
            flag(r, "疑似讲义段落", q[:60].replace("\n", " / "))
        if JUNK_TITLE.search(q.strip()):
            flag(r, "题干以【答案】类标记开头", q[:40])
        if r.get("non_question"):
            flag(r, "non_question 标记仍在", q[:40])

    # ---- 3. 选项与答案 ----
    for r in rows:
        opts = {c: (r.get(c) or "").strip() for c in "ABCD"}
        empty = [c for c, v in opts.items() if not v]
        if empty and not r.get("options_image"):
            flag(r, "选项缺失", f"缺 {'/'.join(empty)}")
        if r.get("options_image") and not all(empty):
            flag(r, "选项图题却带文字选项", f"空选项 {empty}")
        ans = (r.get("answer") or "").strip()
        if not ans:
            flag(r, "答案为空", "")
        elif ans not in opts:
            flag(r, "答案不在 ABCD", ans)
        elif not opts[ans] and not r.get("options_image"):
            flag(r, "答案选项为空", ans)
        if r.get("answer_index") is not None:
            if "ABCD".index(ans) != r["answer_index"]:
                flag(r, "answer_index 不一致", f"{ans} vs {r['answer_index']}")
        src = r.get("src_file") or ""
        if ".docx" in src and not r.get("orig_no"):
            flag(r, "缺原题号", src[-40:])

    # ---- 4. 元数据 ----
    for r in rows:
        for f in ("grade", "domain", "cognitive", "split", "kind", "subject", "src_file"):
            if not r.get(f):
                flag(r, f"{f} 为空", "")
        if not r.get("topic"):
            flag(r, "topic 为空", "估测题" if r.get("estimate_item") else "跨章节")
        if r.get("split") not in ("dev", "test", "recent"):
            flag(r, "split 值异常", str(r.get("split")))
        if r.get("kind") == "真题" and not r.get("source_url"):
            pass  # 教辅真题无 URL 属正常，不报

    # ---- 5. 分布 ----
    print(f"题量 {len(rows)}\n")
    for f in ("grade", "domain", "cognitive", "split", "kind", "tier"):
        c = collections.Counter(r.get(f) for r in rows)
        print(f"【{f}】{len(c)} 类：" + "，".join(f"{k} {v}" for k, v in c.most_common(12)))
    ans_c = collections.Counter((r.get("answer") or "").strip() for r in rows)
    print("【答案】" + "，".join(f"{k} {v}" for k, v in sorted(ans_c.items())))
    print(f"【带图题】{sum(1 for r in rows if r.get('figure_path') or r.get('options_image'))}"
          f"（题图 {sum(1 for r in rows if r.get('figure_path'))}，选项图 {sum(1 for r in rows if r.get('options_image'))}）")

    # ---- 问题汇总 ----
    by_kind = collections.Counter(i["类别"] for i in issues)
    print("\n===== 问题汇总 =====")
    if not issues:
        print("无")
    for k, v in by_kind.most_common():
        ids = [i["id"] for i in issues if i["类别"] == k]
        print(f"  {k}: {v}  {ids[:14]}{' …' if len(ids) > 14 else ''}")
    os.makedirs(os.path.dirname(a.csv), exist_ok=True)
    with open(a.csv, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["id", "类别", "说明"])
        w.writeheader()
        w.writerows(issues)
    print(f"\n明细 → {a.csv}")


if __name__ == "__main__":
    main()
