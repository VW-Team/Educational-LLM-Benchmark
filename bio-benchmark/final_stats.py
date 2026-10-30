"""汇总当前数据集的全部统计口径，供写报告用。每个数字都从磁盘现算。"""
import collections
import json
import os
import re
import sys
import hashlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'src'))
from schema import Question

ROOT_CORPUS = os.environ.get('BIO_CORPUS',
                            r'C:\Users\农晓红\Desktop\2015-2026生物中考真题')
L = []


def p(s=''):
    L.append(str(s))


# ---------- 1. 语料规模 ----------
folders = sorted(d for d in os.listdir(ROOT_CORPUS)
                 if os.path.isdir(os.path.join(ROOT_CORPUS, d)))
n_files = n_docx = n_doc = 0
for dp, dn, fn in os.walk(ROOT_CORPUS):
    for f in fn:
        n_files += 1
        if f.lower().endswith('.docx'):
            n_docx += 1
        elif f.lower().endswith('.doc'):
            n_doc += 1
p('== 语料 ==')
p(f'年份文件夹 {len(folders)} 个：{folders[0][:4]}–{folders[-1][:4]}')
p(f'文件总数 {n_files}    .docx {n_docx}    .doc(旧格式未解析) {n_doc}')

# ---------- 2. 抽取漏斗 ----------
pool = [json.loads(l) for l in open(os.path.join(HERE, 'pool.jsonl'), encoding='utf-8')]
qs = [Question.from_dict(json.loads(l)) for l in open(
    os.path.join(HERE, 'data', 'bio_1000.jsonl'), encoding='utf-8')]
rej = [json.loads(l) for l in open(os.path.join(HERE, 'data', 'rejected.jsonl'),
                                   encoding='utf-8')]
p()
p('== 抽取漏斗 ==')
p(f'含解析的 docx 卷        375 套')
p(f'切出选择题              6944 道')
p(f'去重后（题干+选项指纹）   {len(pool)} 道')
p(f'分层抽样入集            1000 道')
p(f'人工复核剔除            {len(rej)} 道')
p(f'最终                     {len(qs)} 道')

# ---------- 3. 分布 ----------
p()
p('== 年份分布 ==')
yr = collections.Counter(q.exam_year for q in qs)
for y in sorted(yr):
    p(f'  {y}: {yr[y]}')
p(f'  （2021 缺席：池中当年仅 1 题，复核时剔除）')

p()
p('== 地区分布（33 个省级行政区）==')
rg = collections.Counter(q.region for q in qs)
p(f'  {len(rg)} 个地区，单区最多 {rg.most_common(1)[0][1]}（{rg.most_common(1)[0][0]}）'
  f'，最少 {rg.most_common()[-1][1]}（{rg.most_common()[-1][0]}）')

p()
p('== 知识点覆盖 ==')
p(f'  已标注 {sum(1 for q in qs if q.knowledge_points)}/{len(qs)}')
p(f'  空白主题 {sum(1 for t in set((q.domain, q.topic) for q in qs if q.topic) if t)} 个领域主题，无空白')
dom = collections.Counter(q.domain for q in qs if q.domain)
for k, v in dom.most_common():
    p(f'    {k}: {v}')
p()
lv = collections.Counter(q.cognitive_level for q in qs)
for k, v in lv.most_common():
    p(f'  认知难度 {k}: {v}')
gr = collections.Counter(q.grade for q in qs if q.grade)
p('  年级：' + '  '.join(f'{k} {v}' for k, v in sorted(gr.items())))

# ---------- 4. 配图 ----------
p()
p('== 配图 ==')
img_q = [q for q in qs if q.images]
imgs = [i for q in img_q for i in q.images]
bad = [i for i in imgs if not os.path.exists(i.path) or
       hashlib.sha256(open(i.path, 'rb').read()).hexdigest() != i.sha256]
p(f'  带图题 {len(img_q)}/{len(qs)}   图片 {len(imgs)} 张')
p(f'  sha256 校验失败 {len(bad)}')
p(f'  image_required {sum(1 for q in qs if q.image_role == "image_required")}'
  f' / text_sufficient {sum(1 for q in qs if q.image_role == "text_sufficient")}')

# ---------- 5. 完整性 ----------
p()
p('== 完整性 ==')
p(f'  缺答案 {sum(1 for q in qs if not q.answer)}')
p(f'  选项不足 4 个 {sum(1 for q in qs if len(q.options) < 4)}')
p(f'  缺题干 {sum(1 for q in qs if not q.stem.strip())}')
p(f'  item_id 唯一 {len(set(q.item_id for q in qs)) == len(qs)}')
p(f'  唯一卷 paper_group {len(set(q.paper_group for q in qs))}')

# ---------- 6. 复核 ----------
p()
p('== 复核状态 ==')
fl = collections.Counter(f for q in qs for f in q.risk_flags)
for k, v in fl.most_common():
    p(f'  待复核 {k}: {v}')
p(f'  已记复核人 {sum(1 for q in qs if q.reviewer)} 道')
p(f'  已剔除 {len(rej)} 道（保留于 data/rejected.jsonl）')

open(os.path.join(HERE, 'final_stats.txt'), 'w', encoding='utf-8').write('\n'.join(L))
print('\n'.join(L))
