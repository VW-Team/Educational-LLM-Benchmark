"""Non-destructive three-subject conversion, with an explicit pilot gate.

Paths in assets are relative to repository root. Unknown evidence remains null.
Run --stage pilot, then --stage full. No source record is changed.
"""
import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'data/unified'
VERSION = 'junior_science.v1'


def read_jsonl(path):
    with path.open(encoding='utf-8-sig') as stream:
        return [json.loads(line) for line in stream if line.strip()]


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def asset(path, base, placement, old_id=None, expected=None, **extra):
    resolved = (base / path).resolve()
    try:
        relative = resolved.relative_to(ROOT).as_posix()
    except ValueError:
        raise ValueError(f'Asset escapes repository: {path}')
    exists = resolved.is_file()
    actual = hashlib.sha256(resolved.read_bytes()).hexdigest() if exists else None
    return dict(asset_id=old_id or 'asset_' + digest(relative)[:20], path=relative,
                placement=placement, sha256=actual, expected_sha256=expected,
                exists=exists, **extra)


def convert():
    result = []
    phy = ROOT / 'physics/benchmarks/physics/02_数据与标注'
    bio = ROOT / 'biology/bio-benchmark'
    chem = ROOT / 'data/chemistry'
    manifests = {r['asset_id']: r for r in read_jsonl(chem / 'practice/question_assets_manifest.jsonl')}
    mappings = {r['item_id']: r for r in read_csv(chem / 'practice/question_asset_mapping.csv')}
    inputs = [('physics', r, phy) for r in read_jsonl(phy / '物理题库_1200题.jsonl')]
    inputs += [('biology', r, bio) for r in read_jsonl(bio / 'data/bio_1000.jsonl')]
    for filename in ('single_choice', 'multiple_choice'):
        inputs += [('chemistry', r, chem) for r in read_csv(chem / f'practice/src_21cnjy_junior_chem_practice_{filename}_candidates.csv')]
    for subject, r, base in inputs:
        legacy = r.get('item_id') or r['id']
        iid = subject + ':' + legacy
        physics = subject == 'physics'
        chemistry = subject == 'chemistry'
        opts = ({k: r.get(k, '') for k in 'ABCD'} if physics else
                {k: r.get('option_' + k.lower(), '') for k in 'ABCDE' if r.get('option_' + k.lower(), '')} if chemistry else r['options'])
        images = []
        flags = list(r.get('risk_flags', []))
        if physics:
            for field, place in [('figure_path', 'stem'), ('options_image', 'options_group')]:
                if r.get(field):
                    images.append(asset(r[field], base, place))
        elif subject == 'biology':
            for index, im in enumerate(r.get('images', []), 1):
                token = f'[[IMG{index}]]'
                positions = ['stem'] if token in r.get('stem', '') else []
                positions += ['option:' + key for key, value in opts.items() if token in value]
                images.append(asset(im['path'], base, 'inline', expected=im.get('sha256'),
                                    legacy_token=token, placements=positions, origin_locator=im.get('origin_url')))
        else:
            mapping = mappings.get(legacy, {})
            for aid in re.split(r'[;,\s]+', mapping.get('asset_ids', '').strip()):
                if aid and aid in manifests:
                    im = manifests[aid]
                    images.append(asset(im['local_path'], base, 'question_crop', aid, im.get('sha256'),
                                        crop_box=im.get('crop_box'), match_method=mapping.get('status'),
                                        source_preview=im.get('source_preview')))
            if mapping and not images:
                flags.append('image_mapping_without_resolved_asset')
        notes = r.get('notes', '')
        url = r.get('source_url') or (re.search(r'(?:^|;\s*)source_url=([^;]+)', notes).group(1) if re.search(r'(?:^|;\s*)source_url=([^;]+)', notes) else None)
        paper = r.get('paper') or r.get('paper_title') or (re.search(r'page_title=([^;]+)', notes).group(1) if re.search(r'page_title=([^;]+)', notes) else None)
        source = r.get('source_id')
        paper_seed = url or r.get('src_file') or r.get('provenance') or paper or iid
        answer = r.get('correct_answer', '') if chemistry else r.get('answer', '')
        source_kind = ('official_exam' if physics and url else 'local_collection' if physics else 'local_collection' if subject == 'biology' else 'public_html_practice')
        raw_role = r.get('figure_level') if physics else r.get('image_required') if chemistry else r.get('image_role')
        role = ({'required': 'image_required', 'auxiliary': 'image_assistive', 'none': 'text_sufficient'}.get(raw_role, 'unknown') if physics else
                'image_required' if raw_role in ('yes', 'true', '1') else 'unknown' if chemistry else raw_role)
        if chemistry and legacy in mappings:
            role = 'image_required'
        if role == 'image_required' and not images:
            flags.append('required_image_missing')
        if not url:
            flags.append('source_url_unavailable_local_provenance')
        cognitive = r.get('cognitive') or r.get('cognitive_level') or None
        kp = r.get('knowledge_points') or ([r['primary_kp_id']] if r.get('primary_kp_id') else [])
        record = dict(schema_version=VERSION, item_id=iid, legacy_id=legacy, subject=subject,
                      question_type=r.get('question_type', 'single_choice'),
                      stem=r.get('question') if physics else r.get('stem', ''), options=opts,
                      answer=answer, explanation=r.get('official_solution', '') if chemistry else r.get('explanation', ''),
                      answer_provenance=dict(type=r.get('answer_source') if chemistry else 'source_document_answer',
                                             locator=None, match_status='extracted_unreviewed', method=None),
                      source_id=source, source_type=source_kind, paper_id='paper_' + digest(subject + ':' + str(paper_seed))[:20],
                      paper_title=paper, source_url=url, original_qno=str(r.get('orig_no') or r.get('original_qno') or r.get('original_question_no') or ''),
                      source_locator=dict(file=r.get('src_file') or r.get('provenance'), page=r.get('raw_file_page'),
                                          raw_file_sha256=None, notes=notes),
                      assets=images, has_image=bool(images), image_role=role, image_role_method='legacy_rule_unverified',
                      shared_material=r.get('shared_material', ''), material_id=r.get('material_id') or None, parent_item_id=None,
                      year=r.get('exam_year') or r.get('year') or None, region=r.get('region') or r.get('province_or_city') or None,
                      grade=r.get('grade') or None, domain=r.get('domain') or r.get('curriculum_theme') or None,
                      topic=r.get('topic') or None, knowledge_points=kp, cognitive_level=cognitive,
                      difficulty=dict(value=r.get('source_difficulty') or None, method=r.get('source_difficulty_scale') or None),
                      paper_group=r.get('paper_group') or 'paper_' + digest(subject + ':' + str(paper_seed))[:20],
                      dedup_group=r.get('dedup_group') or None, split=r.get('split') or None,
                      extraction_method=r.get('extraction_method') or ('html' if chemistry else 'mixed_see_source'),
                      review_status='unverified', legacy_status=r.get('status') or r.get('collection_status'),
                      risk_flags=sorted(set(flags)), rubric=None)
        record['content_hash'] = digest(json.dumps([record['stem'], opts, [x['sha256'] for x in images]], ensure_ascii=False, sort_keys=True))
        year = str(record['year'] or '')
        record['year'] = int(year) if year.isdigit() else None
        record['legacy_record'] = r
        result.append(record)
    return result


