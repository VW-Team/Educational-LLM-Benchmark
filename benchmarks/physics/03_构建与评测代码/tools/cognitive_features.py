#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""抽取可计算的「认知操作」特征，为三档认知难度做自动初标。

不依赖学生答对率（我们没有这个数据），只看题目要求解题者做什么。
特征全部可从文本与元数据直接算出，不掺主观判断。

用法：python cognitive_features.py [--items ../data/physics_mcq.jsonl] [--csv out.csv]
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

CALC = re.compile(r"求|计算|多少|多大|几倍|之比|表达式|数值|由.{0,6}得")
UNIT = re.compile(r"\d\s*(N|kg|g|m/s|km/h|m|cm|mm|V|A|mA|Ω|W|J|Pa|℃|s|h|Hz|kW)"
                  r"|N/kg|kg/m|g/cm|×10|ρ|P=|W=|Q=|F=|I=|U=|R=")
EXP = re.compile(r"实验|探究|设计|控制变量|测量|验证|方案|步骤|器材|操作|记录数据|得出结论|评估|改进")
# 强实验信号：明确带探究/方案/评估意味的词。不含泛化的「测量」——
# 「用刻度尺测量物体的长度」是基础操作题，不是探究题。
# 注意排除「实验室」：它是个地点词，「用实验室常用温度计测量水温」是基础操作题，
# 不是探究题。同理「设计」要跟方案/电路/装置/实验搭配，光有「设计」不足为凭。
EXP_STRONG = re.compile(
    # 「探究」要和实验语境搭配才算——「在人类探究科学历程中」里的探究只是动词
    r"探究.{0,14}(实验|规律|因素|关系|条件|影响|特点)|"
    r"控制变量|得出结论|评估|验证|改进|器材|"
    r"实验(?!室)|设计.{0,16}(方案|电路|装置|实验|制作|测量)"
)
GRAPH_CALC = re.compile(r"图像|图象|如图|表格|数据如下|关系图")
ASK_PATTERNS = [
    ("判断", re.compile(r"正确的是|错误的是|属于|不属于|符合|不符合|判断|识别|是$")),
    ("求解", re.compile(r"求|计算|多少|多大")),
    ("解释", re.compile(r"原因|为什么|解释|说明|理由|目的是")),
    ("设计", re.compile(r"设计|方案|改进|提出|评估|验证")),
]
# 「只问术语本身」的信号：单位、符号、名称、史实。这类题答案能直接从教材表述里取，
# 不需要迁移到题目给定的情境——这才是真正的「基础记忆」。
# 反例（不算记忆）：「下列现象中属于光的反射的是」——解题者必须把定义套到四个新情境上，
# 属于「理解/应用」，不能因为不含数字就归记忆。
RECALL = re.compile(
    r"的单位|单位是|单位.{0,3}是|符号|叫做|称为|命名为|以.{0,6}命名|"
    r"首先提出|最早提出|提出.{0,6}定律|发明家|的发明者|发明了|发现者|"
    r"最早|第一个|物理学家|科学家|"
    r"属于.{0,4}单位|表示的物理量|国际单位制"
)
# 「常量与常识数值」也是记忆题：安全电压、家庭电路电压、光速、声速、标准大气压、水的密度……
# 这类题不需要迁移规律，需要的是记住那个数。
# 这里只收「教材里写死的常量」，不能收泛化的「约为」——
# 「火星引力约为地球的 38%」是给了新情境让解题者推理，那是应用不是记忆。
CONST_VALUE = re.compile(
    r"标准大气压|安全电压|家庭电路.{0,4}电压|光在真空|真空中.{0,3}光速|"
    r"空气中.{0,4}声速|水的密度是|水的密度为|常温常压|人体正常体温|分度值是|量程"
)
# 估测题：选项给一串数值，让解题者凭常识挑最接近实际的。靠的是记住常见物理量。
ESTIMATE_Q = re.compile(r"估测|最接近实际|符合.{0,4}实际|接近实际情况|符合常识")
# 教辅题干常见的两种污染：
#   ① 开头的来源标注「（2021·合肥实验学校九年级）」——校名里的「实验」会污染实验信号
#   ② 题目前面粘着一整段知识点总结，真正的题目从「【例题4】」才开始
SRC_TAG = re.compile(r"^\s*[（(]\s*20\d{2}\s*[·•.．][^）)]{0,40}[）)]")
PRE_NOTE = re.compile(r"【例题\d*】|【变式\d*】|【练习\d*】")


def clean_stem(stem: str) -> str:
    """只用于分析，不改写数据集里存的原文。"""
    s = SRC_TAG.sub("", stem)
    m = PRE_NOTE.search(s)
    if m:
        s = s[m.end():]
    return s.strip()


def ask_type(last):
    for name, rx in ASK_PATTERNS:
        if rx.search(last):
            return name
    return ""


