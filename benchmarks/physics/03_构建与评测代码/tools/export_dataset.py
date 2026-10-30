#!/usr/bin/env python
"""Export an immutable, validated derived-data snapshot without changing the source JSONL."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

BASE = Path(__file__).resolve().parents[1]
CORE = ['id', 'question', 'A', 'B', 'C', 'D', 'answer', 'explanation']
COVERAGE = ['年级', '领域', '主题', '知识点数', '目标候选数', '已采集', '单选', '多选',
            '无图', '图像辅助', '图像必需', '覆盖年级数', '状态', '图像等级未知']
LEVELS = {'none': '无图', 'auxiliary': '图像辅助', 'required': '图像必需'}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def csv_bytes(fields, rows):
    out = io.StringIO(newline='')
    writer = csv.DictWriter(out, fields, extrasaction='raise')
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode('utf-8-sig')


def cell(value):
    if isinstance(value, (dict, list, bool)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return '' if value is None else str(value)


def safe(name):
    return re.sub(r'[\\/:*?"<>|\s]+', '_', name).strip('_.') or '未标注'


def stats(rows):
    counts = Counter(LEVELS.get(r.get('figure_level'), '图像等级未知') for r in rows)
    return {'已采集': len(rows), **{key: counts[key] for key in [*LEVELS.values(), '图像等级未知']}}


def prepare(source, taxonomy):
    raw = source.read_bytes()
    rows = [json.loads(line) for line in raw.decode('utf-8-sig').splitlines() if line.strip()]
    ids = set()
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get('id'), str) or not re.fullmatch(r'phy-\d{4,}', r['id']):
            raise ValueError('题号必须符合 phy-0001 格式')
        if r['id'] in ids:
            raise ValueError(f"重复题号: {r['id']}")
        ids.add(r['id'])
        for key in ['grade', 'domain', 'topic']:
            if r.get(key) is not None and not isinstance(r[key], str):
                raise ValueError(f"{r['id']} 的 {key} 必须为文本或 null")
        if r.get('answer') not in ('A', 'B', 'C', 'D'):
            raise ValueError(f"非法单选答案: {r['id']}")
        for key in CORE:
            if key in r and not isinstance(r[key], str):
                raise ValueError(f"{r['id']} 的 {key} 必须为文本")
    if not rows:
        raise ValueError('空题库')
    fields = CORE + sorted(set().union(*(r.keys() for r in rows)) - set(CORE))
    flat = [{key: cell(r.get(key)) for key in fields} for r in rows]
    files = {'data/physics_mcq.csv': csv_bytes(fields, flat)}
    by_domain = defaultdict(list)
    topic_rows = defaultdict(list)
    for r, f in zip(rows, flat):
        by_domain[r.get('domain') or '未标领域'].append(f)
        topic_rows[(r.get('grade') or '未标年级', r.get('domain') or '未标领域', r.get('topic') or '未标主题')].append(r)
    filenames = {}
    for domain, subset in sorted(by_domain.items()):
        name = safe('未标注' if domain == '未标领域' else domain) + '.csv'
        # Windows filename collisions must not drop an entire domain.
        if name.casefold() in filenames:
            raise ValueError('领域文件名冲突: ' + domain)
        filenames[name.casefold()] = domain
        files['data/by_domain/' + name] = csv_bytes(fields, subset)
    tax_raw = taxonomy.read_bytes()
    tax = Counter((r['年级'], r['领域'], r['主题']) for r in csv.DictReader(io.StringIO(tax_raw.decode('utf-8-sig'))))
    coverage = []
    for key in sorted(set(tax) | set(topic_rows)):
        subset = topic_rows[key]
        coverage.append(dict(zip(['年级', '领域', '主题'], key), **stats(subset), 知识点数=tax.get(key, ''),
                             目标候选数='', 单选=len(subset), 多选=0,
                             覆盖年级数=len({r.get('grade') for r in subset if r.get('grade')}),
                             状态='已收录' if subset else '无题'))
    files['docs/物理主题覆盖表.csv'] = csv_bytes(COVERAGE, coverage)
    domain_coverage = []
    for domain in sorted(by_domain):
        subset = [r for r in rows if (r.get('domain') or '未标领域') == domain]
        domain_coverage.append(dict(领域=domain, **stats(subset)))
    files['docs/物理领域覆盖表.csv'] = csv_bytes(['领域', '已采集', '无图', '图像辅助', '图像必需', '图像等级未知'], domain_coverage)
    # Round-trip the actual bytes, not just the source counters.
    decoded = list(csv.DictReader(io.StringIO(files['data/physics_mcq.csv'].decode('utf-8-sig'))))
    if decoded != flat:
        raise ValueError('CSV 往返内容不一致')
    domain_ids = []
    for name, payload in files.items():
        if name.startswith('data/by_domain/'):
            domain_ids.extend(r['id'] for r in csv.DictReader(io.StringIO(payload.decode('utf-8-sig'))))
    if Counter(domain_ids) != Counter(ids):
        raise ValueError('领域导出遗漏或重复题号')
    for name in ['docs/物理主题覆盖表.csv', 'docs/物理领域覆盖表.csv']:
        if sum(int(r['已采集']) for r in csv.DictReader(io.StringIO(files[name].decode('utf-8-sig')))) != len(rows):
            raise ValueError('覆盖表题量不一致')
    manifest = {'schema_version': 'derived-snapshot-v1', 'source_sha256': sha(raw), 'taxonomy_sha256': sha(tax_raw),
                'item_count': len(rows), 'fields': fields, 'files': {name: sha(payload) for name, payload in files.items()},
                'unknown_labels_preserved': True, 'human_locks_preserved': True,
                'note': '首8列兼容旧CSV，新增列保留全部字段；对象/数组为JSON。空值留空；无自动重标。旧1600候选配额已停用，目标候选数留空。'}
    files['manifest.json'] = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    return raw, files, manifest


def export(source, taxonomy, out_dir):
    source, taxonomy, out_dir = Path(source), Path(taxonomy), Path(out_dir)
    if out_dir.exists():
        raise ValueError('输出目录必须不存在；请使用新的快照路径，禁止部分覆盖历史派生文件')
    raw, files, manifest = prepare(source, taxonomy)
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='.export-staging-', dir=out_dir.parent))
    try:
        for name, payload in files.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
            if path.read_bytes() != payload:
                raise OSError('输出校验失败: ' + name)
        if source.read_bytes() != raw:
            raise ValueError('主数据在导出期间变化')
        os.rename(stage, out_dir)
    finally:
        # Only this operation's verified staging directory is disposable.
        if stage.exists() and stage.parent.resolve() == out_dir.parent.resolve() and stage.name.startswith('.export-staging-'):
            shutil.rmtree(stage)
    return manifest


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--items', default=str(BASE / 'data/physics_mcq.jsonl'))
    ap.add_argument('--taxonomy', default=str(BASE / 'docs/物理知识点体系.csv'))
    ap.add_argument('--out-dir', required=True, help='新的完整派生快照目录（不得存在）')
    args = ap.parse_args()
    try:
        result = export(args.items, args.taxonomy, args.out_dir)
        print(json.dumps({'output': args.out_dir, 'item_count': result['item_count'], 'source_sha256': result['source_sha256']}, ensure_ascii=False))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        ap.exit(2, f'拒绝导出: {exc}\n')


if __name__ == '__main__':
    main()
