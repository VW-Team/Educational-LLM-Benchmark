"""Filter current portable data in place, keeping a recoverable local audit."""
import collections
import hashlib
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'evaluation/scripts'))
from common import eligible
from validate import validate

DEST=ROOT/'data/unified/qualified_release/20261108-v1'
BASE=ROOT/'evaluation'

def dump(path,rows):
    path.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf8')
def save(path,obj): path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf8')

def main():
    DEST.mkdir(parents=True,exist_ok=True)
    assert not (DEST/'items.before.jsonl').exists(), 'Audit already exists; do not overwrite'
    data=BASE/'data/items.jsonl'; raw=data.read_bytes()
    rows=[json.loads(l) for l in raw.decode('utf8').splitlines() if l.strip()]
    kept=[];removed=[];reasons=[]
    for r in rows:
        why=['missing_'+k for k in ['domain','topic','knowledge_points','cognitive_level'] if not r.get(k)]
        if not r.get('difficulty',{}).get('value') or not r.get('difficulty',{}).get('method'):why.append('missing_difficulty')
        if not str(r.get('explanation') or '').strip() and not r.get('explanation_assets'):why.append('missing_explanation')
        ok,reason=eligible(r)
        if not ok:why.append(reason)
        if why:
            removed.append(r);reasons.append(dict(item_id=r['item_id'],subject=r['subject'],reasons=why))
        else:kept.append(r)
    assert len(rows)==3493 and kept
    validation=validate(kept)
    assert not validation['errors'],validation['errors'][:5]
    (DEST/'items.before.jsonl').write_bytes(raw)
    dump(DEST/'removed.items.jsonl',removed);dump(DEST/'removal_manifest.jsonl',reasons)
    dump(data,kept)
    for s in ['physics','chemistry','biology']:dump(BASE/'data'/f'{s}.items.jsonl',[r for r in kept if r['subject']==s])
    manifest_path=BASE/'data/package_manifest.json'
    old=json.loads(manifest_path.read_text(encoding='utf8'));save(DEST/'package_manifest.before.json',old)
    counts=dict(collections.Counter(r['subject'] for r in kept))
    assets={a['path'] for r in kept for a in r.get('assets',[])}
    solutions={a['path'] for r in kept for a in r.get('explanation_assets',[])}
    summary=dict(version='science-qualified-metadata-20261108-v7',before=len(rows),removed=len(removed),count=len(kept),by_subject=counts,removed_by_subject=dict(collections.Counter(r['subject'] for r in removed)),reason_counts=dict(collections.Counter(k for r in reasons for k in r['reasons'])),by_subject_type={s:dict(collections.Counter(r['question_type'] for r in kept if r['subject']==s)) for s in counts},referenced_input_asset_files=len(assets),referenced_explanation_asset_files=len(solutions),active_asset_files=len(assets|solutions),retained_records_unchanged=True,backup=str(DEST.relative_to(ROOT)).replace('\\','/'))
    old.update(count=len(kept),by_subject=counts,dataset_version=summary['version'],packaged_data_sha256=hashlib.sha256(data.read_bytes()).hexdigest(),qualified_release=summary,known_required_image_missing_count=0,referenced_input_asset_files=len(assets),referenced_explanation_asset_files=len(solutions),active_asset_files=len(assets|solutions),preview_status='requires_refresh',shared_field_audit=dict(path='evaluation/data/quality_report.json',total=len(kept),absent_required_keys=0),historical_metadata_note='Earlier enrichment/replacement/cleanup entries and original_paths/asset_files are historical snapshots, not current counts.')
    save(manifest_path,old)
    save(DEST/'summary.json',summary);save(BASE/'data/quality_report.json',dict(release=summary,validation=validation,limits=['Rule-derived difficulty and knowledge labels remain provisional, not expert or IRT calibrated.','Local-source URLs and original DOCX hashes may remain unavailable.','No unified train/dev/test split has been frozen.']))
    save(DEST/'validation.json',validation)
    dump(BASE/'data/removed_item_ids.jsonl',reasons)
    print(json.dumps(summary,ensure_ascii=True))

if __name__=='__main__':main()
