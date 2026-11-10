import argparse
import hashlib
import json
from collections import Counter, defaultdict
from common import BASE, eligible, load_rows, resolve_asset


def validate(rows):
    errors, warnings, seen = [], Counter(), set()
    checks = {}
    groups = defaultdict(set)
    for r in rows:
        iid = r['item_id']
        if iid in seen:
            errors.append([iid, 'duplicate_id'])
        seen.add(iid)
        if not r.get('stem', '').strip() or not r.get('options'):
            errors.append([iid, 'incomplete_question'])
        answer = r.get('answer', '')
        if not answer or not set(answer) <= set(r['options']) or len(answer) != len(set(answer)):
            errors.append([iid, 'invalid_answer'])
        if r['question_type'] == 'single_choice' and len(answer) != 1:
            errors.append([iid, 'invalid_single_answer'])
        for a in r.get('assets', []):
            try:
                path = resolve_asset(a)
                if a['path'] not in checks:
                    checks[a['path']] = hashlib.sha256(path.read_bytes()).hexdigest()
                if checks[a['path']] != a['sha256']:
                    errors.append([iid, 'asset_hash_mismatch'])
            except (ValueError, OSError):
                errors.append([iid, 'asset_missing_or_invalid_path'])
        ok, reason = eligible(r)
        if not ok:
            warnings[reason] += 1
        if r.get('review_status') == 'unverified':
            warnings['unverified_content'] += 1
        for key in ('paper_group', 'dedup_group', 'material_id'):
            if r.get(key) and r.get('split'):
                groups[(r['subject'], key, r[key])].add(r['split'])
    for group, splits in groups.items():
        if len(splits) > 1:
            errors.append([list(group), 'cross_split_group', sorted(splits)])
    return dict(count=len(rows), by_subject=dict(Counter(r['subject'] for r in rows)),
                checked_assets=len(checks), errors=errors, warnings=dict(warnings),
                note='结构通过不等于内容验收；无split的题目尚未完成划分。')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', type=str, default=str(BASE / 'data/items.jsonl'))
    ap.add_argument('--out', type=str, default=str(BASE / 'results/validation.json'))
    args = ap.parse_args()
    report = validate(load_rows(args.data))
    from pathlib import Path
    dest = Path(args.out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(bool(report['errors']))
