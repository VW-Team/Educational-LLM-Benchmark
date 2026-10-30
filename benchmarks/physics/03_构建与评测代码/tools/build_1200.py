#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""从本地教辅/真题库里分层抽样出 1200 道单选题。

设计要点：
  · 去重：题干+选项归一化后哈希；同一道题在多份卷子里反复出现时只留一条。
  · 分层：真题 / 教辅 按 35% : 65% 配比；教辅内部按 八上 / 八下 / 九全 均分。
  · 地区均衡：真题按省市配额，单省市封顶，目标覆盖 ≥16 个省级行政区。
  · 轮转取题：每个分层内按文件轮流取，避免单份卷子贡献过多。

用法：python build_1200.py <out.jsonl> [--total 1200] [--real-ratio 0.35]
"""

import argparse
import hashlib
import json
import os
import re
import sys
from collections import defaultdict, OrderedDict

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(BASE, "_work")
STEP1 = os.path.join(WORK, "step1_docx")

# 各抽取产物 → (板块, 年级)
SOURCES = [
    ("docx_zhenti.jsonl", "真题", ""),
    ("docx_8年级上册物理试题.jsonl", "教辅", "八年级上"),
    ("docx_8年级下册物理试题.jsonl", "教辅", "八年级下"),
    ("docx_9年级上下册物理试题及中考真题__人教版物理九年级全一册__单元试卷_092份_.jsonl", "教辅", "九年级"),
    ("docx_9年级上下册物理试题及中考真题__人教版物理九年级全一册__课时练习_240份_.jsonl", "教辅", "九年级"),
]

STRIP = re.compile(r"[\s，。、；：？！“”‘’（）()\[\]【】,.．:;?!/\\|\-—_*#]+")
YEAR = re.compile(r"(20\d{2})")
REGION = re.compile(r"(20\d{2})\s*年\s*(.+?)(?:中考|初中学业|学业水平)")
CAP_PER_FILE = {"真题": 6, "教辅": 4}
CAP_PER_REGION = 30
# 省份归一：真题按「地市」标注，但配额要按「省」管，否则四川十几个地市加起来会一家独大
PROVINCES = ["北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江",
             "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
             "广东", "广西", "海南", "四川", "贵州", "云南", "西藏", "陕西", "甘肃",
             "青海", "宁夏", "新疆", "内蒙古"]
# 文本抽取会丢公式/数值，导致选项残缺（如「A. 野兔快速奔跑的速度为」）。
# 这类残题直接剔除，不能靠猜补回去。
BAD_TAIL = re.compile(r"[为是约到得下了的]$")
MIN_OPT_LEN = 2


def province_of(region: str) -> str:
    for p in PROVINCES:
        if region.startswith(p):
            return p
    return region


def usable(r) -> bool:
    """判断一道题在文本层面是否完整。丢公式/丢数值的残题在这里被拦下。"""
    # 选项本身是插图的题（A–D 为空、图在 options_image 里）是合法的，不能当残题删掉
    if r.get("options_image"):
        return len(r["question"].strip()) >= 6
    # 题干写了「如图」但段落区间里根本没有图 —— 对多模态评测来说这题不可答，剔除
    if r.get("figure_missing"):
        return False
    opts = [r[c] for c in "ABCD"]
    for o in opts:
        o = o.strip()
        if len(o) < MIN_OPT_LEN:
            return False
        if BAD_TAIL.search(o):
            return False
        if re.fullmatch(r"[\s.．、,，;；:：]+", o):
            return False
    q = r["question"].strip()
    if len(q) < 6 or BAD_TAIL.search(q) and len(q) < 12:
        return False
    # 四个选项完全一样，说明抽取错位
    if len(set(norm(o) for o in opts)) < 3:
        return False
    return True


def norm(s: str) -> str:
    return STRIP.sub("", s or "").lower()


def key_of(r) -> str:
    return hashlib.md5(
        (norm(r["question"]) + "|" + "|".join(norm(r[c]) for c in "ABCD")).encode()
    ).hexdigest()


def region_of(src: str, year_dir: str) -> str:
    m = REGION.search(src)
    if m:
        return m.group(2).strip()
    # 退而求其次：取目录名
    p = year_dir.split(os.sep)
    if len(p) >= 2:
        return re.sub(r"^20\d{2}", "", p[1]).strip() or p[1]
    return "未知地区"


def year_of(src: str) -> str:
    m = YEAR.search(src)
    return m.group(1) if m else ""


def load():
    buckets = defaultdict(list)          # (板块, 年级) -> [rec]
    for fname, kind, grade in SOURCES:
        path = os.path.join(STEP1, fname)
        if not os.path.exists(path):
            print(f"  ! 缺文件 {fname}", file=sys.stderr)
            continue
        n = 0
        for line in open(path, encoding="utf-8"):
            if not line.strip():
                continue
            r = json.loads(line)
            r["kind"] = kind
            r["grade"] = grade
            r["year"] = year_of(r["src_file"])
            r["region"] = region_of(r["src_file"], r["src_file"]) if kind == "真题" else "人教版教辅"
            buckets[(kind, grade)].append(r)
            n += 1
        print(f"  {fname[:52]:<54} {n:>5} 题  [{kind} {grade}]")
    return buckets


def dedup(rows):
    """先按题干+选项精确去重，再按题干单独去重（同一题换选项顺序视为重复）。"""
    seen_key, seen_stem, out = set(), set(), []
    for r in rows:
        if not usable(r):
            continue
        k = key_of(r)
        s = hashlib.md5(norm(r["question"]).encode()).hexdigest()
        if k in seen_key or s in seen_stem:
            continue
        seen_key.add(k)
        seen_stem.add(s)
        out.append(r)
    return out


def rotate_sample(rows, quota, per_file_cap):
    """按文件轮转取题：每一轮每个文件最多取 1 道，直到凑够配额或取完。"""
    by_file = OrderedDict()
    for r in rows:
        by_file.setdefault(r["src_file"], []).append(r)
    for v in by_file.values():
        v.sort(key=lambda r: int(r["orig_no"]) if str(r["orig_no"]).isdigit() else 0)
    taken, idx = [], {f: 0 for f in by_file}
    counts = defaultdict(int)
    progress = True
    while len(taken) < quota and progress:
        progress = False
        for f, items in by_file.items():
            if len(taken) >= quota:
                break
            if counts[f] >= per_file_cap:
                continue
            i = idx[f]
            while i < len(items) and items[i] in taken:
                i += 1
            idx[f] = i
            if i < len(items):
                taken.append(items[i])
                counts[f] += 1
                idx[f] = i + 1
                progress = True
    return taken


def sample_real(rows, quota, pref_counts=None):
    """真题：按「省」管配额、按「市」轮转取题，既均衡又保多样性。

    只按地市轮转会让地市多的省份（如四川十几个市）总量一家独大，
    所以外层按省配额，内层在该省的各个地市之间轮转。
    """
    by_prov = defaultdict(lambda: defaultdict(list))
    for r in rows:
        by_prov[province_of(r["region"])][r["region"]].append(r)
    for cities in by_prov.values():
        for v in cities.values():
            v.sort(key=lambda r: (r["year"], r["src_file"]))
    pref_counts = pref_counts or {}
    n_prov = max(1, len(by_prov))
    # 单省封顶取「平均每省配额 × 1.6」，既允许题源多的省份多出一点，
    # 又不至于让地市多的省一家独大
    cap_prov = max(16, int(round(quota / n_prov * 1.6)))
    # 已从官网来源纳入的省份要扣减配额，否则福建这类会叠加超限
    cap_prov = {p: max(0, cap_prov - pref_counts.get(p, 0)) for p in by_prov}
    # 全局按地市轮转（不是按省），这样每个地市机会均等
    flat = [(p, c) for p, cities in by_prov.items() for c in cities]
    idx = {c: 0 for _, c in flat}
    out, used = [], defaultdict(int)
    progress = True
    while len(out) < quota and progress:
        progress = False
        for prov, city in flat:
            if len(out) >= quota:
                break
            if used[prov] >= cap_prov[prov]:
                continue
            items = by_prov[prov][city]
            i = idx[city]
            if i >= len(items):
                continue
            out.append(items[i])
            idx[city] = i + 1
            used[prov] += 1
            progress = True
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--total", type=int, default=1200)
    ap.add_argument("--real-ratio", type=float, default=0.35)
    ap.add_argument("--prefer", default="", help="优先纳入的既有记录（有官网链接的那批）")
    a = ap.parse_args()

    print("读取抽取结果：")
    buckets = load()
    print("去重：")
    deduped = {}
    for k, v in buckets.items():
        d = dedup(v)
        deduped[k] = d
        print(f"  {str(k):<24} {len(v):>5} → {len(d):>5}（去重 {len(v) - len(d)}）")

    n_real = int(a.total * a.real_ratio)
    n_edu = a.total - n_real
    picked, pref_keys = [], set()
    if a.prefer and os.path.exists(a.prefer):
        pref = []
        for line in open(a.prefer, encoding="utf-8"):
            if not line.strip():
                continue
            r = json.loads(line)
            if not usable(r):
                continue
            pref.append({
                "orig_no": r.get("orig_no", ""), "question": r["question"],
                "A": r["A"], "B": r["B"], "C": r["C"], "D": r["D"],
                "answer": r["answer"], "has_formula": False,
                "src_file": f"[官网] {r.get('paper','')}",
                "kind": "真题", "grade": "",
                "year": str(r.get("year", "")),
                "region": r.get("region", ""),
                "source_url": r.get("source_url", ""),
                "figure_path": r.get("figure_path"),
                "options_image": r.get("options_image"),
                "figure_level": r.get("figure_level", "none"),
                "has_figure": bool(r.get("figure_path") or r.get("options_image")),
                "tier": "①教育行政部门/考试机构官网",
            })
            pref_keys.add(key_of(r))
            pref_keys.add(hashlib.md5(norm(r["question"]).encode()).hexdigest())
        # 这批有可核验的官网链接，优先纳入
        picked += pref
        print(f"优先纳入官网来源 {len(pref)} 题")

    real = deduped.get(("真题", ""), [])
    real = [r for r in real
            if key_of(r) not in pref_keys
            and hashlib.md5(norm(r["question"]).encode()).hexdigest() not in pref_keys]
    from collections import Counter as _C
    pref_prov = _C(province_of(r["region"]) for r in picked)
    add = sample_real(real, max(0, n_real - len(picked)), pref_prov)
    picked += add
    print(f"真题抽取 {len(add)} 题，合计 {len(picked)}，覆盖省份 "
          f"{len({province_of(r['region']) for r in picked})} 个")

    grades = ["八年级上", "八年级下", "九年级"]
    per_grade = n_edu // len(grades)
    for g in grades:
        rows = deduped.get(("教辅", g), [])
        got = rotate_sample(rows, per_grade, CAP_PER_FILE["教辅"])
        picked += got
        print(f"教辅 {g:<6} 抽 {len(got)} 题（池 {len(rows)}）")

    # 配额不足时从剩余池补齐
    if len(picked) < a.total:
        have = {id(r) for r in picked}
        rest = [x for k, v in deduped.items() if k[0] == "教辅" for x in v if id(x) not in have]
        picked += rotate_sample(rest, a.total - len(picked), CAP_PER_FILE["教辅"] + 2)
        print(f"补齐 {len(picked)} 题")

    for i, r in enumerate(picked, 1):
        r["id"] = f"phy-{i:04d}"

    # 官网来源那批的图是按它自己的临时 id 裁的；这里 id 重新编号后要把图片改名对齐，
    # 否则一旦有记录被过滤掉，后面的图就会整体错位。
    assets = os.path.join(BASE, "assets")
    for r in picked:
        if not r.get("figure_path"):
            continue
        old = os.path.basename(r["figure_path"])
        new = f"{r['id']}{os.path.splitext(old)[1]}"
        if old == new:
            continue
        src, dst = os.path.join(assets, old), os.path.join(assets, new)
        if os.path.exists(src) and not os.path.exists(dst):
            import shutil
            shutil.copy2(src, dst)
        r["figure_path"] = f"assets/{new}"

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        for r in picked:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    from collections import Counter
    print(f"\n写入 {len(picked)} 题 → {a.out}")
    print("  来源:", dict(Counter(r["kind"] for r in picked)))
    print("  年级:", dict(Counter(r["grade"] or "真题(待标)" for r in picked)))
    real_p = [r for r in picked if r["kind"] == "真题"]
    print("  真题覆盖省份:", len({province_of(r["region"]) for r in real_p}))
    print("  真题按省分布:", Counter(province_of(r["region"]) for r in real_p).most_common())
    print("  真题按地市数:", len({r["region"] for r in real_p}))


if __name__ == "__main__":
    main()
