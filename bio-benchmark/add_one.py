"""补 1 道，凑回 1000。

选法：沿用原抽样规则，把被剔除那道所在省份的配额 +1，再用同一个
「省内按年份分层 + 年内部跨卷轮转」的算法取下一道 —— 这样补进来的题
和其余 999 道是同一套规则选出来的，不是随手挑的。

新题同样走完配图 + 知识点标注两道工序。
"""
import hashlib
import json
import os
import random
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'src'))

import build_benchmark as B
import extract_choice as E
import attach_images as A
from schema import Question, ImageRef, validate, infer_image_role
from store import ASSETS, ROOT
from tag_kp import load_tree, tag
from regions import region_code

DATA = os.path.join(HERE, 'data', 'bio_1000.jsonl')
REGION = '湖南'          # 被剔的那道是 2021 湖南


def main():
    pool = [json.loads(l) for l in open(os.path.join(HERE, 'pool.jsonl'),
                                        encoding='utf-8')]
    recs = [json.loads(l) for l in open(DATA, encoding='utf-8')]
    have = {r['item_id'] for r in recs}

    # 已用过的题（按题干+选项指纹），防止补进来一道重复题
    used_keys = set()
    for r in recs:
        used_keys.add(B.re.sub(r'\s+', '', r['stem']) + '||' +
                      '|'.join(sorted(r['options'].values())))

    sub = [q for q in pool if q['region'] == REGION]
    quota = sum(1 for r in recs if r['region'] == REGION) + 1
    rng = random.Random(B.SEED)
    picked = B.pick_for_region(sub, quota, rng)

    def key_of(q):
        return B.re.sub(r'\s+', '', q['stem']) + '||' + \
               '|'.join(sorted(q['options'].values()))

    new = next((q for q in picked if key_of(q) not in used_keys), None)
    if new is None:
        sys.exit('湖南没有可补的题了，换省份')

    seq = max(int(r['item_id'].rsplit('-', 1)[1]) for r in recs) + 1
    item_id = f"BIO-{new['year']}-{region_code(new['region'])}-{seq}"
    while item_id in have:
        seq += 1
        item_id = f"BIO-{new['year']}-{region_code(new['region'])}-{seq}"
    print(f'补入：{item_id}')
    print(f'  原卷：{new["src"]}')
    print(f'  题干：{new["stem"][:70]}')

    q = B.to_question(new, seq)

    # ---- 配图 ----
    src_path = os.path.join(E.ROOT, new['src'])
    if os.path.exists(src_path):
        text, media, z = A.docx_text_media(src_path)
        lines = [l.strip() for l in text.split('\n') if l.strip()]
        got = A.extract_with_images(lines)
        found = next((ph for qq, ph in got if qq['qno'] == new.get('qno')), [])
        saved, seen = [], {}
        for n in found:
            mp = media.get(n)
            if not mp:
                continue
            try:
                data = z.read(mp)
            except KeyError:
                continue
            h = hashlib.sha256(data).hexdigest()
            if h in seen:
                continue
            ext = os.path.splitext(mp)[1].lower() or '.png'
            out_dir = ASSETS / item_id
            out_dir.mkdir(parents=True, exist_ok=True)
            fname = f'img{len(saved) + 1:02d}{ext}'
            (out_dir / fname).write_bytes(data)
            rel = str((out_dir / fname).relative_to(ROOT)).replace('\\', '/')
            saved.append(ImageRef(path=rel, sha256=h, role='image_required',
                                  origin_url=f'{os.path.basename(new["src"])}::{mp}'))
            seen[h] = True
        if saved:
            q.images = saved
            ph = ''.join(f'[[IMG{i}]]' for i in range(1, len(saved) + 1))
            q.stem = (q.stem.rstrip() + ' ' + ph).strip()
            q.image_role = 'image_required'
            for s in ('题干含『如图』但没有图', '题干引用图片-原图未随本数据集提供'):
                while s in q.risk_flags:
                    q.risk_flags.remove(s)
            print(f'  配图 {len(saved)} 张')

    # ---- 知识点 ----
    tree = load_tree()
    tag(q, tree)
    for f in validate(q):
        if f not in q.risk_flags:
            q.risk_flags.append(f)
    print(f'  知识点：{q.grade} / {q.domain} / {q.topic}')
    print(f'  {q.knowledge_points}')

    recs.append(q.to_dict())
    with open(DATA, 'w', encoding='utf-8') as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    print(f'\n主数据集现在 {len(recs)} 道')


if __name__ == '__main__':
    main()
