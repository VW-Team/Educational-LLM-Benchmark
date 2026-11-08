"""Build a standalone offline question browser with embedded image data."""
import base64
import hashlib
import json
import io
import mimetypes
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'output/question-preview'
HTML = r'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>初中理科题库预览</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f5f7fa;color:#182334;font:16px/1.7 system-ui,"Microsoft YaHei",sans-serif}header,main{max-width:1080px;margin:auto;padding:24px}h1{font-size:30px;margin:0}header p{margin:8px 0;color:#526174}.toolbar{display:flex;flex-wrap:wrap;gap:12px;margin:20px 0 10px}input,select,button{font:inherit;padding:9px 12px;border:1px solid #bac6d6;border-radius:6px;background:white;color:#182334}input{flex:1;min-width:210px}button{cursor:pointer}button:disabled{opacity:.4;cursor:default}button:hover:not(:disabled){border-color:#1e60bd}.meta,.muted{color:#607087;font-size:14px}.card{background:white;border:1px solid #dae1eb;border-radius:10px;padding:26px;margin-bottom:20px;overflow-wrap:anywhere}.card h2{font-size:17px;color:#245599;margin:0 0 14px}.stem,.option,.material,.explanation{white-space:pre-wrap}.option{padding:8px 0}.label{font-weight:700;margin-right:14px}.question-image{display:block;max-width:100%;max-height:700px;object-fit:contain;margin:16px 0;cursor:zoom-in}.image-block{margin:12px 0}.image-block figcaption{color:#617086;font-size:13px}figure{margin:0}details{border-top:1px solid #e0e6ed;padding-top:12px;margin-top:20px}summary{cursor:pointer;color:#245599;font-weight:600}.answer{font-size:19px;font-weight:bold}.warning{color:#974516;background:#fff6e9;padding:10px 14px;margin:12px 0}.nav{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:24px}.empty{text-align:center;padding:50px}dialog{max-width:96vw;max-height:96vh;border:0;border-radius:8px;padding:16px}dialog::backdrop{background:#000b}dialog img{display:block;max-width:90vw;max-height:80vh;object-fit:contain}.source{white-space:pre-wrap;font-size:14px}a{color:#245599}@media(max-width:600px){header,main{padding:16px}.card{padding:18px}h1{font-size:25px}}@media print{.toolbar,.nav,dialog{display:none}details{display:block}.card{break-inside:avoid}}
</style></head><body>
<header><h1>初中理科题库预览</h1><p>物理 1200 题 · 化学 1535 题 · 生物 1000 题</p>
<p>图片已内嵌，可离线浏览。点击图片放大，点击题目下方查看答案与来源。</p>
<div class="toolbar"><select id="subject" aria-label="学科"><option value="">全部学科</option><option value="physics">物理</option><option value="chemistry">化学</option><option value="biology">生物</option></select><select id="type" aria-label="题型"><option value="">全部题型</option><option value="single_choice">单选</option><option value="multiple_choice">多选</option></select><select id="image" aria-label="图片状态"><option value="">全部图片状态</option><option value="has">已带图</option><option value="missing">需图但缺图</option><option value="none">无绑定图片</option></select><input id="search" placeholder="搜索题干、选项、知识点或题目 ID" aria-label="搜索题目"><button id="reset">重置</button></div><div id="count" class="meta" aria-live="polite"></div>
<div class="muted">数据仍保留原质量标记，格式转换不等于完成内容验收；缺图题会明确提示。</div></header>
<main><div class="nav"><button id="prev">上一页</button><span id="page"></span><button id="next">下一页</button></div><div id="list"></div><div class="nav"><button id="prev2">上一页</button><span id="page2"></span><button id="next2">下一页</button></div></main>
<dialog id="zoom"><button id="close">关闭大图</button><img id="zoomimg" alt="题目图片放大"></dialog>
<script id="dataset" type="application/json">__DATA__</script>
<script>
'use strict';
const payload=JSON.parse(document.getElementById('dataset').textContent),rows=payload.items,imgs=payload.images;
const names={physics:'物理',chemistry:'化学',biology:'生物'},types={single_choice:'单选',multiple_choice:'多选'};
const $=id=>document.getElementById(id);let page=0,filtered=rows;const size=10;
function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n}
function imageNode(a){const image=el('img');image.className='question-image';image.alt='题目图片 '+a.asset_id;image.loading='lazy';image.src=imgs[a.key];image.addEventListener('click',()=>{$('zoomimg').src=image.src;$('zoom').showModal()});return image}
function rich(parent,value,row,used){const parts=String(value||'').split(/(\[\[IMG\d+\]\])/g);for(const part of parts){const match=part.match(/^\[\[IMG\d+\]\]$/);if(!match){parent.append(document.createTextNode(part));continue}const a=row.assets.find(a=>a.legacy_token===part);if(a&&imgs[a.key]){parent.append(imageNode(a));used.add(a.asset_id)}else parent.append(el('span','[此位置图片未提供]','warning'))}}
function render(){const list=$('list');list.replaceChildren();const pages=Math.max(1,Math.ceil(filtered.length/size));page=Math.min(page,pages-1);for(const id of ['page','page2'])$(id).textContent=`第 ${page+1} / ${pages} 页`;for(const id of ['prev','prev2'])$(id).disabled=page===0;for(const id of ['next','next2'])$(id).disabled=page>=pages-1;$('count').textContent=`找到 ${filtered.length} 题，每页 ${size} 题`;
if(!filtered.length){list.append(el('div','没有符合条件的题目，请调整筛选条件。','empty'));return}
for(const [offset,r]of filtered.slice(page*size,page*size+size).entries()){
const card=el('article',undefined,'card'),used=new Set();card.dataset.itemId=r.item_id;card.append(el('h2',`${page*size+offset+1}. ${names[r.subject]} · ${types[r.question_type]||r.question_type} · ${r.legacy_id}`));
card.append(el('div',[r.year,r.region,r.grade,r.topic].filter(Boolean).join(' · '),'meta'));
if(r.risk_flags.includes('required_image_missing'))card.append(el('div','需图但尚未取得可靠图片，本题仍待处理。','warning'));
if(r.shared_material){const m=el('p',undefined,'material');rich(m,r.shared_material,r,used);card.append(m)}
const stem=el('p',undefined,'stem');rich(stem,r.stem,r,used);card.append(stem);
for(const a of r.assets.filter(a=>a.placement==='stem')){card.append(imageNode(a));used.add(a.asset_id)}
for(const [key,value]of Object.entries(r.options)){const option=el('div',undefined,'option');option.append(el('span',key+'.','label'));rich(option,value,r,used);card.append(option)}
for(const a of r.assets){if(used.has(a.asset_id))continue;const f=el('figure',undefined,'image-block');f.append(imageNode(a));f.append(el('figcaption',a.placement==='options_group'?'选项组合图':a.placement==='question_crop'?'原题裁图（可能包含题干与选项）':'题目配图'));card.append(f)}
const details=el('details');details.append(el('summary','查看答案与解析'));details.append(el('p','答案：'+r.answer,'answer'));const explanation=el('div',undefined,'explanation'),explUsed=new Set();for(const part of String(r.explanation||'当前交付记录未提供解析。').split(/(\[\[EXPL_IMG\d+\]\])/g)){const a=(r.explanation_assets||[]).find(a=>a.token===part);if(a&&imgs[a.key]){explanation.append(imageNode(a));explUsed.add(a.asset_id)}else explanation.append(document.createTextNode(part))}for(const a of (r.explanation_assets||[])){if(!explUsed.has(a.asset_id)&&imgs[a.key])explanation.append(imageNode(a))}details.append(explanation);card.append(details);
const source=el('details');source.append(el('summary','查看来源与质量记录'));source.append(el('p',`题目 ID：${r.item_id}\n试卷：${r.paper_title||'未登记'}\n原题号：${r.original_qno||'未登记'}\n来源类型：${r.source_type}\n认知标签：${r.cognitive_level||'未标注'}\n知识点：${r.knowledge_points.join('、')||'未标注'}\n验收状态：${r.review_status}\n风险标记：${r.risk_flags.join('；')||'无已记录标记'}`,'source'));
if(r.source_url&&/^https?:\/\//i.test(r.source_url)){const a=el('a','打开原始来源页面');a.href=r.source_url;a.target='_blank';a.rel='noopener noreferrer';source.append(a)}else source.append(el('p','此题来自本地材料，未登记网页链接。','muted'));card.append(source);list.append(card)} }
function filter(){const subject=$('subject').value,type=$('type').value,img=$('image').value,q=$('search').value.trim().toLowerCase();filtered=rows.filter(r=>(!subject||r.subject===subject)&&(!type||r.question_type===type)&&(!img||(img==='has'?r.assets.length>0:img==='missing'?r.risk_flags.includes('required_image_missing'):r.assets.length===0))&&(!q||[r.item_id,r.stem,...Object.values(r.options),...r.knowledge_points].join(' ').toLowerCase().includes(q)));page=0;render()}
for(const id of ['subject','type','image'])$(id).addEventListener('change',filter);let timer;$('search').addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(filter,180)});
for(const id of ['prev','prev2'])$(id).onclick=()=>{page--;render();window.scrollTo(0,0)};for(const id of ['next','next2'])$(id).onclick=()=>{page++;render();window.scrollTo(0,0)};
$('reset').onclick=()=>{for(const id of ['subject','type','image','search'])$(id).value='';filter()};$('close').onclick=()=>$('zoom').close();$('zoom').addEventListener('click',e=>{if(e.target===$('zoom'))$('zoom').close()});render();
</script></body></html>'''


def main():
    rows = [json.loads(line) for line in (ROOT/'data/unified/full/items.jsonl').read_text(encoding='utf-8').splitlines() if line]
    images = {}
    fields = ['item_id','legacy_id','subject','question_type','stem','options','answer','explanation','shared_material','year','region','grade','topic','paper_title','original_qno','source_type','source_url','cognitive_level','knowledge_points','review_status','risk_flags']
    items = []
    refs = 0
    for row in rows:
        item = {key:row.get(key) for key in fields}
        item['assets'] = []
        for a in row['assets']:
            path = (ROOT/a['path']).resolve()
            path.relative_to(ROOT)
            content = path.read_bytes()
            sha = hashlib.sha256(content).hexdigest()
            if sha != a['sha256']:
                raise ValueError(f'Image hash mismatch: {a["path"]}')
            if sha not in images:
                mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
                display_content = content
                if path.suffix.lower() in ('.wmf', '.emf', '.tif', '.tiff'):
                    from PIL import Image
                    with Image.open(io.BytesIO(content)) as image:
                        buffer = io.BytesIO()
                        image.convert('RGBA').save(buffer, format='PNG')
                        display_content = buffer.getvalue()
                    mime = 'image/png'
                images[sha] = 'data:'+mime+';base64,'+base64.b64encode(display_content).decode('ascii')
            item['assets'].append(dict(key=sha,asset_id=a['asset_id'],placement=a['placement'],legacy_token=a.get('legacy_token')))
            refs += 1
        items.append(item)
    payload = json.dumps(dict(items=items,images=images),ensure_ascii=False,separators=(',',':')).replace('<','\\u003c').replace('\u2028','\\u2028').replace('\u2029','\\u2029')
    DEST.mkdir(parents=True,exist_ok=True)
    html = DEST/'题库预览.html'
    html.write_text(HTML.replace('__DATA__',payload),encoding='utf-8')
    readme = DEST/'使用说明.txt'
    readme.write_text('初中理科题库离线预览包\n\n1. 请先解压 ZIP，再用 Edge 或 Chrome 打开“题库预览.html”。\n2. 共3735题：物理1200、化学1535、生物1000。\n3. 图片已内嵌，无需联网、配置路径或启动服务器。首次打开较大文件请稍等。\n4. 可筛选学科、题型、图片状态，也可搜索题干、选项、知识点及题目ID。每页10题。\n5. 点击图片可放大；点击“查看答案与解析”或“查看来源与质量记录”展开。\n6. 54道需图但缺图的题明确标记待处理。图片作用和认知标签保留原规则结果，未完成内容验收。\n7. 图片是原有文件逐字节内嵌，未重画。化学原题裁图可能包含题干和选项，按原样展示。\n8. 本包用于浏览，正式模型评测仍使用统一JSONL和图片资产。\n',encoding='utf-8-sig')
    archive = DEST/'初中理科题库离线预览包.zip'
    readme.write_text(readme.read_text(encoding='utf-8-sig').replace('图片是原有文件逐字节内嵌，未重画。', '普通图片按原文件内嵌；WMF等浏览器不支持的格式转为PNG展示，原始资产不变。'), encoding='utf-8-sig')
    with ZipFile(archive,'w',ZIP_DEFLATED,compresslevel=6) as zipfile:
        for file in [html,readme]:
            zipfile.write(file,file.name)
    print(json.dumps(dict(items=len(items),image_references=refs,unique_image_contents=len(images),html_bytes=html.stat().st_size,zip_bytes=archive.stat().st_size,archive=str(archive)),ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
