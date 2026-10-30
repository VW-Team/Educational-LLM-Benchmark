"""验收第一步：扩词+降阈值后，标注准不准、空白主题是不是真的空。"""
import os
import sys
import json
import random
import collections

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'src'))
from schema import Question

qs = [Question.from_dict(json.loads(l)) for l in open(
    os.path.join(HERE, 'data', 'bio_1000.jsonl'), encoding='utf-8')]

L = []
# 1) 空白主题：top-1 为空，但 knowledge_points 里可能出现过
allpts = collections.Counter(p for q in qs for p in q.knowledge_points)
L.append('=== 「生物的变异」相关知识点出现次数（任意位次）===')
for k, v in allpts.items():
    if '变异' in k or '遗传' in k:
        L.append(f'  {v:>4}  {k}')
L.append('')

# 2) 未标注的 45 道
un = [q for q in qs if not q.knowledge_points]
L.append(f'=== 仍未标注 {len(un)} 道 ===')
for q in un:
    L.append(f'  {q.stem[:88]}')
L.append('')

# 3) 人工抽检：随机 25 道，看标注对不对
random.seed(17)
L.append('=== 抽检 25 道（看标注准不准）===')
for q in random.sample(qs, 25):
    L.append(f"[{q.item_id}] {q.grade} / {q.domain} / {q.topic}")
    L.append(f"    知识点: {q.knowledge_points}")
    L.append(f"    题干: {q.stem[:88]}")

open(os.path.join(HERE, 'kp_verify.txt'), 'w', encoding='utf-8').write('\n'.join(L))
print('ok')
