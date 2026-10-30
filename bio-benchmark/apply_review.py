"""把 audit/review_queue.csv 里填好的复核结论应用回数据集。

「复核结论」列取值：
    （空）  待复核，不动
    通过    清掉「已核标记」列出的标记；该列为空则清掉本行「复核任务」对应的标记
    剔除    整题不合格 → 移入 data/rejected.jsonl，从主数据集移除

「已核标记」列：分号分隔的标记名。_（要按标记记，不能按题记 —— 一道题可能带多个标记）_

幂等：重复运行不会重复剔除，也不会误清还没核的标记。
"""
import csv
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'src'))

DATA = os.path.join(HERE, 'data', 'bio_1000.jsonl')
REJECTED = os.path.join(HERE, 'data', 'rejected.jsonl')
CSV_PATH = os.path.join(HERE, 'audit', 'review_queue.csv')

TASK_FLAG = {
    '疑似填空题': '疑似填空题',
    '未标注知识点': None,            # 这个任务不是清标记，是补知识点
    '题干引用图片-原图未随本数据集提供': '题干引用图片-原图未随本数据集提供',
    '题干含『如图』但没有图': '题干含『如图』但没有图',
    '配图过小-需确认非装饰图': '配图过小-需确认非装饰图',
    '否定式题干-需确认无多解': '否定式题干-需确认无多解',
}


def main():
    with open(CSV_PATH, encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))

    decisions = [r for r in rows if (r.get('复核结论') or '').strip()]
    if not decisions:
        sys.exit('CSV 里还没有填任何「复核结论」')

    recs = [json.loads(l) for l in open(DATA, encoding='utf-8')]
    by_id = {r['item_id']: r for r in recs}

    rejected, cleared, fixed = [], 0, 0
    for r in decisions:
        iid = r['item_id'].strip()
        verd = r['复核结论'].strip()
        q = by_id.get(iid)
        if not q:
            continue

        if verd == '剔除':
            rejected.append(q)
            del by_id[iid]
            continue

        if verd == '通过':
            marks = [m.strip() for m in
                     re.split(r'[;；]', r.get('已核标记') or '') if m.strip()]
            if not marks:
                tf = TASK_FLAG.get(r['复核任务'].strip())
                marks = [tf] if tf else []
            for m in marks:
                while m in q['risk_flags']:
                    q['risk_flags'].remove(m)
                    cleared += 1

        # 未标注知识点：人工填了「改正为」就补上
        fix = (r.get('改正为') or '').strip()
        if fix and r['复核任务'].strip() == '未标注知识点':
            q['knowledge_points'] = [x.strip() for x in re.split(r'[;；]', fix) if x.strip()]
            fixed += 1

        # reviewer / review_date 只在「整题核完」时才记 ——
        # 一道题带两个标记、只核了一个就记上复核人和日期，会让人误以为整题已核。
        if not q['risk_flags']:
            if r.get('复核人', '').strip():
                q['reviewer'] = r['复核人'].strip()
            if r.get('复核日期', '').strip():
                q['review_date'] = r['复核日期'].strip()

    # 剔除的写进 rejected.jsonl（保留原记录，不直接销毁）
    if rejected:
        seen = set()
        if os.path.exists(REJECTED):
            for l in open(REJECTED, encoding='utf-8'):
                seen.add(json.loads(l)['item_id'])
        with open(REJECTED, 'a', encoding='utf-8') as f:
            for q in rejected:
                if q['item_id'] in seen:
                    continue
                q['status'] = 'rejected'
                f.write(json.dumps(q, ensure_ascii=False) + '\n')

    with open(DATA, 'w', encoding='utf-8') as f:
        for q in recs:
            if q['item_id'] in by_id:
                f.write(json.dumps(q, ensure_ascii=False) + '\n')

    print(f'剔除 {len(rejected)} 道（已移入 data/rejected.jsonl）')
    print(f'清除标记 {cleared} 处')
    print(f'补知识点 {fixed} 道')
    print(f'主数据集剩 {len(by_id)} 道')


if __name__ == '__main__':
    main()
