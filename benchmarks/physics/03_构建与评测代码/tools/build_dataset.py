#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把切好的题目与答案页合并，输出数据集主文件。

输入：data/papers.csv（试卷登记表）+ 每套卷的 _work/step3_questions/*.jsonl 与 _work/step2_lines/*.jsonl
输出：data/physics_mcq.jsonl（主文件）、data/physics_mcq.csv（兼容 C-EVAL/CMMLU 列名）

只做搬运与字段拼装，不改写题干选项。任何不确定的地方写进 flags，交人工复核。

用法：python build_dataset.py [--papers data/papers.csv] [--out data/physics_mcq.jsonl]
"""

import argparse
import csv
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 答案行通常带「答案」前缀，如「答案CABABDADCB」
ANSWER_RE = re.compile(r"^(?:答案)?([ABCD]{5,})$")
# 另一种排法：题号与答案逐个内联，如「1.C 2.A 3.D …」（福建卷）
INLINE_RE = re.compile(r"(\d{1,2})\s*[.．、]\s*([ABCD])")

# 领域关键词预判（只做初标，精确知识点由人工/复核阶段补齐）
DOMAIN_RULES = [
    ("声现象", "声音|声现象|音调|响度|音色|噪声|回声|超声波|次声波|分贝|传播声音"),
    ("光现象", "光|反射|折射|平面镜|影|像|透镜|凸透镜|凹透镜|虹|颜色|色散|红外线|紫外线"),
    ("物态变化", "物态|熔化|凝固|汽化|液化|升华|凝华|蒸发|沸腾|温度计|沸点|熔点|霜|雾|露"),
    ("内能", "内能|比热容|热量|分子|热传递|热机|热值|燃料|做功冲程|扩散"),
    ("机械运动", "速度|路程|参照物|运动|s-t|平均速度|匀速"),
    ("质量与密度", "质量|密度|天平|量筒"),
    ("力", "重力|弹力|弹簧测力计|力的作用|惯性|平衡|摩擦力|运动状态"),
    ("压强", "压强|压力|大气压|浮力|液体|连通器|流速"),
    ("功和机械能", "功|功率|动能|势能|机械能"),
    ("简单机械", "杠杆|滑轮|机械效率|斜面|力臂"),
    ("电流和电路", "电路|电流|电压|电阻|电荷|串联|并联|开关|短路|断路"),
    ("欧姆定律", "欧姆定律|伏安|变阻器|定值电阻|I-U"),
    ("电功率", "电功率|电能|电功|焦耳|额定功率|电能表"),
    ("生活用电", "家庭电路|火线|零线|三孔插座|漏电|触电|安全用电"),
    ("电与磁", "磁|电磁|螺线管|电磁铁|继电器|电磁感应|电动机|发电机|奥斯特"),
    ("信息的传递", "电磁波|通信|信息|光纤|微波"),
    ("能源与可持续发展", "能源|核能|太阳能|可再生|不可再生"),
]


def guess_domain(text):
    for domain, pat in DOMAIN_RULES:
        if re.search(pat, text):
            return domain
    return ""


def load_papers(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def load_jsonl(path):
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def extract_answers(lines_path, expect, max_no=None):
    """从答案页里取出选择题答案串，如 'CABABDADCB'。

    兼容两种排法：整串字母（海南卷）、题号+字母内联（福建卷）。
    `expect` 是本题集里题目条数，`max_no` 是最大原题号——两者不等时
    （如福建 2024 缺第 1-3 题）必须按 max_no 解析，否则尾部答案会被截掉。
    """
    hi = max_no or expect
    inline: dict[int, str] = {}
    for rec in load_jsonl(lines_path):
        texts = [re.sub(r"\s+", "", ln["text"]) for ln in rec["lines"]]
        for t in texts:
            m = ANSWER_RE.match(t)
            if m and abs(len(m.group(1)) - expect) <= 2:
                return m.group(1)
        # 答案行有时会被 OCR 拆成几段，其中一段只剩一个「4.B」。
        # 因此只要本页出现过密集答案行，就把本页所有短行都按答案行解析。
        strong = any(len(INLINE_RE.findall(t)) >= 4 for t in texts)
        if not strong:
            continue
        for t in texts:
            if len(t) > 60:
                continue
            for num, letter in INLINE_RE.findall(t):
                n = int(num)
                if 1 <= n <= hi:
                    inline.setdefault(n, letter)
    if inline:
        return "".join(inline.get(i, "?") for i in range(1, hi + 1))
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--papers", default=os.path.join(BASE, "data", "papers.csv"))
    ap.add_argument("--work", default=os.path.join(BASE, "_work"))
    ap.add_argument("--out", default=os.path.join(BASE, "data", "physics_mcq.jsonl"))
    a = ap.parse_args()

    papers = load_papers(a.papers)
    items, seq = [], 0
    for p in papers:
        qpath = os.path.join(a.work, "step3_questions", p["questions_jsonl"])
        lpath = os.path.join(a.work, "step2_lines", p["lines_jsonl"])
        if not (os.path.exists(qpath) and os.path.exists(lpath)):
            print(f"  跳过 {p['paper_id']}：缺文件", file=sys.stderr)
            continue
        qs = load_jsonl(qpath)
        try:
            max_no = max(int(q["orig_no"]) for q in qs)
        except ValueError:
            max_no = len(qs)
        ans = extract_answers(lpath, len(qs), max_no)
        if len(ans) != len(qs):
            print(f"  ⚠ {p['paper_id']}: 答案 {len(ans)} 条 vs 题目 {len(qs)} 条，需人工核对")
        for i, q in enumerate(qs):
            seq += 1
            # 按「原题号」取答案，而不是按序号——有的来源缺第一页（如福建 2024 缺第 1-3 题）
            try:
                idx = int(q["orig_no"]) - 1
            except (ValueError, KeyError):
                idx = i
            letter = ans[idx] if 0 <= idx < len(ans) else ""
            flags = list(q.get("flags", []))
            if not letter:
                flags.append("缺答案")
            # 选项是插图的题，选项字段本来就为空（内容在 <id>_options.png 里），
            # 不要再报「选项不完整」，否则会把正常情况说成缺陷。
            if "选项为插图" in flags:
                flags = [f for f in flags if f != "选项不完整"]
            elif not all(q.get(c) for c in "ABCD"):
                flags.append("选项不完整")
            items.append({
                "id": f"phy-{seq:04d}",
                "question": q["question"],
                "A": q["A"], "B": q["B"], "C": q["C"], "D": q["D"],
                "answer": letter,
                "answer_index": "ABCD".index(letter) if letter in "ABCD" else None,
                "subject": "physics",
                "explanation": "",
                # 初标时把选项一起喂进去：不少题的考点只在选项里体现
                # （如题干问「判断的主要依据是」，选项才是 响度/音调/音色）
                "domain": guess_domain(" ".join(
                    [q["question"], q["A"], q["B"], q["C"], q["D"]])),
                "topic": "",
                "knowledge_points": [],
                "cognitive": "",
                "has_figure": q["has_figure"],
                "figure_level": q["figure_level"],
                "figure_path": None,
                "source_id": p["source_id"],
                "source_url": p["source_url"],
                "paper": p["title"],
                "year": int(p["year"]),
                "region": p["region"],
                "orig_no": q["orig_no"],
                "page": q["page"],
                "figure_box": q.get("figure_box"),
                "figure_boxes": q.get("figure_boxes", []),
                "options_image": None,
                "collect_date": p["collect_date"],
                "split": "",
                "flags": flags,
            })

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        for it in items:
            fh.write(json.dumps(it, ensure_ascii=False) + "\n")

    csv_path = os.path.splitext(a.out)[0] + ".csv"
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "question", "A", "B", "C", "D", "answer", "explanation"])
        for it in items:
            w.writerow([it["id"], it["question"], it["A"], it["B"],
                        it["C"], it["D"], it["answer"], it["explanation"]])

    clean = sum(1 for it in items if not it["flags"])
    print(f"写入 {len(items)} 题（干净 {clean}，待人工 {len(items) - clean}）")
    print(f"  {a.out}\n  {csv_path}")
    for it in items:
        if it["flags"]:
            print(f"   ! {it['id']} {it['paper'][:16]} 第{it['orig_no']}题 -> {','.join(it['flags'])}")


if __name__ == "__main__":
    main()
