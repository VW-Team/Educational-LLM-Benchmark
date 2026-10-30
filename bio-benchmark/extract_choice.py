"""从「精品解析」docx 里切出选择题。

不依赖章节标题（写法太杂，实测 25 种），判据是：
    答案 = 单个 A–D 字母  且  四个选项齐全
章节标题只用作事后交叉校验。

两种版式都要吃：
  A. 带题号 `1．题干`     —— 2018 / 2022~2026 多数卷
  B. 不带题号               —— 2019 整批：题号走 Word 自动编号，文本里没有，
                              只能靠「选项组边界」切
"""
import os
import re
import sys
import json
import html
import zipfile
import collections

ROOT = os.environ.get('BIO_CORPUS',
                       r'C:\Users\农晓红\Desktop\2015-2026生物中考真题')

LB, RB = r'[【\[［]', r'[】\]］]'
QNO = re.compile(r'^(\d{1,2})\s*[．.、]\s*(.*)$')
OPT = re.compile(r'^([A-D])\s*[．.、]\s*(.*)$')
ANS = re.compile(LB + r'\s*答\s*案\s*(?:' + RB + r')?\s*([A-Da-d]{1,4})(?![A-Za-z\u4e00-\u9fff])')
EXP = re.compile(LB + r'\s*解\s*析\s*(?:' + RB + r')?\s*(.*)')
MARK = re.compile(LB + r'\s*(?:答\s*案|解\s*析|知\s*识\s*点|解\s*答|考\s*点|点\s*评)')
SECTION = re.compile(r'[一二三四五六七八九十]+\s*[、.]\s*\S{0,8}?(选择题|非选择题|填空题|简答题|综合题)')


def docx_text(p):
    xml = zipfile.ZipFile(p).read('word/document.xml').decode('utf-8')
    xml = xml.replace('<w:tab/>', '\n').replace('<w:tab />', '\n')
    xml = re.sub(r'</w:(p|tr)>', '\n', xml)
    xml = re.sub(r'</w:tc>', '\n', xml)
    return html.unescape(re.sub(r'<[^>]+>', '', xml)).replace('\u00a0', ' ')


def _count_opts(blk):
    """数的是「选项个数」，不是「选项行数」。

    实测有些卷把 4 个选项压在同一行（`A. x B. y C. z D. w`），
    或两两一行 —— 按行数算会以为是 1~2 个选项、够不到新题阈值，
    于是相邻两道题被合成一块。按解析出的选项个数算才稳。
    """
    n = 0
    for x in blk:
        if OPT.match(x):
            n += max(1, len(_split_multi_opt(x)))
    return n


def split_blocks(text):
    """把整卷文本切成「一块 = 一道题」。"""
    lines = [l.strip() for l in text.split('\n') if l.strip()]
    # \u26a0\ufe0f \u7b54\u6848\u533a\u7684 `1.\u3010\u7b54\u6848\u3011B` \u4e5f\u957f\u5f97\u50cf\u9898\u53f7\u884c\uff0c\u800c\u300c\u7b54/\u6848\u300d\u672c\u8eab\u5c31\u662f\u6c49\u5b57\uff0c
    # \u4f1a\u88ab\u8bef\u5224\u6210\u300c\u6b63\u6587\u5e26\u9898\u53f7\u300d\u3002\u5fc5\u987b\u628a\u6807\u8bb0\u884c\u6392\u9664\uff0c\u5426\u5219 2019 \u90a3\u6279
    # \uff08\u9898\u53f7\u8d70 Word \u81ea\u52a8\u7f16\u53f7\u3001\u6587\u672c\u91cc\u6ca1\u6709\uff09\u4f1a\u8d70\u9519\u5206\u652f\u3001\u6574\u5377\u5207\u51fa 0 \u9898\u3002
    numbered = sum(
        1 for l in lines
        if (m := QNO.match(l)) and re.search(r'[\u4e00-\u9fff]', m.group(2))
        and not MARK.match(m.group(2))
    ) >= 5

    blocks, cur = [], None
    for ln in lines:
        starts = False
        if numbered:
            m = QNO.match(ln)
            starts = bool(m and re.search(r'[\u4e00-\u9fff]', m.group(2)))
        else:
            # 无题号模式：上一块已攒够选项，再出现非选项/非标记/非章节行 = 新题
            if (cur and _count_opts(cur) >= 3 and not OPT.match(ln)
                    and not MARK.match(ln) and not SECTION.match(ln)):
                starts = True
        if starts:
            if cur:
                blocks.append(cur)
            cur = [ln]
        elif cur is None:
            cur = [ln]          # 首行必须开块，否则无题号模式永远攒不出块
        else:
            cur.append(ln)
    if cur:
        blocks.append(cur)
    return blocks


# 选项标记：字母 + 点号/顿号。`(?<![A-Za-z0-9])` 防止把 "DNA" 的 A、
# "COVID" 的 D 之类当成选项字母。
OPT_MARK = re.compile(r'(?<![A-Za-z0-9])([A-D])\s*[．.、]\s*')


def _split_multi_opt(line):
    """一行里可能塞了多个选项：'B. 甲C. 乙D. 丙' → [('B','甲'), ('C','乙'), ('D','丙')]

    ⚠️ 不能要求字母前有空格。实测大量卷子把相邻选项直接压在一起
    （`B. 生物的生活需要营养C. 生物能对外界刺激作出反应`，C 紧跟在「营养」后面），
    按空白切会切不开，整块只剩 3 个选项 → 题目被丢弃。
    2019 那批无题号的卷尤其严重。
    """
    marks = list(OPT_MARK.finditer(line))
    if not marks:
        return []
    got = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(line)
        got.append((m.group(1), line[m.end():end].strip()))
    return got


