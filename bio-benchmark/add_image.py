"""人工补图入口（「人负责取用，程序负责加工」）。

用法：
    python add_image.py --item BIO-2019-ZHEJIANG-821 --file D:/截图.png

做四件事：
  1. 图片复制进 assets/{item_id}/imgNN.ext（自动取下一个序号）
  2. 记录 sha256、路径，追加到该题的 images
  3. 题干末尾补上对应的 [[IMGn]] 占位符
  4. 清掉「缺配图」类标记，image_role 置为 image_required

只动目标那一条记录，不重写其余数据。
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'src'))
from schema import Question, ImageRef

DATA = os.path.join(HERE, 'data', 'bio_1000.jsonl')
ASSETS = os.path.join(HERE, 'assets')

STALE_FLAGS = ('题干引用图片-原图未随本数据集提供', '题干含『如图』但没有图')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--item', required=True, help='item_id，如 BIO-2019-ZHEJIANG-821')
    ap.add_argument('--file', required=True, help='要补的图片路径')
    a = ap.parse_args()

    if not os.path.exists(a.file):
        sys.exit(f'找不到图片：{a.file}')

    recs = [json.loads(l) for l in open(DATA, encoding='utf-8')]
    hit = next((r for r in recs if r['item_id'] == a.item), None)
    if not hit:
        sys.exit(f'数据集中没有 {a.item}')

    out_dir = os.path.join(ASSETS, a.item)
    os.makedirs(out_dir, exist_ok=True)
    ext = os.path.splitext(a.file)[1].lower() or '.png'
    used = [f for f in os.listdir(out_dir) if re.match(r'img\d+', f)]
    fname = f'img{len(used) + 1:02d}{ext}'
    shutil.copyfile(a.file, os.path.join(out_dir, fname))

    data = open(os.path.join(out_dir, fname), 'rb').read()
    sha = hashlib.sha256(data).hexdigest()
    rel = f'assets/{a.item}/{fname}'

    imgs = hit.setdefault('images', [])
    n = len(imgs) + 1
    imgs.append({'path': rel, 'sha256': sha, 'role': 'image_required',
                 'origin_url': '人工补录'})
    hit['image_role'] = 'image_required'
    ph = f'[[IMG{n}]]'
    if ph not in hit['stem']:
        hit['stem'] = (hit['stem'].rstrip() + ' ' + ph).strip()
    hit['risk_flags'] = [f for f in hit['risk_flags'] if f not in STALE_FLAGS]

    with open(DATA, 'w', encoding='utf-8') as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')

    q = Question.from_dict(hit)
    print(f'已补图：{a.item}')
    print(f'  {rel}   {len(data)} 字节   sha256={sha[:16]}…')
    print(f'  本题现有图片 {len(q.images)} 张，占位符 {ph}')
    print(f'  剩余标记：{q.risk_flags}')


if __name__ == '__main__':
    main()
