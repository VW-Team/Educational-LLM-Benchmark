"""Evidence-preserving missing metadata repair. Never reimport obsolete pools."""
import ast
import collections
import copy
import csv
import hashlib
import json
import re
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'data/unified/shared_field_repair/20261108-v1'
DATA = ROOT / 'evaluation/data/items.jsonl'

def digest(b): return hashlib.sha256(b).hexdigest()
def save(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
def dump(p, rows):
    p.write_text(''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in rows), encoding='utf8')

def taxonomy():
    base=ROOT/'physics/benchmarks/physics'
    tree=ast.parse((base/'03_构建与评测代码/tools/tag_topic.py').read_text(encoding='utf-8-sig'))
    kw=next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t,ast.Name) and t.id=='KEYWORDS' for t in n.targets))
    phy=[]
    for r in csv.DictReader((base/'02_数据与标注/知识点体系.csv').open(encoding='utf-8-sig')):
        if r['知识点'] in kw:
            phy.append(dict(domain=r['领域'],topic=r['主题'],point=r['知识点'],patterns=kw[r['知识点']].split('|')))
    bio=[]
    t=yaml.safe_load((ROOT/'biology/bio-benchmark/knowledge/bio_kp_tree.yaml').read_text(encoding='utf8'))
    for g in t['grades']:
        for d in g['domains']:
            for top in d['topics']:
                for p in top['points']:
                    bio.append(dict(domain=d['domain'],topic=top['topic'],point=p['name'],patterns=[re.escape(k) for k in p.get('keywords',[])]))
    return dict(physics=phy,biology=bio)

def label(r, nodes):
    # Stem receives greater weight than options; explanation is supporting annotation evidence only.
    segments=[(r['stem'],3),(' '.join(r['options'].values()),1),(r.get('explanation') or '',0.5)]
    hits=[]
    for n in nodes:
        if r.get('domain') and n['domain']!=r['domain']: continue
        if r.get('topic') and n['topic']!=r['topic']: continue
        score=0; evidence=[]
        for pat in n['patterns']:
            if not pat: continue
            for text,w in segments:
                matches=re.findall(pat,text)
                if matches:
                    score+=w*min(2,len(matches))*max(1,min(8,len(re.sub(r'[^\u4e00-\u9fffA-Za-z]','',pat))))
                    evidence.append(pat)
        if score: hits.append((score,n,sorted(set(evidence))))
    hits.sort(key=lambda h:(-h[0],h[1]['point']))
    if not hits or hits[0][0]<6: return None
    return hits[0]

def difficulty(r):
    stem=r['stem']
    # Conservative surface-demand proxy, NOT student success probability or IRT.
    high=re.findall(r'设计实验|实验方案|控制变量|探究.{0,8}关系|评价.{0,8}方案',stem)
    reasoning=re.findall(r'推断|推测|分析|原因|解释|计算|求出|曲线|数据|实验|判断',stem)
    direct=re.findall(r'属于|名称|结构|功能|概念|定义|作用|单位',stem)
    level='L4' if high else 'L3' if len(reasoning)>=2 else 'L2' if reasoning or r.get('has_image') or not direct else 'L1'
    return dict(value=level,method='subject_task_demand_surface_rule_v1_not_student_calibrated',evidence=high+reasoning+direct,calibration='uncalibrated',review_status='provisional_rule_label')

