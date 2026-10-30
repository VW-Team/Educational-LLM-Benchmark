"""第三步：导出人工复核队列。

队列构成（并集 235 道 / 23.5%）：
  177  否定式题干-需确认无多解   —— 确认没有第二个可选项
   49  未标注知识点               —— 从候选词里挑，或判定「树上没有」
   10  题干引用图片-原图未随本数据集提供 —— 人工补图
    4  题干含『如图』但没有图
    1  疑似填空题

产出：
  audit/review_queue.html   人读版，配图直接渲染
  audit/review_queue.csv    Excel 版（utf-8-sig，带空的结论列）
"""
import os
import sys
import csv
import html
import json
import collections

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'src'))
from schema import Question
from tag_kp import load_tree

DATA = os.path.join(HERE, 'data', 'bio_1000.jsonl')
AUDIT = os.path.join(HERE, 'audit')

# 复核任务优先级：一道题命中多条时按这个顺序归到主的那个
TASKS = [
    ('疑似填空题', '疑似填空题——确认它确实是选择题，而非填空题混入'),
    ('未标注知识点', '未标注知识点——从候选中挑，或判定「知识点树上没有」'),
    ('题干引用图片-原图未随本数据集提供', '缺配图——需人工从原卷补录'),
    ('题干含『如图』但没有图', '缺配图——需人工从原卷补录'),
    ('配图过小-需确认非装饰图', '配图过小——确认它不是 logo/二维码等装饰图'),
    ('否定式题干-需确认无多解', '否定式题干——确认「不正确/错误的是」只有一个答案'),
]
OTHER = '其他标记'


def candidates(q, tree, topn=5):
    """给出该题得分最高的几个知识点候选，供人工挑。"""
    text = q.stem + ' ' + ' '.join(q.options.values())
    ans = ' '.join(q.options[k] for k in q.answer if k in q.options)
    out = []
    for n in tree:
        s = 0.0
        for kw in n['keywords']:
            c = text.count(kw)
            if c:
                s += len(kw) * c + (len(kw) * 0.5 if kw in ans else 0)
        if s > 0:
            out.append((round(s, 1), n))
    out.sort(key=lambda x: -x[0])
    return out[:topn]


def task_of(q):
    """归到一个主任务。

    ⚠️ 兜底不能写 TASKS[-1] —— 那样任何没在 TASKS 里登记的标记
    （比如后加的「配图过小」）都会掉进最后一组被错标成「否定式题干」。
    """
    if not q.knowledge_points:
        return TASKS[1][0]
    for key, _ in TASKS:
        if key in q.risk_flags:
            return key
    return OTHER


