"""给 bio_1000.jsonl 的题挂配图。

docx 的图片内嵌在 word/media/，drawing 元素就在段落流里 ——
所以能定位图片在题干/选项中的**确切位置**，比 OCR 路线（只能把占位符
追加到题干末尾）精确得多。位置以 [[IMGn]] 占位符写回题干。

不重新抽样：严格复刻 extract() 的切块逻辑，只把文本换成带占位符的版本，
按 (源文件, 题号) 对齐到已冻结的 1000 道。
"""
import os
import re
import sys
import json
import html
import hashlib
import zipfile
import collections

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'src'))
import extract_choice as E
from store import ASSETS, ROOT

DATA = os.path.join(HERE, 'data', 'bio_1000.jsonl')
IMG_TAG = re.compile(r'<(?:a:blip|v:imagedata)\b[^>]*>')
RID = re.compile(r'r:(?:embed|id|link)="([^"]+)"')
PH = re.compile(r'\[\[IMG(\d+)\]\]')

# 曾用「小于 3000 字节就当装饰图丢掉」来滤 logo/二维码。
# ⚠️ 这是错的：简单的示意图本来就只有 1~3 KB ——
# 实测把「食物网图」(2191B)、「植物分类地位图」(1557B)、
# 「显微镜视野图」(484B) 全当装饰图误杀了，1000 道里 8 道因此缺图。
# 按项目原则「宁可标记，不能静默丢弃」：一律入库，只是过小的打个标记交人工看。
MIN_BYTES = 0             # 不再按大小丢弃
SUSPICIOUS_BYTES = 1200   # 低于此的挂标记，不丢


def docx_text_media(p):
    """返回 (带 [[IMGn]] 占位符的文本, {n: zip 内 media 路径}, ZipFile)。"""
    z = zipfile.ZipFile(p)
    rels = z.read('word/_rels/document.xml.rels').decode('utf-8')
    rid2tgt = dict(re.findall(r'Id="([^"]+)"[^>]*?Target="([^"]+)"', rels))
    xml = z.read('word/document.xml').decode('utf-8')

    media, counter = {}, [0]

    def repl(m):
        rid_m = RID.search(m.group(0))
        if not rid_m:
            return ''
        tgt = rid2tgt.get(rid_m.group(1), '')
        if not tgt.startswith('media/'):
            return ''                       # 外链图（r:link）不管
        counter[0] += 1
        media[counter[0]] = 'word/' + tgt
        return f'[[IMG{counter[0]}]]'

    xml = IMG_TAG.sub(repl, xml)
    xml = xml.replace('<w:tab/>', '\n').replace('<w:tab />', '\n')
    xml = re.sub(r'</w:(p|tr)>', '\n', xml)
    xml = re.sub(r'</w:tc>', '\n', xml)
    text = html.unescape(re.sub(r'<[^>]+>', '', xml)).replace(' ', ' ')
    return text, media, z


def extract_with_images(lines):
    """复刻 E.extract() 的流程，额外回收「每道题占了哪些 [[IMGn]]」。"""
    sec_start, ans_map = E.find_answer_section(lines)

    def phs_of(q):
        """只认题干+选项区里的占位符，解析正文里的插图不算。"""
        zone = '\n'.join(q.get('content') or [])
        return [int(x) for x in PH.findall(zone)]

    out = []
    if ans_map:
        body = '\n'.join(lines[:sec_start])
        for ordn, blk in enumerate(E.split_blocks(body), 1):
            q = E.parse_block(blk)
            a, e = ans_map.get(ordn, ('', ''))
            q['answer'], q['explanation'], q['qno'] = a, e, ordn
            if (len(q['answer']) == 1 and len(q['options']) >= 4
                    and len(q['stem']) >= 8):
                out.append((q, phs_of(q)))
        return out

    for blk in E.split_blocks('\n'.join(lines)):
        q = E.parse_block(blk)
        if (q['answer'] and len(q['answer']) == 1
                and len(q['options']) >= 4 and len(q['stem']) >= 8):
            out.append((q, phs_of(q)))
    return out


def src_of(rec):
    m = re.split(r'）：', rec.get('provenance', ''), maxsplit=1)
    return m[1] if len(m) > 1 else ''


def strip_ph(s):
    """去掉占位符 + 归一空白。占位符被摘掉后会残留空格，不归一化会误判成「题干不一致」。"""
    return re.sub(r'\s+', '', PH.sub('', s))


def tidy(s):
    return re.sub(r'\s+', ' ', s).strip()