def validate(rows):
    errors = []
    seen = set()
    for r in rows:
        iid = r['item_id']
        if iid in seen:
            errors.append([iid, 'duplicate_id'])
        seen.add(iid)
        if not r['stem'].strip() or len(r['options']) < 4:
            errors.append([iid, 'incomplete_question'])
        answer = r['answer']
        if not answer or not set(answer) <= set(r['options']) or len(answer) != len(set(answer)):
            errors.append([iid, 'invalid_answer'])
        if r['question_type'] == 'single_choice' and len(answer) != 1:
            errors.append([iid, 'invalid_single_answer'])
        for a in r['assets']:
            if not a['exists'] or (a.get('expected_sha256') and a['sha256'] != a['expected_sha256']):
                errors.append([iid, 'missing_or_corrupt_asset'])
    return errors


def pilot(rows):
    selected = []
    for subject in ('physics', 'chemistry', 'biology'):
        group = [r for r in rows if r['subject'] == subject]
        picked = {}
        for predicate in (lambda r: r['question_type'] == 'multiple_choice', lambda r: r['assets'],
                          lambda r: 'required_image_missing' in r['risk_flags'], lambda r: r['risk_flags']):
            for r in [r for r in group if predicate(r)][:4]:
                picked[r['item_id']] = r
        for r in group:
            if len(picked) >= 20:
                break
            picked[r['item_id']] = r
        selected.extend(picked.values())
    return selected


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', choices=['pilot', 'full'], required=True)
    args = parser.parse_args()
    rows = convert()
    fingerprint = digest(json.dumps(rows, ensure_ascii=False, sort_keys=True))
    if args.stage == 'pilot':
        output = pilot(rows)
    else:
        gate = json.loads((OUT / 'pilot/report.json').read_text(encoding='utf-8'))
        if gate['errors'] or gate['input_fingerprint'] != fingerprint:
            raise SystemExit('Pilot failed or inputs changed. Rerun pilot before bulk conversion.')
        output = rows
    errors = validate(output)
    dest = OUT / args.stage
    dest.mkdir(parents=True, exist_ok=True)
    with (dest / 'items.jsonl').open('w', encoding='utf-8') as stream:
        for r in output:
            stream.write(json.dumps(r, ensure_ascii=False) + '\n')
    report = dict(schema_version=VERSION, input_fingerprint=fingerprint, count=len(output),
                  by_subject=dict(Counter(r['subject'] for r in output)), errors=errors,
                  warning_counts=dict(Counter(f for r in output for f in r['risk_flags'])),
                  review_status='conversion_only_not_quality_acceptance')
    (dest / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