def main():
    tree = load_tree()
    qs = [Question.from_dict(json.loads(l)) for l in open(DATA, encoding='utf-8')]

    queue = [q for q in qs if q.risk_flags or not q.knowledge_points]
    by_task = collections.defaultdict(list)
    for q in queue:
        by_task[task_of(q)].append(q)

    # ---------- CSV ----------
    os.makedirs(AUDIT, exist_ok=True)
    csv_path = os.path.join(AUDIT, 'review_queue.csv')
    with open(csv_path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        # ⚠️ 结论要按「标记」记，不能按「题」记 —— 一道题可能同时带多个待核
        # 标记（实测 8 道同时有「否定式题干」和「配图过小」）。只给一列总结论的话，
        # 复核了其中一个、另一个会被误当成也核过了。
        w.writerow(['item_id', '复核任务', '本题全部标记', '年份', '地区', '题干', '选项',
                    '当前答案', '当前知识点',
                    '候选知识点1', '候选知识点2', '候选知识点3',
                    '复核结论', '已核标记', '改正为', '复核人', '复核日期'])
        for task, _ in TASKS + [(OTHER, '')]:
            for q in by_task.get(task, []):
                cands = [f"{n['point']}({s})" for s, n in candidates(q, tree, 3)] \
                    if task == '未标注知识点' else ['', '', '']
                cands = (cands + ['', '', ''])[:3]
                opts = ' '.join(f'{k}.{v}' for k, v in sorted(q.options.items()))
                w.writerow([q.item_id, task, '；'.join(q.risk_flags),
                            q.exam_year, q.region,
                            q.stem, opts, q.answer, '；'.join(q.knowledge_points),
                            *cands, '', '', '', '', ''])

    # ---------- HTML ----------
    def img_html(q, rel):
        if not q.images:
            return ''
        out = []
        for im in q.images:
            p = rel + im.path
            out.append(f'<img src="{html.escape(p)}" alt="{html.escape(im.path)}">')
        return '<div class="imgs">' + ''.join(out) + '</div>'

    parts = ['''<!doctype html><meta charset="utf-8">
<title>人工复核队列 — bio_1000</title>
<style>
 body{font-family:"Microsoft YaHei",system-ui,sans-serif;max-width:900px;margin:24px auto;
      padding:0 16px;line-height:1.7;color:#222;}
 h1{font-size:22px;border-bottom:2px solid #333;padding-bottom:8px;}
 h2{font-size:18px;margin-top:36px;background:#f0f4f8;padding:8px 12px;border-left:4px solid #4a76a8;}
 .q{border:1px solid #ddd;border-radius:6px;padding:12px 16px;margin:14px 0;background:#fff;}
 .meta{font-size:12px;color:#666;margin-bottom:6px;}
 .id{font-family:Consolas,monospace;background:#eef;padding:1px 6px;border-radius:3px;}
 .stem{font-size:15px;margin:6px 0;}
 .opt{margin:2px 0 2px 18px;font-size:14px;}
 .ans{color:#0a0;font-weight:bold;}
 .exp{font-size:13px;color:#555;background:#fafafa;padding:8px;border-radius:4px;margin-top:8px;}
 .cand{font-size:13px;color:#a50;margin-top:6px;}
 .imgs{margin-top:8px;}
 .imgs img{max-width:100%;border:1px solid #ccc;margin:4px 0;display:block;}
 .tag{display:inline-block;font-size:11px;background:#fde;color:#a06;padding:1px 6px;
      border-radius:3px;margin-left:6px;}
</style>
<h1>人工复核队列 — bio_1000</h1>''']

    parts.append(f'<p>共 <b>{len(queue)}</b> 道（占 1000 道的 '
                 f'{len(queue)/10:.1f}%）。逐条确认后，把结论填进 '
                 f'<code>audit/review_queue.csv</code> 的「复核结论」列。</p>')

    for task, desc in TASKS + [(OTHER, '未在分组表里登记的标记')]:
        items = by_task.get(task, [])
        if not items:
            continue
        parts.append(f'<h2>{task}（{len(items)} 道）</h2><p>{html.escape(desc)}</p>')
        for q in items:
            parts.append('<div class="q">')
            parts.append(f'<div class="meta"><span class="id">{q.item_id}</span> '
                         f'{q.exam_year}年 {html.escape(q.region)} · '
                         f'{html.escape(q.paper_title[:44])}')
            for f in q.risk_flags:
                parts.append(f'<span class="tag">{html.escape(f)}</span>')
            parts.append('</div>')
            parts.append(f'<div class="stem">{html.escape(q.stem)}</div>')
            for k, v in sorted(q.options.items()):
                cls = 'opt ans' if k in q.answer else 'opt'
                parts.append(f'<div class="{cls}">{k}. {html.escape(v)}</div>')
            parts.append(f'<div class="opt">答案：<span class="ans">'
                         f'{html.escape(q.answer)}</span></div>')
            parts.append(img_html(q, '../'))
            if task == '未标注知识点':
                cs = candidates(q, tree, 5)
                if cs:
                    txt = '；'.join(f"{n['point']}（{n['topic']}，{s}分）" for s, n in cs)
                else:
                    txt = '（一个关键词都没命中——大概率是知识点树没有的新内容）'
                parts.append(f'<div class="cand">候选知识点：{html.escape(txt)}</div>')
            if q.explanation:
                parts.append(f'<div class="exp">{html.escape(q.explanation[:320])}</div>')
            parts.append('</div>')

    with open(os.path.join(AUDIT, 'review_queue.html'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(parts))

    print(f'队列 {len(queue)} 道')
    for task, _ in TASKS:
        print(f'  {len(by_task.get(task, [])):>4}  {task}')
    print('→ audit/review_queue.html / .csv')


if __name__ == '__main__':
    main()
