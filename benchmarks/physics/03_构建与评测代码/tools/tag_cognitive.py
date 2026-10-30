#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把三档认知难度写进主数据集，并产出审计轨迹。

规则与特征定义见 docs/三档认知难度标注方案.md；特征抽取复用 cognitive_features.py，
保证「方案里写的规则」和「实际跑的规则」是同一份代码。

用法：python tag_cognitive.py [--items ../data/physics_mcq.jsonl]
"""

import argparse
from annotation_locks import reject_locked_rows
import csv
import json
import os
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cognitive_features as CF  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUDIT = os.path.join(BASE, "audit", "认知难度标注轨迹.csv")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", default=os.path.join(BASE, "data", "physics_mcq.jsonl"))
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(a.items, encoding="utf-8") if l.strip()]
    reject_locked_rows(rows, ['cognitive'])
    trail = []
    for r in rows:
        f = CF.features(r)
        tier = CF.rule_tier(f)
        prev = r.get("cognitive", "")
        r["cognitive"] = tier
        # 记下命中的判据，方便人工复核时知道机器"凭哪条判的"
        why = []
        if f["提问类型"] == "设计":
            why.append("提问类型=设计")
        if f["强实验"]:
            why.append("强实验词")
        if f["图加算"]:
            why.append("图+算")
        if f["参量多"]:
            why.append(f"题干参量{f['数值单位数(题干)']}个")
        if f["记忆信号"]:
            why.append("术语/单位/史实")
        if f["常量常识"]:
            why.append("教材常量")
        if f["估测题"]:
            why.append("估测题")
        trail.append({
            "item_id": r["id"],
            # cognitive_rule 是规则输出（稳定，永远记录机器判成什么）；
            # cognitive 是当前生效值，人工复核后就地改写。
            # 早先把「上一次跑的结果」塞进 cognitive_auto，人工复核时无从判断该跟谁比，已改掉。
            "cognitive_rule": tier,
            "cognitive": tier,
            "cognitive_prev": prev,          # 上一次跑的结果，用于发现规则漂移
            "判据": "；".join(why) or "默认→应用推理",
            "题干参量数": f["数值单位数(题干)"],
            "有求解词": f["有求解词"],
            "图像必需": f["图像必需"],
            "多知识点": f["多知识点"],
            "reviewer": "",
            "review_date": "",
            "changed": "",
            "reason": "",
        })

    with open(a.items, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(AUDIT, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(trail[0].keys()))
        w.writeheader()
        w.writerows(trail)

    dist = Counter(r["cognitive"] for r in rows)
    print(f"写入 cognitive：{len(rows)} 题")
    for k in ("基础记忆", "应用推理", "综合探究"):
        print(f"   {k}  {dist[k]:>4}  ({dist[k] / len(rows):.1%})")
    print(f"审计轨迹 → {AUDIT}")


if __name__ == "__main__":
    main()
