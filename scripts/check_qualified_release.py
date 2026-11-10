"""Check retained records, synchronize release status, prepare exact Git paths."""
import hashlib
import json
from publish_qualified_evaluation import BASE, DEST, ROOT, save

def load(p):return [json.loads(l) for l in p.read_text(encoding='utf8').splitlines() if l.strip()]

def main():
    rows=load(BASE/'data/items.jsonl')
    old={r['item_id']:r for r in load(DEST/'items.before.jsonl')}
    removed=load(DEST/'removal_manifest.jsonl')
    assert len(rows)==3378 and len(removed)==115
    assert {r['item_id'] for r in rows}.isdisjoint(r['item_id'] for r in removed)
    assert {r['item_id'] for r in rows}|{r['item_id'] for r in removed}==set(old)
    assert all(r==old[r['item_id']] for r in rows)
    for s in ['physics','chemistry','biology']:
        assert load(BASE/'data'/f'{s}.items.jsonl')==[r for r in rows if r['subject']==s]
    schema=json.loads((BASE/'data/item.schema.json').read_text(encoding='utf8'))
    assert all(set(schema['required'])<=set(r) for r in rows)
    manifest_path=BASE/'data/package_manifest.json';m=json.loads(manifest_path.read_text(encoding='utf8'))
    assert m['packaged_data_sha256']==hashlib.sha256((BASE/'data/items.jsonl').read_bytes()).hexdigest()
    m['preview_status']='qualified_3378_synced';m['preview_items']=3378;m['preview_embedded_images']=1397
    save(manifest_path,m)
    paths={'evaluation/README.md','evaluation/题库预览.html','evaluation/scripts/common.py','evaluation/scripts/test_pipeline.py','scripts/build_preview_package.py','scripts/render_evaluation_preview.py','scripts/repair_shared_metadata.py','scripts/publish_qualified_evaluation.py','scripts/check_qualified_release.py'}
    paths.update(str(p.relative_to(ROOT)).replace('\\','/') for p in (BASE/'data').iterdir() if p.suffix in ['.json','.jsonl'])
    for r in rows:
        for field in ['assets','explanation_assets']:
            for a in r.get(field,[]):
                p=BASE/a['path'];assert p.is_file()
                assert hashlib.sha256(p.read_bytes()).hexdigest()==a['sha256']
                paths.add(str(p.relative_to(ROOT)).replace('\\','/'))
    assert all((ROOT/p).is_file() for p in paths)
    # Git's NUL pathspec avoids encoding/argument-length issues on Windows.
    (DEST/'git-paths.nul').write_bytes(b'\0'.join(p.encode('utf8') for p in sorted(paths))+b'\0')
    largest=max(((ROOT/p).stat().st_size,p) for p in paths)
    result=dict(retained_records_unchanged=True,exports_synced=True,assets_verified=True,required_keys_present=True,staging_paths=len(paths),largest_file_bytes=largest[0],largest_file=largest[1])
    save(DEST/'regression_checks.json',result)
    print(json.dumps(result,ensure_ascii=True))

if __name__=='__main__':main()