def parse_block(blk):
    m0 = QNO.match(blk[0])
    qno = int(m0.group(1)) if m0 else None
    body = m0.group(2) if m0 else blk[0]

    lines = [body] + blk[1:]
    cut = None
    for i, ln in enumerate(lines):
        if ANS.search(ln) or MARK.match(ln):
            cut = i
            break
    content = lines[:cut] if cut is not None else lines
    rest = lines[cut:] if cut is not None else []

    opts, stem_parts = {}, []
    for ln in content:
        got = _split_multi_opt(ln)
        if not got:
            if not opts:
                stem_parts.append(ln)
            continue
        # 该行若不以选项字母开头，说明题干尾部还在前面（如「…的是（　）A. 甲B. 乙」）
        m_first = OPT_MARK.search(ln)
        if m_first.start() > 0 and not opts:
            head = ln[:m_first.start()].strip()
            if head:
                stem_parts.append(head)
        for k, v in got:
            opts[k] = v

    # 卷首的卷名和章节标题会落进第 1 题的题块（题块是从文件开头就开始攒的），
    # 必须剥掉，否则每套卷的第 1 题题干都带着「XX市2019年中考生物试卷 一、选择题（本大题共30小题…）」。
    TITLE_RE = re.compile(r'(试卷|真题|试题|中考|学业水平|结业考试|考试)\s*$')
    while stem_parts:
        head = stem_parts[0]
        if SECTION.match(head) or (len(head) <= 40 and TITLE_RE.search(head)):
            stem_parts.pop(0)
        else:
            break

    rest_txt = ' '.join(rest)
    ma = ANS.search(rest_txt)
    me = EXP.search(rest_txt)
    return dict(
        qno=qno,
        stem=' '.join(stem_parts).strip(),
        options=opts,
        answer=ma.group(1).upper() if ma else '',
        explanation=me.group(1).strip()[:500] if me else '',
        # 题干+选项区（答案标记之前）。挂图时必须只认这块里的 [[IMGn]] ——
        # 解析正文里也有插图（遗传图解之类），算进题目配图就错了。
        content=content,
    )


ANS_SEC = re.compile(r'^(\d{1,2})\s*[．.、]\s*' + LB + r'\s*答\s*案')


def find_answer_section(lines):
    """找卷末独立答案区：连续出现的 `N.【答案】X【解析】` 行。

    返回 (起始行号, {题号: (答案, 解析)})。找不到返回 (None, {})。
    """
    hits = [i for i, l in enumerate(lines) if ANS_SEC.match(l)]
    if len(hits) < 5:
        return None, {}
    # 取最长的、行号连续（间隔 ≤2 行，允许夹一行解析正文）的段落
    groups, cur = [], [hits[0]]
    for h in hits[1:]:
        if h - cur[-1] <= 2:
            cur.append(h)
        else:
            groups.append(cur)
            cur = [h]
    groups.append(cur)
    run = max(groups, key=len)
    start = run[0]

    ans = {}
    for i in run:
        m = ANS_SEC.match(lines[i])
        qno = int(m.group(1))
        tail = lines[i][m.end():]
        ma = ANS.search(tail) or ANS.search(lines[i])
        me = EXP.search(tail) or EXP.search(lines[i])
        expl = me.group(1).strip() if me else ''
        if not expl and i + 1 < len(lines):
            expl = lines[i + 1][:500]
        if ma:
            ans[qno] = (ma.group(1).upper(), expl[:500])
    return start, ans


def extract(path):
    t = docx_text(path)
    lines = [l.strip() for l in t.split('\n') if l.strip()]
    sec_start, ans_map = find_answer_section(lines)

    if ans_map:
        # 两遍扫描：正文按序切题 → 按序号回填卷末答案表
        body = '\n'.join(lines[:sec_start])
        out = []
        for ordn, blk in enumerate(split_blocks(body), 1):
            q = parse_block(blk)
            a, e = ans_map.get(ordn, ('', ''))
            q['answer'], q['explanation'], q['qno'] = a, e, ordn
            if (len(q['answer']) == 1 and len(q['options']) >= 4
                    and len(q['stem']) >= 8):
                out.append(q)
        return out

    out = []
    for blk in split_blocks('\n'.join(lines)):
        q = parse_block(blk)
        if (q['answer'] and len(q['answer']) == 1
                and len(q['options']) >= 4 and len(q['stem']) >= 8):
            out.append(q)
    return out


if __name__ == '__main__':
    import random
    allp = [os.path.join(dp, f) for dp, dn, fn in os.walk(ROOT)
            for f in fn if f.endswith('.docx')]
    random.seed(11)
    detail, tot = [], 0
    for p in allp:
        try:
            t = docx_text(p)
        except Exception:
            continue
        if len(re.findall(r'【答案】', t)) < 5:
            continue
        qs = extract(p)
        tot += len(qs)
        detail.append((len(qs), os.path.relpath(p, ROOT)))
    detail.sort()
    buckets = collections.Counter()
    for n, _ in detail:
        buckets[min(n // 10 * 10, 50)] += 1
    L = [f'扫描 {len(detail)} 套含解析的卷，共切出选择题 {tot} 道', '', '=== 每卷切出题数分布 ===']
    for k in sorted(buckets):
        L.append(f'  {k:>2}~{k + 9:>2} 题: {buckets[k]:>3} 套')
    L += ['', '=== 切出 0 题的卷 ===']
    L += ['  ' + p[:88] for n, p in detail if n == 0]
    L += ['', '=== 切出最少的 20 套 ===']
    L += [f'  {n:>3} 题  {p[:84]}' for n, p in detail[:20]]
    open('extract_report.txt', 'w', encoding='utf-8').write('\n'.join(L))
    print('ok', tot)