def main():
    records = [json.loads(l) for l in open(DATA, encoding='utf-8')]
    by_src = collections.defaultdict(list)
    for r in records:
        by_src[src_of(r)].append(r)

    st = collections.Counter()
    for src, recs in by_src.items():
        path = os.path.join(E.ROOT, src)
        if not os.path.exists(path):
            st['源文件缺失'] += len(recs)
            continue
        try:
            text, media, z = docx_text_media(path)
        except Exception as e:
            st[f'解析失败:{type(e).__name__}'] += len(recs)
            continue

        lines = [l.strip() for l in text.split('\n') if l.strip()]
        got = extract_with_images(lines)

        by_qno = collections.defaultdict(list)
        for r in recs:
            by_qno[r.get('original_qno')].append(r)

        for q, phs in got:
            targets = by_qno.get(q['qno'])
            if not targets:
                st['题号对不上'] += 1
                continue
            if not phs:
                continue
            # 安全闸门：占位符剥掉后题干必须与已冻结的记录一致，否则不覆盖
            ok = [t for t in targets if strip_ph(q['stem']) == strip_ph(t['stem'])]
            if not ok:
                st['题干不一致-拒绝覆盖'] += 1
                continue

            saved, seen, remap = [], {}, {}
            has_small = False
            for n in phs:
                mpath = media.get(n)
                if not mpath:
                    remap[n] = None
                    continue
                try:
                    data = z.read(mpath)
                except KeyError:
                    remap[n] = None
                    continue
                if len(data) < MIN_BYTES:
                    st['装饰图跳过'] += 1
                    remap[n] = None
                    continue
                if len(data) < SUSPICIOUS_BYTES:
                    st['小图-已入库并标记'] += 1
                    has_small = True
                h = hashlib.sha256(data).hexdigest()
                if h in seen:                  # 同图重复引用 → 复用同一份
                    remap[n] = seen[h]
                    continue
                ext = os.path.splitext(mpath)[1].lower() or '.png'
                out_dir = ASSETS / ok[0]['item_id']
                out_dir.mkdir(parents=True, exist_ok=True)
                fname = f"img{len(saved) + 1:02d}{ext}"
                (out_dir / fname).write_bytes(data)
                rel = str((out_dir / fname).relative_to(ROOT)).replace('\\', '/')
                saved.append(dict(path=rel, sha256=h, role='image_required',
                                  origin_url=f'{os.path.basename(src)}::{mpath}'))
                seen[h] = len(saved)
                remap[n] = len(saved)
            if not saved:
                continue

            # 跳过的装饰图要把占位符一并摘掉，否则会出现
            # 「占位符比图片多」的不一致（validate 会报「图片数量少于占位符数量」）
            def renumber(s):
                s = PH.sub(lambda m: (f'[[IMG{remap[int(m.group(1))]}]]'
                                      if remap.get(int(m.group(1))) else ''), s)
                return tidy(s)

            for t in ok:
                stem = renumber(q['stem'])
                opts = {k: renumber(v or '') for k, v in q['options'].items()}
                # 图常常排在选项之后（正文/选项/配图），那种位置在 parse_block 里会被
                # 丢掉。把没落进题干或选项的占位符补回题干末尾，别丢了「本题有图」的信号。
                # PH.findall 返回的是「数字」，这里要比对的是「[[IMG n]]」整串 ——
                # 两边格式不一致会让判断恒不命中、把占位符重复追加一遍。
                present = {f'[[IMG{n}]]' for n in PH.findall(stem)}
                present |= {f'[[IMG{n}]]' for v in opts.values() for n in PH.findall(v)}
                leftover = [f'[[IMG{i}]]' for i in range(1, len(saved) + 1)
                            if f'[[IMG{i}]]' not in present]
                if leftover:
                    stem = tidy(stem + ' ' + ''.join(leftover))
                t['stem'] = stem
                t['options'] = opts
                t['images'] = saved
                # 图已入库，把「缺图」类标记清掉（validate 是按「无图」判的，现在不成立了）
                for stale in ('题干含『如图』但没有图',
                              '题干引用图片-原图未随本数据集提供'):
                    while stale in t['risk_flags']:
                        t['risk_flags'].remove(stale)
                # 选项本身是图片 → 对纯文本模型彻底不可用
                if any(not v.strip() for v in t['options'].values()):
                    t['image_role'] = 'image_required'
                    if '选项为图片' not in t['risk_flags']:
                        t['risk_flags'].append('选项为图片')
                else:
                    t['image_role'] = 'image_required'
                if has_small and '配图过小-需确认非装饰图' not in t['risk_flags']:
                    t['risk_flags'].append('配图过小-需确认非装饰图')
                for f in t['risk_flags'][:]:
                    if f == '题干引用图片-原图未随本数据集提供':
                        t['risk_flags'].remove(f)
            st['挂了图的题'] += len(ok)
            st['图片总数'] += len(saved)

    # 挂完图后重跑一次项目的校验器，让 risk_flags 与最终状态自洽
    # （否则会残留「题干含如图但没有图」这种按「无图」判出来的旧标记）。
    from schema import Question, validate
    for r in records:
        fresh = validate(Question.from_dict(r))
        keep = [f for f in r['risk_flags'] if f not in fresh]
        r['risk_flags'] = sorted(set(fresh) | set(keep))

    with open(DATA, 'w', encoding='utf-8') as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')

    L = ['=== 图片挂载 ==='] + [f'  {k}: {v}' for k, v in st.most_common()]
    L.append('')
    L.append(f"带图题数: {sum(1 for r in records if r['images'])} / {len(records)}")
    L.append(f"image_required: {sum(1 for r in records if r['image_role'] == 'image_required')}")
    L.append(f"text_sufficient: {sum(1 for r in records if r['image_role'] == 'text_sufficient')}")
    open(os.path.join(HERE, 'image_report.txt'), 'w', encoding='utf-8').write('\n'.join(L))
    print('\n'.join(L))


if __name__ == '__main__':
    main()
