#!/usr/bin/env python
"""Read-only readiness inventory and conservative candidate split. Never rewrites data."""
import argparse
import csv
import hashlib
import json
import random
import re
import unicodedata
import zipfile
from collections import Counter, defaultdict
from pathlib import Path, PureWindowsPath
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
COLLECTION = Path(r'D:\edu_benchmark\人教版初中物理试卷合集')
SEED = 20261014


def sha(data):
    return hashlib.sha256(data).hexdigest()


def norm(text):
    # Preserve decimal points, signs, units and numbers: numerical variants matter.
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text or ''))


def paper_key(source):
    name = PureWindowsPath(source).stem
    name = re.sub(r'\((?:解析版|原卷版|试题版|答案版|含答案|含解析)\)', '', unicodedata.normalize('NFKC', name))
    name = re.sub(r'\(\d+\)$', '', name)
    return norm(name).removeprefix('精品解析:').removeprefix('[官网]')


class Union:
    def __init__(self, keys):
        self.parent = {k: k for k in keys}

    def find(self, key):
        if self.parent[key] != key:
            self.parent[key] = self.find(self.parent[key])
        return self.parent[key]

    def join(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.parent[max(a, b)] = min(a, b)


def validate(records):
    ids = [r['id'] for r in records]
    if len(ids) != len(set(ids)) or any(not x for x in ids):
        raise ValueError('Duplicate or empty item IDs')
    return ids


def csv_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def write_csv(path, rows):
    if not rows:
        path.write_text('', encoding='utf-8-sig')
        return
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def json_out(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def docx_info(path):
    with zipfile.ZipFile(path) as z:
        xml = z.read('word/document.xml')
    tree = ET.fromstring(xml)
    ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    paras = [''.join(n.text or '' for n in p.iter() if n.tag.endswith('}t'))
             for p in tree.findall('.//w:p', ns)]
    return sha(xml), paras


def locate(question, paragraphs):
    q = norm(question)
    # Unique normalized prefix is a locator only, not a content/answer approval.
    probe = q[:min(28, len(q))]
    hits = [i + 1 for i, p in enumerate(paragraphs) if probe and probe in norm(p)]
    return ('unique_prefix_match' if len(hits) == 1 else 'ambiguous' if hits else 'not_found'), hits


def resolve_source(src, paths):
    suffix = str(PureWindowsPath(src)).lower()
    matches = [p for p in paths if str(PureWindowsPath(p)).lower().endswith('\\' + suffix)]
    # Never choose an arbitrary duplicate basename: ambiguous locations remain explicit.
    return matches


def build_groups(records, source_info):
    ids = validate(records)
    papers, combined = Union(ids), Union(ids)
    edges, buckets = [], defaultdict(list)
    for r in records:
        src = r.get('src_file', '')
        # source_id deliberately absent: the collection is not one exam paper.
        buckets[('source_path', src or 'missing:' + r['id'])].append(r['id'])
        key = paper_key(src)
        if key:
            buckets[('normalized_paper_name_candidate', key)].append(r['id'])
        digest = source_info.get(src, {}).get('document_xml_sha256')
        if digest:
            buckets[('identical_document_xml', digest)].append(r['id'])
    for (reason, key), members in sorted(buckets.items()):
        for member in members[1:]:
            papers.join(members[0], member)
            combined.join(members[0], member)
            edges.append({'left': members[0], 'right': member, 'reason': reason, 'similarity': '',
                          'status': 'conservative_grouping_candidate' if 'candidate' in reason else 'file_identity'})
    texts = [norm(r.get('question', '') + ''.join(r.get(k, '') for k in 'ABCD')) for r in records]
    grams = [{t[i:i+3] for i in range(len(t)-2)} for t in texts]
    near = []
    for i in range(len(records)):
        for j in range(i):
            a, b = grams[i], grams[j]
            if not a or not b or min(len(a), len(b)) / max(len(a), len(b)) < .8:
                continue
            inter = len(a & b)
            score = inter / (len(a) + len(b) - inter)
            if texts[i] == texts[j] or score >= .8:
                edge = {'left': ids[j], 'right': ids[i], 'reason': 'identical_text_options' if texts[i] == texts[j] else 'text_3gram_jaccard',
                        'similarity': round(score, 6), 'status': 'needs_adjudication_grouped_conservatively'}
                near.append(edge)
                edges.append(edge)
                combined.join(ids[i], ids[j])
    groups = defaultdict(list)
    for item in ids:
        groups[combined.find(item)].append(item)
    return ({i: 'paper-' + papers.find(i) for i in ids},
            {i: 'group-' + combined.find(i) for i in ids}, list(groups.values()), edges, near)


FIELDS = ('kind', 'grade', 'domain', 'figure_level', 'cognitive', 'year')


def distributions(records, split):
    out = []
    for field in FIELDS:
        dev = Counter(str(r.get(field) or 'unknown') for r in records if split[r['id']] == 'dev')
        test = Counter(str(r.get(field) or 'unknown') for r in records if split[r['id']] == 'test')
        for value in sorted(dev.keys() | test.keys()):
            dp, tp = dev[value] / max(1, sum(dev.values())), test[value] / max(1, sum(test.values()))
            out.append({'field': field, 'value': value, 'dev_n': dev[value], 'test_n': test[value],
                        'dev_fraction': round(dp, 6), 'test_fraction': round(tp, 6), 'difference_pp': round(100*(dp-tp), 3)})
    return out


def candidate_split(records, groups, target=120, seed=SEED):
    """Seeded restarts of group subset-sum; exact count where feasible, balanced by metadata."""
    rng = random.Random(seed)
    best = None
    for _ in range(160):
        order = list(groups)
        rng.shuffle(order)
        reachable = {0: []}
        for group in order:
            for n, selected in list(reachable.items())[::-1]:
                size = n + len(group)
                if size <= target + 20 and size not in reachable:
                    reachable[size] = selected + group
        size = min(reachable, key=lambda n: abs(n-target))
        selected = set(reachable[size])
        split = {r['id']: 'dev' if r['id'] in selected else 'test' for r in records}
        dist = distributions(records, split)
        loss = abs(size-target)*100 + sum(abs(d['difference_pp']) * (4 if d['field'] == 'kind' else 1 if d['field'] != 'year' else .15) for d in dist)
        for feature in ('options_image', 'figure_path', 'has_formula'):
            if any(r.get(feature) for r in records) and not any(r.get(feature) and r['id'] in selected for r in records):
                loss += 10000
        if best is None or loss < best[0]:
            best = loss, split
    return best[1]


def smoke(records, split, count=12):
    pool = sorted((r for r in records if split[r['id']] == 'dev'), key=lambda r: r['id'])
    selected, covered = [], set()
    def features(r):
        result = {f'{f}:{r.get(f) or "unknown"}' for f in ('kind', 'grade', 'domain', 'figure_level','cognitive')}
        if r.get('options_image'): result.add('options_image')
        if r.get('has_formula'): result.add('formula')
        if r.get('figure_path'): result.add('stem_image')
        return result
    while pool and len(selected) < count:
        r = max(pool, key=lambda r: (sum(5 if f in ('options_image','formula','stem_image') else 1 for f in features(r)-covered),
                                    sha((str(SEED)+r['id']).encode())))
        new = sorted(features(r)-covered)
        covered |= features(r)
        selected.append({'item_id': r['id'], 'selection_features': sorted(features(r)), 'new_coverage': new,
                         'visual_readability': 'pending_actual_request_image_review'})
        pool.remove(r)
    return selected


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out', type=Path, default=ROOT/'audit/readiness_20261014')
    args = ap.parse_args()
    raw = (ROOT/'data/physics_mcq.jsonl').read_bytes()
    records = [json.loads(x) for x in raw.decode('utf-8').splitlines() if x.strip()]
    validate(records)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    sources = {r['source_id']: r for r in csv_rows(ROOT/'audit/来源台账.csv')}
    pages = {r['item_id']: r.get('page','') for r in csv_rows(ROOT/'audit/图证/官网配图复核_report_v2.csv')}
    formula = {r['item_id']: r for r in csv_rows(ROOT/'audit/公式题回对_20261013.csv')}
    sampled = {r['item_id']: r for r in csv_rows(ROOT/'audit/教辅插图抽检_清单.csv')}
    aux = set(re.findall(r'phy-\d{4}', (ROOT/'audit/图证/对照表清单_sheets_aux.csv').read_text(encoding='utf-8-sig')))
    repaired = set(re.findall(r'phy-\d{4}', (ROOT/'audit/文本修复_20261013.csv').read_text(encoding='utf-8-sig')))
    source_info, paragraphs = {}, {}
    source_paths = list(COLLECTION.rglob('*.docx'))
    for src in sorted({r.get('src_file','') for r in records}):
        if src.startswith('[官网]'):
            continue
        matches = resolve_source(src, source_paths)
        path = matches[0] if len(matches) == 1 else COLLECTION.joinpath(*PureWindowsPath(src).parts)
        info = {'path': str(path), 'exists': path.is_file(), 'path_candidates': [str(p) for p in matches],
                'document_xml_sha256': '', 'error': 'ambiguous_source_paths' if len(matches)>1 else ''}
        if path.is_file() and path.suffix.lower() == '.docx':
            try:
                info['document_xml_sha256'], paragraphs[src] = docx_info(path)
            except (OSError, zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
                info['error'] = str(exc)
        source_info[src] = info
    quality = []
    for r in records:
        item, src = r['id'], r.get('src_file','')
        official = src.startswith('[官网]')
        if official:
            paths = sources.get(r.get('source_id'),{}).get('本地文件路径','').split(';')
            locator, hits = ('historical_pdf_page' if pages.get(item) else 'page_pending'), []
            path = ';'.join(str(ROOT/p) for p in paths if p)
            exists = bool(paths) and all((ROOT/p).is_file() for p in paths if p)
        else:
            info = source_info[src]
            path, exists = info['path'], info['exists']
            locator, hits = locate(r['question'], paragraphs.get(src, []))
        evid = []
        if item in formula: evid.append('audit/公式题回对_20261013.csv:automated_numeric_text_comparison')
        if item in sampled: evid.append('audit/教辅插图抽检_清单.csv:Codex_visual_binding_only')
        if item in aux: evid.append('docs/配图排查记录.md:6.2; audit/图证/对照表清单_sheets_aux.csv')
        if official and (r.get('figure_path') or r.get('options_image')): evid.append('docs/配图排查记录.md:historical_official_visual_binding')
        missing = [f for f in ('domain','topic','knowledge_points','grade') if not r.get(f)]
        risk = []
        if item in repaired: risk.append('historical_text_repair')
        if r.get('options_image'): risk.append('options_image')
        if r.get('has_formula'): risk.append('formula')
        if item in aux: risk.append('possible_omitted_option_images_verify_all_source_images')
        if locator in ('ambiguous','not_found','page_pending'): risk.append('source_locator_unresolved')
        quality.append({'item_id': item, 'source_file': path, 'source_exists': exists, 'original_question_no': r.get('orig_no',''),
                        'pdf_page_historical': pages.get(item,''), 'docx_paragraph_1based_candidates': ';'.join(map(str,hits)),
                        'locator_status': locator, 'content_status': 'pending_full_source_verification',
                        'answer_status': 'pending_answer_key_and_number_alignment', 'human_label_status': 'pending',
                        'formula_evidence': formula.get(item,{}).get('状态',''),
                        'image_binding_evidence': 'historical_partial_evidence' if any('visual' in e or '6.2' in e for e in evid) else 'pending' if r.get('has_figure') else 'not_applicable',
                        'evidence_refs': ';'.join(evid), 'missing_labels': ';'.join(missing), 'high_risk': ';'.join(risk),
                        'reviewer': '', 'review_date': '', 'resolution': ''})
    findings_path = out/'source_locator_findings.json'
    findings = {}
    if findings_path.exists():
        recorded = json.loads(findings_path.read_text(encoding='utf-8'))
        if recorded.get('dataset_sha256') == sha(raw):
            findings = {f['item_id']: f for f in recorded['findings']}
    for q in quality:
        finding = findings.get(q['item_id'])
        if finding:
            q['evidence_refs'] += ';audit/readiness_20261014/source_locator_findings.json'
            if finding['finding'].startswith('confirmed_omitted'):
                q['content_status'] = 'confirmed_omitted_source_formula_unresolved'
                q['high_risk'] += ';confirmed_omitted_formula'
    image_findings_path = out/'image_source_findings.json'
    image_findings = {}
    if image_findings_path.exists():
        recorded_images = json.loads(image_findings_path.read_text(encoding='utf-8'))
        if recorded_images.get('dataset_sha256') == sha(raw):
            image_findings = {f['item_id']: f for f in recorded_images['findings']
                              if sha((ROOT/f['figure_path']).read_bytes()) == f['asset_sha256']}
    for q in quality:
        if q['item_id'] in image_findings:
            q['content_status'] = image_findings[q['item_id']]['finding'] + '_unresolved'
            q['image_binding_evidence'] = 'confirmed_source_crop_content_loss'
            q['high_risk'] += ';confirmed_crop_missing_necessary_labels_or_wiring'
            q['evidence_refs'] += ';audit/image_preflight_20261014/visual_review.md; audit/readiness_20261014/image_source_findings.json'
    paper_map, group_map, groups, edges, near = build_groups(records, source_info)
    split = candidate_split(records, groups)
    manifest = {'schema_version': 1, 'dataset_sha256': sha(raw), 'status': 'candidate_not_frozen', 'seed': SEED,
                'grouping_policy': 'same_file_or_normalized_paper_alias_or_identical_document_xml_plus_unadjudicated_text_candidates; conservative',
                'items': [{'item_id': r['id'], 'paper_group_id': paper_map[r['id']], 'group_id': group_map[r['id']],
                           'candidate_split': split[r['id']], 'source_identity_status': 'file_located_aliases_need_review'} for r in records]}
    json_out(out/'group_manifest.json', manifest)
    json_out(out/'source_inventory.json', source_info)
    json_out(out/'split_candidate.json', {'status': 'candidate_not_frozen', 'dataset_sha256': sha(raw), 'seed': SEED,
                                          'dev': sorted(k for k,v in split.items() if v=='dev'), 'test': sorted(k for k,v in split.items() if v=='test')})
    json_out(out/'smoke_candidate.json', {'status': 'candidate_not_authorized_for_formal_test', 'dataset_sha256': sha(raw), 'items': smoke(records, split)})
    current_split = {r['id']:r.get('split') for r in records}
    current_safe = [r for r in records if r['id'] not in ('phy-0016','phy-0073','phy-0523','phy-0547')]
    json_out(out/'smoke_current_dev.json', {'status':'current_dev_engineering_only_not_formal_evaluation',
        'dataset_sha256':sha(raw), 'excluded_ids':['phy-0016','phy-0073','phy-0523','phy-0547'],
        'current_and_candidate_dev_intersection_n':sum(r.get('split')=='dev' and split[r['id']]=='dev' for r in records),
        'items':smoke(current_safe,current_split)})
    write_csv(out/'item_readiness.csv', quality)
    write_csv(out/'group_edges.csv', edges)
    write_csv(out/'near_duplicate_candidates.csv', near)
    source_aliases = []
    by_paper = defaultdict(set)
    for r in records: by_paper[paper_map[r['id']]].add(r['src_file'])
    for group, aliases in sorted(by_paper.items()):
        if len(aliases)>1:
            for alias in sorted(aliases): source_aliases.append({'paper_group_id':group, 'source_alias':alias, 'status':'needs_identity_review'})
    write_csv(out/'paper_alias_candidates.csv', source_aliases)
    image_buckets = defaultdict(set)
    for r in records:
        for field in ('figure_path','options_image'):
            if r.get(field): image_buckets[sha((ROOT/r[field]).read_bytes())].add(r['id'])
    image_pairs = [{'image_sha256': h, 'item_ids': ';'.join(sorted(ids)), 'status':'shared_image_only_not_proof_of_duplicate'}
                   for h,ids in sorted(image_buckets.items()) if len(ids)>1]
    write_csv(out/'shared_image_candidates.csv', image_pairs)
    low_risk = [q['item_id'] for q in quality if not q['high_risk']]
    random.Random(SEED).shuffle(low_risk)
    json_out(out/'second_review_sample.json', {'seed':SEED, 'status':'pending_independent_human_review',
        'all_high_risk_ids':[q['item_id'] for q in quality if q['high_risk']], 'random_other_120_ids':sorted(low_risk[:120])})
    write_csv(out/'split_distribution.csv', distributions(records, split))
    old = {r['id']: r.get('split') for r in records}
    cross = [e for e in edges if old[e['left']] != old[e['right']]]
    write_csv(out/'old_split_crossing_edges.csv', cross)
    audit_paths = sorted(set(ROOT/'audit'/p for p in ['公式题回对_20261013.csv','教辅插图抽检_清单.csv','人工复核记录.csv','质检_1200题.csv','图证/官网配图复核_report_v2.csv','图证/对照表清单_sheets_aux.csv']))
    audit_paths.append(ROOT/'docs/配图排查记录.md')
    json_out(out/'evidence_inventory.json', [{'path': str(p.relative_to(ROOT)), 'sha256': sha(p.read_bytes()), 'scope': 'historical_evidence_not_current_full_human_acceptance'} for p in audit_paths])
    summary = {'dataset_sha256': sha(raw), 'items': len(records), 'specific_source_files': len({r['src_file'] for r in records}),
               'paper_groups': len(set(paper_map.values())), 'connected_groups': len(groups), 'max_group_size': max(map(len,groups)),
               'candidate_split': dict(Counter(split.values())), 'actual_split_unchanged': dict(Counter(old.values())),
               'near_duplicate_pairs_pending': len(near), 'old_split_crossing_edges': len(cross),
               'shared_image_groups':len(image_pairs), 'source_alias_rows':len(source_aliases),
               'candidate_crossing_edges': sum(split[e['left']] != split[e['right']] for e in edges),
               'locator_status': dict(Counter(q['locator_status'] for q in quality)), 'missing_source_files': sum(not q['source_exists'] for q in quality),
               'historical_formula_checks': len(formula), 'historical_Codex_image_sample': len(sampled),
               'full_content_human_acceptance': 0, 'answer_key_acceptance': 0,
               'confirmed_omitted_formula_ids':[q['item_id'] for q in quality if q['content_status']=='confirmed_omitted_source_formula_unresolved'],
               'confirmed_image_crop_loss_ids':sorted(image_findings),
               'blockers': ['1200 full-content and answer-key acceptance records pending; historical partial checks preserved',
                            'normalized-name aliases and near-duplicate candidates need adjudication; renamed nonidentical files may remain',
                            'missing labels and incoming human cognitive review pending', 'actual request image readability and completeness pending',
                            'candidate split not applied or frozen',
                            'confirmed formula omissions and image crop loss require audited content revision after annotation baseline migration'],
               'dataset_unchanged': sha((ROOT/'data/physics_mcq.jsonl').read_bytes()) == sha(raw)}
    json_out(out/'summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    import sys
    sys.stdout.reconfigure(encoding='utf-8')
    main()
