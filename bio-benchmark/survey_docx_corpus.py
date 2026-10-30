"""盘点「2015-2026生物中考真题」语料：体量、唯一卷数、答案可得性。

只读，不写任何东西到语料目录。用法：
    python -I survey_docx_corpus.py "C:/Users/农晓红/Desktop/2015-2026生物中考真题"
"""
import os, re, sys, zipfile, html, collections, hashlib

ROOT = (sys.argv[1] if len(sys.argv) > 1
        else os.environ.get('BIO_CORPUS',
                             r'C:\Users\农晓红\Desktop\2015-2026生物中考真题'))

def text_of(p):
    xml = zipfile.ZipFile(p).read('word/document.xml').decode('utf-8')
    return html.unescape(re.sub(r'<[^>]+>', '', re.sub(r'</w:p>', '\n', xml)))

def stems_of(p):
    out = []
    for line in text_of(p).split('\n'):
        m = re.match(r'\s*(\d{1,2})\s*[．.、]\s*(.{12,})', line)
        if not m: continue
        body = re.sub(r'[\s　]+', '', re.split(r'【答案】|【分析】', m.group(2))[0])[:120]
        if len(body) >= 12: out.append(body)
    return out

rows, per_year = [], collections.defaultdict(lambda: [0, 0, 0, 0])
for d in sorted(os.listdir(ROOT)):
    y = d[:4]
    for dp, dn, fn in os.walk(os.path.join(ROOT, d)):
        for f in fn:
            if not f.endswith('.docx'): continue
            p = os.path.join(dp, f)
            try: t = text_of(p)
            except Exception: continue
            n_all = len(re.findall(r'【答案】', t))
            n_single = len(re.findall(r'【答案】\s*[A-Da-d]\s*(?![A-Za-z\u4e00-\u9fff])', t))
            st = stems_of(p) if n_single else []
            rows.append(dict(year=y, path=p, n_all=n_all, n_single=n_single, stems=st))
            a = per_year[y]; a[0] += 1
            if n_single: a[1] += 1; a[2] += n_single
            if st: a[3] += 1

def keyset(st): return {hashlib.md5(s.encode()).hexdigest() for s in st}
groups = []
for r in rows:
    if not r['stems']: continue
    ks = keyset(r['stems']); best, bi = 0.0, -1
    for i, g in enumerate(groups):
        if g['y'] != r['year']: continue
        u = len(ks | g['ks']); j = len(ks & g['ks']) / u if u else 0
        if j > best: best, bi = j, i
    if best >= 0.5: groups[bi]['ks'] |= ks; groups[bi]['m'].append(r['path'])
    else: groups.append(dict(y=r['year'], ks=ks, m=[r['path']]))

L = ['年份 | docx | 含单选答案的卷 | 单选题答案数 | 可归并的卷']
T = [0, 0, 0, 0]
for y in sorted(per_year):
    v = per_year[y]; T = [T[i] + v[i] for i in range(4)]
    L.append(f'{y} | {v[0]} | {v[1]} | {v[2]} | {v[3]}')
L.append(f'合计 | {T[0]} | {T[1]} | {T[2]} | {T[3]}')
gy = collections.Counter(g['y'] for g in groups)
L.append('')
L.append('归并后唯一卷: ' + str(len(groups)))
L += [f'  {y}: {n}' for y, n in sorted(gy.items())]
print('\n'.join(L))