def main():
    DEST.mkdir(parents=True,exist_ok=True)
    baseline=DEST/'items.before.jsonl'
    if baseline.exists(): raise RuntimeError('Immutable audit already exists; inspect before rerunning')
    original=DATA.read_bytes(); baseline.write_bytes(original)
    rows=[json.loads(l) for l in original.decode('utf8').splitlines() if l.strip()]
    assert len(rows)==3493 and collections.Counter(r['subject'] for r in rows)==dict(physics=1200,biology=1000,chemistry=1293)
    before=copy.deepcopy(rows); nodes=taxonomy(); changes=[]
    biofile=ROOT/'biology/bio-benchmark/data/bio_1000.jsonl'
    biohash=digest(biofile.read_bytes())
    for r in rows:
        old=copy.deepcopy(r)
        if r['subject'] in nodes:
            if any(not r.get(k) for k in ['domain','topic','knowledge_points']):
                hit=label(r,nodes[r['subject']])
                if hit:
                    score,n,evidence=hit
                    for k,v in [('domain',n['domain']),('topic',n['topic']),('knowledge_points',[n['point']])]:
                        if not r.get(k): r[k]=v
                    r['metadata_annotation_provenance']=dict(method='team_taxonomy_keyword_evidence_v1',status='provisional_requires_review',matched_patterns=evidence,score=score,uses_explanation_for_annotation_only=True)
            if not r.get('cognitive_level'):
                r['cognitive_level']='综合探究' if re.search('探究|实验设计|解释|推测',r['stem']) else '应用推理'
                r['cognitive_level_provenance']=dict(method='stem_rule_v1',status='provisional_requires_review')
            if not r.get('difficulty',{}).get('value'): r['difficulty']=difficulty(r)
        if r['subject']=='biology':
            loc=r.setdefault('source_locator',{})
            loc['delivery_file']='biology/bio-benchmark/data/bio_1000.jsonl'
            loc['delivery_sha256']=biohash
            if not loc.get('notes'): loc['notes']='原始DOCX未随交付提供；交付文件哈希不等于原始DOCX哈希。可按原文件名与题号定位，原件待核验。'
            a=r.setdefault('answer_provenance',{})
            if not a.get('locator'): a['locator']=dict(file=loc.get('file'),original_qno=r.get('original_qno'),delivery_file=loc['delivery_file'],delivery_sha256=biohash,original_document_available=False)
            if not a.get('method'): a['method']='delivered_docx_extraction_not_independently_verified'
        if not r.get('dedup_group'):
            payload=dict(subject=r['subject'],stem=re.sub(r'\s+','',r['stem']),options={k:re.sub(r'\s+','',v) for k,v in sorted(r['options'].items())},assets=r.get('assets',[]))
            r['dedup_group']='exact-v1-'+digest(json.dumps(payload,sort_keys=True,ensure_ascii=False).encode())[:24]
            r['dedup_method']='exact_stem_options_assets_v1_not_semantic_dedup'
        fields=[k for k in r if old.get(k)!=r.get(k)]
        if fields: changes.append(dict(item_id=r['item_id'],fields=fields,before={k:old.get(k) for k in fields},after={k:r[k] for k in fields}))
        assert all(old.get(k)==r.get(k) for k in ['year','region','grade','stem','options','answer','explanation','assets'])
    dump(DATA,rows)
    for s in ['physics','biology','chemistry']: dump(DATA.parent/(s+'.items.jsonl'),[r for r in rows if r['subject']==s])
    dump(DEST/'changes.jsonl',changes)
    manifest_path=DATA.parent/'package_manifest.json'; manifest=json.loads(manifest_path.read_text(encoding='utf8'))
    save(DEST/'package_manifest.before.json',manifest)
    manifest.update(packaged_data_sha256=digest(DATA.read_bytes()),shared_field_repair_audit=str(DEST.relative_to(ROOT)).replace('\\','/'),preview_status='requires_refresh_after_metadata_repair')
    save(manifest_path,manifest)
    missing={s:{k:sum(not r.get(k) for r in rows if r['subject']==s) for k in ['domain','topic','knowledge_points','cognitive_level','source_url','split']} for s in ['physics','chemistry','biology']}
    summary=dict(total=len(rows),changed_items=len(changes),field_changes=dict(collections.Counter(k for c in changes for k in c['fields'])),remaining=missing,protected_fields_unchanged=True,all_question_content_unchanged=True)
    save(DEST/'summary.json',summary)
    (DEST/'README.md').write_text('# 三科缺失字段补全\n\n年份、地区、年级保持不变。题干、选项、答案、解析、图片和题目数量保持不变。\n\n知识点采用队员已有体系，只补规则有证据的空值；规则初标仍需复核，不等同内容终审。物理与生物难度采用L1直接识记、L2单步应用、L3多线索分析、L4实验方案/变量控制的表面任务需求规则，仅为候选标签，不是学生答对率难度或IRT，也未与化学规则跨学科校准。\n\n生物补充交付文件哈希与答案提取定位，不伪造缺失的原始DOCX哈希。原始文件未交付，无法核验原件；本地题库没有公开URL的继续留空。\n\n去重分组补精确文本+资源指纹，未声称已完成近重复/同题异图识别。split保留空值，待确定训练与独立测试用途后按试卷/同源/重复簇分组划分，不能逐题随机分配导致泄漏。两道生物缺图仍列为待处理，未编造或自动绘制替代原图。\n\nsummary.json记录本轮统计；changes.jsonl包含逐题前后值；items.before.jsonl为可恢复快照。\n',encoding='utf8')
    print(json.dumps(summary,ensure_ascii=True))

if __name__=='__main__': main()
