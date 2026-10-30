#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""给候选题做「领域」初标，并重新生成 CSV 兼容版。

只填 `domain` 这一列（学科→年级→领域→主题→知识点 五层里的第三层）。
`topic`（79 个主题）与 `knowledge_points`、`cognitive`（三档认知难度）**故意留空**，
它们需要人工按 `docs/物理知识体系.csv` 逐题落标，自动猜会错得很难看。

用法：python tag_knowledge.py [--items ../data/physics_mcq.jsonl]
"""

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 顺序即优先级：先命中的先算。规则同时看题干和选项——不少题的考点只在选项里体现
# （如题干问「判断的主要依据是」，选项才是 响度/音调/音色）。
RULES = [
    ("声现象", "声音|声现象|音调|响度|音色|噪声|回声|超声波|次声波|分贝|传声|声速|振动发声|响铃|鼓声|钟声"),
    ("光现象", "光现象|反射|折射|平面镜|影|小孔|凸透镜|凹透镜|焦距|实像|虚像|色散|红外线|紫外线|镜花水月|海市蜃楼|立竿见影"),
    ("机械运动", "参照物|机械运动|匀速|平均速度|路程|速度|s-t|v-t|运动图像"),
    ("物态变化", "物态|熔化|凝固|汽化|液化|升华|凝华|蒸发|沸腾|温度计|沸点|熔点|霜|雾|露|水温|体温"),
    ("内能", "内能|比热容|热量|分子|热传递|热机|热值|燃料|做功冲程|扩散|温度升高|取暖"),
    ("质量与密度", "质量|密度|天平|量筒|体积|物态密度|kg/m"),
    ("压强", "压强|压力|大气压|浮力|阿基米德|漂浮|悬浮|连通器|流速|托里拆利|气压"),
    ("简单机械", "杠杆|滑轮|机械效率|斜面|力臂|省力|定滑轮|动滑轮"),
    ("功和机械能", "做功|功率|动能|势能|机械能|焦耳|重力做功"),
    ("力", "重力|弹力|弹簧测力计|力的作用|惯性|二力平衡|平衡力|摩擦力|运动状态|牛顿|相互作用力|支持力|拉力|合力"),
    ("电与磁", "磁场|磁体|磁极|螺线管|电磁铁|继电器|电磁感应|电动机|发电机|奥斯特|安培|通电导体|磁感线|电生磁|磁生电"),
    ("电功率", "电功率|额定功率|电能表|电功|焦耳定律|电热|千瓦时|度电|耗电"),
    ("欧姆定律", "欧姆定律|伏安|变阻器|定值电阻|阻值|I-U|电压表|电流表|串联|并联|电路|电阻"),
    ("生活用电", "家庭电路|火线|零线|三孔插座|漏电|触电|安全用电|保险丝|接地线"),
    ("信息的传递", "电磁波|通信|信息传递|光纤|微波|卫星导航|移动电话"),
    ("能源与可持续发展", "能源|核能|太阳能|可再生|不可再生|裂变|聚变|能量守恒"),
]


def guess(text: str) -> str:
    for name, pat in RULES:
        if re.search(pat, text):
            return name
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", default=os.path.join(BASE, "data", "physics_mcq.jsonl"))
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(a.items, encoding="utf-8") if l.strip()]
    hit = 0
    for r in rows:
        text = " ".join([r.get("question", ""), r.get("A", ""), r.get("B", ""),
                         r.get("C", ""), r.get("D", "")])
        # 规则初标结果写进 domain_auto：它是稳定字段，后续 tag_topic 反复运行都以它为输入，
        # 不会因为 domain 被改写而漂移（踩过：第二次运行用被覆盖的 domain 当先验，越跑越偏）
        d = guess(text)
        if d:
            hit += 1
        r["domain_auto"] = d
        r["domain"] = d
        r.setdefault("topic", "")
        r.setdefault("knowledge_points", [])
        r.setdefault("cognitive", "")
        r.setdefault("subject", "physics")

    with open(a.items, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    csv_path = os.path.splitext(a.items)[0] + ".csv"
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "question", "A", "B", "C", "D", "answer", "explanation"])
        for r in rows:
            w.writerow([r.get("id", ""), r["question"], r.get("A", ""), r.get("B", ""),
                        r.get("C", ""), r.get("D", ""), r.get("answer", ""),
                        r.get("explanation", "")])

    print(f"领域初标完成：{hit}/{len(rows)} 命中，{len(rows) - hit} 条待人工判断")
    for k, v in Counter(r["domain"] or "(未定)" for r in rows).most_common():
        print(f"   {k:<18} {v}")
    print(f"saved={a.items}\n      {csv_path}")


if __name__ == "__main__":
    main()
