"""从语料里抽出全部选择题，去重，统计可用池。

产出 pool.jsonl（每题带 year/region/paper 元信息），供选样脚本使用。
"""
import os
import re
import sys
import json
import collections
import difflib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import extract_choice as E

PROV = ['云南', '四川', '山东', '广东', '广西', '江苏', '江西', '河北', '河南', '湖北',
        '湖南', '甘肃', '福建', '辽宁', '黑龙江', '吉林', '内蒙古', '山西', '陕西',
        '安徽', '浙江', '北京', '上海', '天津', '重庆', '贵州', '海南', '宁夏',
        '青海', '西藏', '新疆', '台湾']


def region_of(name):
    for p in PROV:
        if p in name:
            return p
    return '其他'


def norm_stem(s):
    s = re.sub(r'[\s　]+', '', s)
    s = re.sub(r'[（(]\s*[）)]', '', s)          # 答题括号
    s = re.sub(r'[，。、；：？！,.;:?!\-—～~_""\'\'（）()]', '', s)
    return s


def paper_key(name):
    """文件名 → 卷标识：去扩展名、去下载序号、去（原卷版/解析版）等后缀。"""
    n = re.sub(r'\.docx?$', '', name, flags=re.I)
    n = re.sub(r'^\d{6,}', '', n)
    n = re.sub(r'^精品解析[：:]\s*', '', n)
    n = re.sub(r'^精品教师卷[：:]?\s*', '', n)
    n = re.sub(r'[（(](原卷版|解析版|教师卷|含答案解析?|含解析|word版?|精编word版)[)）]', '', n)
    n = re.sub(r'[\s_\-—－]+', '', n)
    return n


def collect():
    items = []
    for dp, dn, fn in os.walk(E.ROOT):
        year_dir = os.path.relpath(dp, E.ROOT).split(os.sep)[0]
        y = year_dir[:4]
        for f in fn:
            if not f.endswith('.docx'):
                continue
            p = os.path.join(dp, f)
            try:
                t = E.docx_text(p)
            except Exception:
                continue
            if len(re.findall(r'【答案】', t)) < 5:
                continue
            try:
                qs = E.extract(p)
            except Exception:
                continue
            reg = region_of(f)
            pk = paper_key(f)
            for q in qs:
                d = dict(q)
                d['year'] = y
                d['region'] = reg
                d['paper'] = pk
                d['src'] = os.path.relpath(p, E.ROOT)
                d['key'] = norm_stem(q['stem']) + '||' + '|'.join(
                    sorted((v or '').strip() for v in q['options'].values()))
                items.append(d)
    return items


def dedup(items):
    """两级去重：完全同 key → 近重复（题干相似 ≥0.95 且选项集合相同）。"""
    by_key = {}
    for it in items:
        by_key.setdefault(it['key'], []).append(it)

    reps = []
    for k, group in by_key.items():
        # 同 key 的取「来源最优」的一条：优先年份新、优先题干无图
        group.sort(key=lambda x: (x['year'], len(x['src'])))
        reps.append(group[0])
        for extra in group[1:]:
            reps[-1].setdefault('dups', []).append(extra['src'])

    # 近重复
    out, buckets = [], collections.defaultdict(list)
    for it in reps:
        stem = it['key'].split('||')[0]
        opts = it['key'].split('||')[1]
        hit = None
        for other in buckets[opts]:
            a, b = stem[:200], other['key'].split('||')[0][:200]
            if abs(len(a) - len(b)) > max(len(a), len(b)) * 0.15:
                continue
            if difflib.SequenceMatcher(None, a, b).ratio() >= 0.95:
                hit = other
                break
        if hit:
            hit.setdefault('dups', []).append(it['src'])
        else:
            buckets[opts].append(it)
            out.append(it)
    return out


if __name__ == '__main__':
    items = collect()
    uniq = dedup(items)
    with open('pool.jsonl', 'w', encoding='utf-8') as f:
        for it in uniq:
            f.write(json.dumps(it, ensure_ascii=False) + '\n')

    L = [f'抽出 {len(items)} 道 → 去重后 {len(uniq)} 道', '']
    L.append('=== 年份 × 去重后题数 ===')
    yr = collections.Counter(it['year'] for it in uniq)
    for y in sorted(yr):
        L.append(f'  {y}: {yr[y]}')
    L.append('')
    L.append('=== 地区 × 去重后题数 ===')
    rg = collections.Counter(it['region'] for it in uniq)
    for r, n in rg.most_common():
        L.append(f'  {r}: {n}')
    L.append('')
    empty = sum(1 for it in uniq if any(not (v or '').strip() for v in it['options'].values()))
    L.append(f'含空选项(图像选项)的题: {empty}')
    L.append(f'唯一卷数: {len(set(it["paper"] for it in uniq))}')
    open('pool_report.txt', 'w', encoding='utf-8').write('\n'.join(L))
    print('ok', len(items), '->', len(uniq))