def features(r):
    stem = clean_stem(r.get("question", ""))
    opts = [r.get(c, "") for c in "ABCD"]
    allt = stem + " " + " ".join(opts)
    # 中文题干大量用逗号连接，句号很少。只按句号切会把「《墨经》最早记述了…，以下说法正确的是」
    # 整段当成问句，背景里的「最早」就被误当成史实信号。所以逗号也要切。
    parts = [s for s in re.split(r"[。.？！?；;，,]", stem) if s.strip()]
    last = parts[-1] if parts else ""

    opt_numeric = sum(1 for o in opts if re.search(r"\d", o))
    opt_short = sum(1 for o in opts if 0 < len(o.strip()) <= 8 and not re.search(r"\d", o))
    n_opts = len([o for o in opts if o.strip()])
    fig = r.get("figure_level", "none")

    f = {
        # 数「不同的」数值：同一道题里 2Ω 会反复出现，按出现次数算会把一步运算误判成多步
        "数值单位数(题干)": len({m.group(0) for m in UNIT.finditer(stem)}),
        "有数值单位": int(bool(UNIT.search(stem))),
        "有求解词": int(bool(CALC.search(stem))),
        "有实验词": int(bool(EXP.search(allt))),
        "题干提图": int(bool(GRAPH_CALC.search(stem))),
        "图像必需": int(fig == "required"),
        "选项为图": int(bool(r.get("options_image"))),
        "数值选项数": opt_numeric,
        "短名词选项数": opt_short,
        "选项数": n_opts,
        "提问类型": ask_type(last),
        "题干字数": len(stem),
        "空选项": int(n_opts < 4),
    }
    f["多知识点"] = int(len(r.get("knowledge_points") or []) >= 2)
    # 读图取数再运算：题干至少给两个已知量才构成多步。只要求「有求解词」太严——
    # 电路题、压强题往往写「下列说法正确的是」，但解题时照样要读图取数再算。
    f["图加算"] = int(f["图像必需"] and f["数值单位数(题干)"] >= 2)
    f["实验加算"] = int(f["有实验词"] and f["有求解词"])
    # 阈值取 4：题干给 3 个已知量常常还是一步运算（「2Ω 和 4Ω 串联，电流 0.5A」），
    # 4 个以上才大概率是多步推演。
    f["参量多"] = int(f["数值单位数(题干)"] >= 4)
    # 强实验只在题干里判：选项里出现「实验」多为干扰项，
    # 「关于天宫课堂上声现象知识的描述」这类概念题会被选项里的「实验」带偏。
    f["强实验"] = int(bool(EXP_STRONG.search(stem)))
    # 记忆信号只在**最后一句（问句）**里判。
    # 踩过的坑：抽水蓄能电站那题背景句写「被称为'超级充电宝'」，情境题背景里写「最早的磁化技术」，
    # 全题干匹配会把这两类情境应用题误判成记忆题。
    f["记忆信号"] = int(bool(RECALL.search(last)))
    f["常量常识"] = int(bool(CONST_VALUE.search(last)))
    f["估测题"] = int(bool(ESTIMATE_Q.search(stem)))
    f["情境描述"] = int(bool(re.search(r"如图|图中|下列现象|下列做法|下列实例|下列过程中", stem)))
    return f


def rule_tier(f):
    """三档按「解题者要做的认知操作」划分，不按有没有数字划分。

    综合探究：要设计/评估实验，或读图取数再运算，或跨知识点做多步推理
    基础记忆：只问术语/单位/符号/史实，答案能直接取自教材表述
    应用推理：其余——需要把定义或规律迁移到题目给定的情境上（选择题的主体）
    """
    # 0. 估测题优先判记忆。它靠的是记住常见物理量，和「以实验为基础的科学」这类
    #    背景句无关，也不能因为题干里数值多就当多步计算
    #    （踩过：「体温36.5／质量60N／电压220V／速度1.1m/s」被推成综合探究）
    if f["估测题"]:
        return "基础记忆"
    # 1. 综合探究：要设计或评估实验、读图取数再运算、或题干给了多个参量需要多步推演
    if f["提问类型"] == "设计" or f["强实验"] or f["图加算"] or f["参量多"]:
        return "综合探究"
    # 2. 基础记忆：问术语/单位/史实，或记教材常量
    if (f["记忆信号"] or f["常量常识"]) and not f["有求解词"]:
        return "基础记忆"
    return "应用推理"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", default=os.path.join(BASE, "data", "physics_mcq.jsonl"))
    ap.add_argument("--csv")
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(a.items, encoding="utf-8") if l.strip()]
    out = []
    for r in rows:
        f = features(r)
        f["id"] = r.get("id")
        f["规则初标"] = rule_tier(f)
        f["domain"] = r.get("domain", "")
        out.append(f)

    print(f"题数 {len(out)}")
    print("规则初标分布:", dict(Counter(f["规则初标"] for f in out)))
    print()
    print("=== 各档特征画像 ===")
    for tier in ("基础记忆", "应用推理", "综合探究"):
        sub = [f for f in out if f["规则初标"] == tier]
        if not sub:
            continue
        n = len(sub)
        print(f"{tier}（{n} 题）")
        keys = ("有数值单位", "有求解词", "有实验词", "图像必需", "选项为图",
                "多知识点", "图加算", "实验加算", "参量多", "估测题")
        for k in keys:
            print(f"    {k:<10} {sum(f[k] for f in sub) / n:5.0%}")
        print(f"    题干平均字数 {sum(f['题干字数'] for f in sub) / n:.0f}")
        print("    提问类型:", dict(Counter(f["提问类型"] or "(无)" for f in sub)))
    print()
    print("=== 交叉检查：领域 × 规则初标 ===")
    cross = {}
    for f in out:
        cross.setdefault(f["domain"] or "(未标)", Counter())[f["规则初标"]] += 1
    for d, c in sorted(cross.items(), key=lambda x: -sum(x[1].values()))[:8]:
        print(f"  {d:<14} {dict(c)}")

    if a.csv:
        with open(a.csv, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(out[0].keys()))
            w.writeheader()
            w.writerows(out)
        print(f"\nsaved={a.csv}")


if __name__ == "__main__":
    main()
