#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""补齐方案要求的字段：answer_index / source_id / paper / collect_date / explanation。

映射规则（全部机械映射，不改题干选项）：
  官网题（src_file 以 "[官网]" 开头）
      → 按标题匹配 data/papers.csv：source_id = SRC-PHY-00X，paper = papers.csv 的 title，
        collect_date = 2026-10-08（来源台账的访问日期）；
  教辅题
      → source_id = SRC-TXT-001（个人购买的《人教版初中物理试卷合集》），
        paper = 源 docx 文件名（去扩展名），collect_date = 2026-10-13（导入日期）；
  answer_index：A/B/C/D → 0/1/2/3（对齐 MMLU / lm-eval-harness 的 doc_to_target）；
  explanation：先留空字符串（拿到解析原文再补）。

同时把 SRC-TXT-001 补登进 audit/来源台账.csv（若不存在），保持来源链完整。
写回前备份到 data/_archive/；审计写 audit/字段补齐_20261013.csv；同步刷新 data/physics_mcq.csv。

用法：python add_fields.py [--dry-run]
"""

import argparse
import csv
import json
import os
import shutil
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ITEMS = os.path.join(BASE, "data", "physics_mcq.jsonl")
CSV_OUT = os.path.join(BASE, "data", "physics_mcq.csv")
PAPERS = os.path.join(BASE, "data", "papers.csv")
LEDGER = os.path.join(BASE, "audit", "来源台账.csv")
AUDIT = os.path.join(BASE, "audit", "字段补齐_20261013.csv")
ARCHIVE = os.path.join(BASE, "data", "_archive", "physics_mcq_补字段前_20261013.jsonl")
IDX = {"A": 0, "B": 1, "C": 2, "D": 3}
TEACH_ID = "SRC-TXT-001"
TEACH_ROW = [
    TEACH_ID, "人教版初中物理试卷合集（个人购买，含校内卷/教辅与赠中考真题）",
    "③注明出处年份的开放题库", "个人购买资料", "2020-2023", "全国（29 省级行政区真题）", "物理",
    "", "（未随包分发，3.8 GB）", "2026-10-13", "林运涛",
    "个人购买，课程研究与内部评测使用；原件不可转发，对外只发布元数据/脚本/标注字段",
    "本地已有", "1200 题中 1132 题来自本合集",
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    papers = list(csv.DictReader(open(PAPERS, encoding="utf-8-sig")))
    by_title = {p["title"]: p for p in papers}
    # 允许标题不完全一致：去空格前缀匹配
    def find_paper(title):
        if title in by_title:
            return by_title[title]
        for t, p in by_title.items():
            if t.startswith(title) or title.startswith(t):
                return p
        return None

    rows = [json.loads(l) for l in open(ITEMS, encoding="utf-8") if l.strip()]
    stats = Counter()
    problems = []
    changed = 0
    for r in rows:
        src = r.get("src_file") or ""
        ans = (r.get("answer") or "").strip()
        if ans not in IDX:
            problems.append((r["id"], f"answer 非法: {ans!r}"))
            continue
        if src.startswith("[官网]"):
            title = src.replace("[官网]", "", 1).strip()
            p = find_paper(title)
            if not p:
                problems.append((r["id"], f"官网卷未匹配到 papers.csv: {title}"))
                continue
            sid, paper, cdate = p["source_id"], p["title"], p["collect_date"]
            stats["官网"] += 1
        else:
            sid, cdate = TEACH_ID, "2026-10-13"
            base = os.path.basename(src)
            paper = os.path.splitext(base)[0].strip()
            stats["教辅"] += 1
        new = {"answer_index": IDX[ans], "source_id": sid, "paper": paper,
               "collect_date": cdate, "explanation": ""}
        for k, v in new.items():
            if r.get(k) != v:
                r[k] = v
                changed += 1
    print("映射统计:", dict(stats), "| 字段写入次数:", changed, "| 问题:", len(problems))
    for x in problems[:10]:
        print("   !", x)
    if problems:
        print("有问题，未写回")
        return 2
    print("样例:", {k: rows[0][k] for k in ("id", "answer", "answer_index", "source_id", "paper", "collect_date")})

    # 来源台账补登 SRC-TXT-001
    ledger = list(csv.DictReader(open(LEDGER, encoding="utf-8-sig")))
    fields = list(ledger[0].keys())
    has_teach = any(l["source_id"] == TEACH_ID for l in ledger)
    print(f"来源台账：现有 {len(ledger)} 行，SRC-TXT-001 已登记 = {has_teach}")

    if a.dry_run:
        print("[dry-run] 未写文件")
        return 0

    os.makedirs(os.path.dirname(ARCHIVE), exist_ok=True)
    shutil.copy2(ITEMS, ARCHIVE)
    with open(ITEMS, "w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(CSV_OUT, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "question", "A", "B", "C", "D", "answer", "explanation"])
        for r in rows:
            w.writerow([r["id"], r.get("question", ""), r.get("A", ""), r.get("B", ""),
                        r.get("C", ""), r.get("D", ""), r.get("answer", ""), ""])
    if not has_teach:
        with open(LEDGER, "a", encoding="utf-8-sig", newline="") as fh:
            csv.writer(fh).writerow(TEACH_ROW)
    with open(AUDIT, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["字段", "规则", "覆盖"])
        w.writerow(["answer_index", "A/B/C/D → 0/1/2/3", f"{len(rows)}/1200"])
        w.writerow(["source_id", "官网按 papers.csv 映射；教辅统一 SRC-TXT-001",
                    f"官网 {stats['官网']} + 教辅 {stats['教辅']}"])
        w.writerow(["paper", "官网=卷名；教辅=源 docx 文件名", f"{len(rows)}/1200"])
        w.writerow(["collect_date", "官网=2026-10-08（台账访问日期）；教辅=2026-10-13", f"{len(rows)}/1200"])
        w.writerow(["explanation", "暂留空（拿到解析原文再补）", "0/1200 有值"])
    print(f"写回 {len(rows)} 条 → {os.path.relpath(ITEMS, BASE)}")
    print(f"备份 → {os.path.relpath(ARCHIVE, BASE)}")
    print(f"台账 → {os.path.relpath(LEDGER, BASE)}（新增 SRC-TXT-001: {not has_teach}）")
    print(f"审计 → {os.path.relpath(AUDIT, BASE)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
