"""第一步：给 bio_1000.jsonl 补知识点标注（规则初标）。

用项目现成的 tag_kp.py + knowledge/bio_kp_tree.yaml。
顺带把 cognitive_level 从 dataclass 默认值改成真判（同一次 tag() 调用完成）。

产出：
  data/bio_1000.jsonl        就地更新（先备份 .pre_tag）
  kp_report.txt                 覆盖体检报告
"""
import os
import re
import sys
import json
import shutil
import collections

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'src'))

from schema import Question
from tag_kp import load_tree, tag, coverage_report, MIN_SCORE, MAX_POINTS

DATA = os.path.join(HERE, 'data', 'bio_1000.jsonl')
BAK = os.path.join(HERE, 'data', 'bio_1000.pre_tag.jsonl.bak')


def main():
    tree = load_tree()
    print(f'知识点树：{len(tree)} 个知识点')

    qs = [Question.from_dict(json.loads(l)) for l in open(DATA, encoding='utf-8')]
    before_level = collections.Counter(q.cognitive_level for q in qs)
    print(f'标注前 cognitive_level：{dict(before_level)}')
    print(f'标注前 有 knowledge_points：{sum(1 for q in qs if q.knowledge_points)}/{len(qs)}')

    for q in qs:
        tag(q, tree)

    rep = coverage_report(qs, tree)

    shutil.copyfile(DATA, BAK) if not os.path.exists(BAK) else None
    with open(DATA, 'w', encoding='utf-8') as f:
        for q in qs:
            f.write(json.dumps(q.to_dict(), ensure_ascii=False) + '\n')

    L = []
    L.append(f'知识点树规模: {len(tree)} 个知识点')
    L.append(f'MIN_SCORE={MIN_SCORE}  MAX_POINTS={MAX_POINTS}')
    L.append('')
    L.append(f"总题数: {rep['total']}")
    L.append(f"未标注(无 topic): {rep['untagged']}  ({rep['untagged']/rep['total']:.1%})")
    L.append('')
    L.append('=== 认知难度 ===')
    for k, v in sorted(rep['by_cognitive_level'].items(), key=lambda kv: -kv[1]):
        L.append(f'  {k}: {v}')
    L.append('')
    L.append('=== 年级分布 ===')
    for k, v in sorted(rep['by_grade'].items(), key=lambda kv: -kv[1]):
        L.append(f'  {k}: {v}')
    L.append('')
    L.append('=== 领域分布 ===')
    dom = collections.Counter(q.domain for q in qs if q.domain)
    for k, v in dom.most_common():
        L.append(f'  {k}: {v}')
    L.append('')
    L.append('=== 主题分布（全部）===')
    tp = collections.Counter(f'{q.domain} / {q.topic}' for q in qs if q.topic)
    for k, v in tp.most_common():
        L.append(f'  {v:>4}  {k}')
    L.append('')
    L.append(f"空白主题数: {rep['empty_topic_count']}")
    if rep['empty_topics']:
        L.append('空白主题:')
        for t in rep['empty_topics']:
            L.append(f'  - {t}')
    L.append('')
    L.append(f"单主题最多: {rep['max_topic_count']}   最少(非零): {rep['min_topic_count']}")
    L.append('')
    L.append('=== 每题知识点个数 ===')
    for k, v in sorted(collections.Counter(len(q.knowledge_points) for q in qs).items()):
        L.append(f'  {k} 个: {v}')

    open(os.path.join(HERE, 'kp_report.txt'), 'w', encoding='utf-8').write('\n'.join(L))
    print('\n'.join(L[:14]))


if __name__ == '__main__':
    main()
