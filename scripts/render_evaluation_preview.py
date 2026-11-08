"""Render the current portable dataset; solution pictures never enter inputs."""
import base64
import copy
import hashlib
import json
import mimetypes
from pathlib import Path
from build_preview_package import HTML

ROOT=Path(__file__).resolve().parents[1]


def main():
    base=ROOT/'evaluation'
    rows=[json.loads(x) for x in (base/'data/items.jsonl').read_text(encoding='utf-8').splitlines() if x]
    images={};items=[]
    for row in rows:
        item=copy.deepcopy({k:v for k,v in row.items() if k!='legacy_record'})
        for field in ('assets','explanation_assets'):
            for asset in item.get(field,[]):
                path=(base/asset['path']).resolve();path.relative_to(base)
                content=path.read_bytes();key=hashlib.sha256(content).hexdigest()
                if key!=asset['sha256']:raise ValueError('Preview asset hash mismatch')
                asset['key']=key
                if key not in images:images[key]='data:'+(mimetypes.guess_type(path.name)[0] or 'application/octet-stream')+';base64,'+base64.b64encode(content).decode()
        items.append(item)
    payload=json.dumps(dict(items=items,images=images),ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    preview_name='\u9898\u5e93\u9884\u89c8.html'
    temporary=base/'preview.rendering.tmp'
    temporary.write_text(HTML.replace('__DATA__',payload),encoding='utf-8')
    temporary.replace(base/preview_name)
    print(json.dumps(dict(preview_items=len(items),embedded_images=len(images))))


if __name__=='__main__':main()
