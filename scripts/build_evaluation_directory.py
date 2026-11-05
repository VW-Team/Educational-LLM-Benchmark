"""Create a portable evaluation bundle without editing original datasets."""
import hashlib
import io
import json
import shutil
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'evaluation'


def main():
    rows = [json.loads(line) for line in (ROOT / 'data/unified/full/items.jsonl').read_text(encoding='utf-8').splitlines() if line]
    (DEST / 'data').mkdir(parents=True, exist_ok=True)
    (DEST / 'assets').mkdir(parents=True, exist_ok=True)
    paths = {}
    converted = 0
    for row in rows:
        for asset in row['assets']:
            old = asset['path']
            path = (ROOT / old).resolve()
            path.relative_to(ROOT)
            content = path.read_bytes()
            old_hash = hashlib.sha256(content).hexdigest()
            if old_hash != asset['sha256']:
                raise ValueError(f'Hash mismatch: {old}')
            if old not in paths:
                extension = path.suffix.lower()
                if extension in ('.wmf', '.emf', '.tif', '.tiff'):
                    from PIL import Image
                    with Image.open(io.BytesIO(content)) as image:
                        buffer = io.BytesIO()
                        image.convert('RGBA').save(buffer, format='PNG')
                        content = buffer.getvalue()
                    extension = '.png'
                    converted += 1
                new_hash = hashlib.sha256(content).hexdigest()
                relative = 'assets/' + new_hash + extension
                destination = DEST / relative
                if not destination.exists():
                    destination.write_bytes(content)
                elif hashlib.sha256(destination.read_bytes()).hexdigest() != new_hash:
                    raise ValueError(f'Existing destination differs: {relative}')
                paths[old] = (relative, new_hash)
            new_path, new_hash = paths[old]
            asset.update(original_path=old, original_sha256=old_hash, path=new_path,
                         sha256=new_hash, expected_sha256=new_hash, exists=True)
        row['schema_version'] = 'junior_science.evaluation.v1'
    with (DEST / 'data/items.jsonl').open('w', encoding='utf-8') as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')
    # Copy browser view; no runtime fetch or repository-relative image access.
    shutil.copyfile(ROOT / 'output/question-preview/题库预览.html', DEST / '题库预览.html')
    manifest = dict(count=len(rows), by_subject=dict(Counter(r['subject'] for r in rows)),
                    original_paths=len(paths), asset_files=len({v[0] for v in paths.values()}),
                    converted_legacy_images=converted,
                    source_data_sha256=hashlib.sha256((ROOT / 'data/unified/full/items.jsonl').read_bytes()).hexdigest(),
                    packaged_data_sha256=hashlib.sha256((DEST / 'data/items.jsonl').read_bytes()).hexdigest())
    (DEST / 'data/package_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
