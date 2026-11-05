import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from common import BASE, build_request, eligible, load_rows, parse_answer
from model_adapter import call_model
from validate import validate


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default=str(BASE / 'data/items.jsonl'))
    ap.add_argument('--config', default=str(BASE / 'config/model.example.json'))
    ap.add_argument('--subject', choices=['physics', 'chemistry', 'biology'])
    ap.add_argument('--split', help='精确匹配原split；不传则覆盖全部数据，仅适合流程检查。')
    ap.add_argument('--limit', type=int)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--out', default=str(BASE / 'results/dry-run'))
    args = ap.parse_args()
    if args.limit is not None and args.limit <= 0:
        ap.error('--limit须为正整数')
    rows = load_rows(args.data)
    report = validate(rows)
    if report['errors']:
        raise SystemExit('数据校验失败，请先运行validate.py查看错误。')
    rows = [r for r in rows if (not args.subject or r['subject'] == args.subject) and (not args.split or r.get('split') == args.split)]
    if not rows:
        raise SystemExit('没有符合筛选条件的题目。')
    if args.limit:
        rows = rows[:args.limit]
    config = json.loads(Path(args.config).read_text(encoding='utf-8'))
    if not args.dry_run and (not config.get('provider') or not config.get('model')):
        raise SystemExit('模型配置为空。先实现model_adapter.call_model，再填写本地配置；当前可使用--dry-run。')
    dest = Path(args.out)
    if dest.exists() and any(dest.iterdir()):
        raise SystemExit('输出目录非空，请换一个--out，避免覆盖已有运行记录。')
    dest.mkdir(parents=True, exist_ok=True)
    excluded, counts = [], Counter()
    results = []
    with (dest / 'requests_preview.jsonl').open('w', encoding='utf-8') as stream:
        for row in rows:
            ok, reason = eligible(row)
            if not ok:
                excluded.append(dict(item_id=row['item_id'], reason=reason))
                continue
            request = build_request(row, embed=False)
            stream.write(json.dumps(request, ensure_ascii=False) + '\n')
            counts[row['subject']] += 1
            if not args.dry_run:
                error, raw, parsed = None, None, None
                try:
                    raw = call_model(build_request(row, embed=True), config)
                    parsed = parse_answer(raw, row)
                except NotImplementedError as exc:
                    raise SystemExit(str(exc)) from exc
                except Exception as exc:
                    error = type(exc).__name__  # avoid leaking API-key-bearing exception messages
                result = dict(item_id=row['item_id'], subject=row['subject'], question_type=row['question_type'],
                              raw_final=raw, prediction=parsed, expected=row['answer'],
                              correct=parsed is not None and parsed == ''.join(sorted(row['answer'])), error=error)
                results.append(result)
                with (dest / 'results.jsonl').open('a', encoding='utf-8') as predictions:
                    predictions.write(json.dumps(result, ensure_ascii=False) + '\n')
    summary = dict(mode='dry-run', selected=len(rows), eligible=sum(counts.values()), by_subject=dict(counts),
                   excluded=len(excluded), accuracy=None, note='未调用模型，无预测、无准确率。路径相对evaluation目录；正式调用build_request(embed=True)会嵌入图片。')
    if not args.dry_run:
        strata = defaultdict(lambda: {'count': 0, 'correct': 0})
        for r in results:
            for key in (r['subject'], r['question_type']):
                strata[key]['count'] += 1
                strata[key]['correct'] += int(r['correct'])
        for v in strata.values():
            v['accuracy'] = v['correct'] / v['count']
        summary.update(mode='evaluation', model=config['model'], correct=sum(r['correct'] for r in results),
                       accuracy=sum(r['correct'] for r in results) / len(results) if results else None,
                       failed=sum(r['error'] is not None for r in results), strata=dict(strata),
                       note='缺图题在调用前排除；技术失败及无法解析的最终答案计错。不自动重试。')
    (dest / 'excluded.json').write_text(json.dumps(excluded, ensure_ascii=False, indent=2), encoding='utf-8')
    (dest / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
