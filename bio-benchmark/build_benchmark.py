"""从 pool.jsonl 选 1000 道，落成 schema.Question 格式。

选样规则：
  1. 剔除「选项本身是图片」的题（切出来是 A./B./C./D. 空值）—— 纯文本模型无意义
  2. 按省份分层配额（大省截断、小省全收），总额 1000
  3. 省份内部：跨卷轮转抽取，年份尽量铺开
可复现：固定随机种子。
"""
import os
import re
import sys
import json
import random
import hashlib
import collections

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'src'))

from schema import Question, ImageRef, validate, infer_image_role
from regions import region_code

TARGET = 1000
SEED = 20261013
OUT = os.path.join(HERE, 'data', 'bio_1000.jsonl')


def load_pool():
    with open(os.path.join(HERE, 'pool.jsonl'), encoding='utf-8') as f:
        return [json.loads(l) for l in f]


def allocate(counts, target):
    """配额分配：池子小的一方全收，余量在其余之间均分。

    counts: {键: 该键可用题数}
    """
    remaining = {k: v for k, v in counts.items() if v > 0}
    alloc, budget = {}, target
    while remaining:
        per = budget / len(remaining)
        small = {p: n for p, n in remaining.items() if n <= per}
        if not small:
            # 均分余量，余数给题多的省
            order = sorted(remaining, key=lambda p: -remaining[p])
            base, extra = divmod(budget, len(remaining))
            for i, p in enumerate(order):
                alloc[p] = base + (1 if i < extra else 0)
            break
        for p, n in small.items():
            alloc[p] = n
            budget -= n
            del remaining[p]
    return alloc


def clean_only(pool_r):
    return [q for q in pool_r
            if all((v or '').strip() for v in q['options'].values())]


def _round_robin_papers(pool_y, quota, rng):
    """同一年内：跨卷轮转抽，每卷先取题号靠前的，尽量摊到多套卷。"""
    bypaper = collections.defaultdict(list)
    for q in pool_y:
        bypaper[q['paper']].append(q)
    papers = sorted(bypaper)
    rng.shuffle(papers)
    for p in papers:
        bypaper[p].sort(key=lambda q: q.get('qno') or 0)

    out, i = [], 0
    while len(out) < quota and any(bypaper[p] for p in papers):
        p = papers[i % len(papers)]
        if bypaper[p]:
            out.append(bypaper[p].pop(0))
        i += 1
    return out


def pick_for_region(pool_r, quota, rng):
    """省内两级分层：先按年份均分，再在年份内跨卷轮转。

    ⚠️ 只按「省份」分层不够 —— 大省的卷子高度集中在 2022（山东 2022 卷特别多），
    第一版直接按卷轮转，结果 2022 独占全集的 33%。省份内部也要铺开年份。
    """
    clean = clean_only(pool_r)
    byyear = collections.defaultdict(list)
    for q in clean:
        byyear[q['year']].append(q)

    counts = {y: len(v) for y, v in byyear.items()}
    year_alloc = allocate(counts, quota)

    out = []
    for y in sorted(byyear):
        n = year_alloc.get(y, 0)
        if n:
            out += _round_robin_papers(byyear[y], n, rng)
    # 某年池子不足配额时补不回，返回实际拿到的
    return out


def to_question(q, seq):
    src = q['src']
    stem = q['stem'].strip()
    item_id = f"BIO-{q['year']}-{region_code(q['region'])}-{seq:03d}"

    paper_group = 'PG-' + hashlib.sha1(q['paper'].encode('utf-8')).hexdigest()[:10]
    stem_h = hashlib.sha1(re.sub(r'\s+', '', stem).encode('utf-8')).hexdigest()[:10]

    refers_img = bool(re.search(r'如图|下图|上图|图中', stem))
    imgs = []
    role = 'image_required' if refers_img else 'text_sufficient'

    flags = []
    if refers_img:
        flags.append('题干引用图片-原图未随本数据集提供')
    if not any((v or '').strip() for v in q['options'].values()):
        flags.append('选项为图片')

    obj = Question(
        item_id=item_id,
        source_id='SRC-JINGPIN',
        source_url='',
        source_type='question_bank',
        crawl_date='2026-10-13',
        exam_year=int(q['year']),
        region=q['region'],
        paper_title=src.split(os.sep)[-1].replace('.docx', ''),
        provenance=f'学科网「精品解析」文档（用户本地留存）：{src}',
        original_qno=q.get('qno'),
        stem=stem,
        options={k: (v or '').strip() for k, v in q['options'].items()},
        answer=q['answer'],
        explanation=q['explanation'],
        question_type='single_choice',
        subject='生物',
        images=imgs,
        image_role=role,
        dedup_group='DG-' + stem_h,
        paper_group=paper_group,
        risk_flags=flags,
        status='candidate',
        extraction_method='docx',
    )
    # 跑一遍项目的校验器，把规则命中的标记合并进去
    for f in validate(obj):
        if f not in obj.risk_flags:
            obj.risk_flags.append(f)
    obj.image_role = infer_image_role(obj) if obj.images else role
    return obj


if __name__ == '__main__':
    rng = random.Random(SEED)
    pool = load_pool()
    alloc = allocate(collections.Counter(q['region'] for q in pool), TARGET)

    picked = []
    for region, quota in sorted(alloc.items(), key=lambda kv: -kv[1]):
        sub = [q for q in pool if q['region'] == region]
        picked += pick_for_region(sub, quota, rng)

    # 小省的净化池可能不够配额（西藏/青海/宁夏/台湾/天津 全收也凑不齐），
    # 用各省的剩余题补到 TARGET，避免最终产量差几道。
    if len(picked) < TARGET:
        used = {q['key'] for q in picked}
        leftover = collections.defaultdict(list)
        for q in pool:
            if q['key'] in used:
                continue
            if not all((v or '').strip() for v in q['options'].values()):
                continue
            leftover[q['region']].append(q)
        regions = sorted(leftover, key=lambda r: -len(leftover[r]))
        i = 0
        while len(picked) < TARGET and any(leftover[r] for r in regions):
            r = regions[i % len(regions)]
            if leftover[r]:
                picked.append(leftover[r].pop(0))
            i += 1

    # 全局重排，避免同省份连号
    rng.shuffle(picked)

    items = [to_question(q, i + 1) for i, q in enumerate(picked)]

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        for it in items:
            f.write(json.dumps(it.to_dict(), ensure_ascii=False) + '\n')

    # ---- 报告 ----
    L = [f'配额分配（合计 {sum(alloc.values())}）']
    for r, n in sorted(alloc.items(), key=lambda kv: -kv[1]):
        have = sum(1 for q in pool if q['region'] == r)
        L.append(f'  {r}: 抽 {n} / 池中 {have}' + ('  ← 全收' if n == have else ''))
    L.append('')
    L.append(f'实际产出 {len(items)} 道')
    yr = collections.Counter(it.exam_year for it in items)
    L.append('年份分布: ' + '  '.join(f'{y}:{yr[y]}' for y in sorted(yr)))
    L.append(f'唯一卷数(paper_group): {len(set(it.paper_group for it in items))}')
    fl = collections.Counter(f for it in items for f in it.risk_flags)
    L.append('')
    L.append('风险标记分布:')
    for f, n in fl.most_common():
        L.append(f'  {n:>5}  {f}')
    ir = collections.Counter(it.image_role for it in items)
    L.append('')
    L.append('image_role: ' + str(dict(ir)))
    L.append('text_sufficient 子集（纯文本模型可评）: '
             f'{sum(1 for it in items if it.image_role == "text_sufficient")}')
    open(os.path.join(HERE, 'benchmark_report.txt'), 'w', encoding='utf-8').write('\n'.join(L))
    print('ok', len(items))
