"""Resume trusted FFN-only epoch12 with optimizer and RNG; fixed20 epochs, no early stop."""
import os,sys,json,re,hashlib,time,urllib.request,urllib.parse,random
from pathlib import Path
HERE=Path(__file__).resolve().parent;REPO=HERE.parents[1];UP=HERE/'upstream';OUT=Path(os.environ.get('EDU_ABLATION_OUTPUT',str(HERE/'ffn-only-ablation-results')));OUT.mkdir(exist_ok=True)
os.environ['EDU_DATA']=str(REPO/'mT5微调数据')
MODEL=Path('/dev/shm/edu_mt5_team_dapt/pretrain.pt');MODEL.parent.mkdir(exist_ok=True)
EXPECTED='49678df1c9f985d48a8aac26f5f521bca805588d1e3f3d8555888f826eb43648';COMMIT='5c3a1bc07acea336e788d5370b29d00c57305fe3'
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
 return h.hexdigest()
def download():
 if MODEL.exists() and digest(MODEL)==EXPECTED:return
 url='https://media.githubusercontent.com/media/VW-Team/Educational-LLM-Benchmark/'+COMMIT+'/'+urllib.parse.quote('权重/pretrain.pt')
 part=MODEL.with_suffix('.download')
 for attempt in range(3):
  try:
   print('DOWNLOAD attempt',attempt+1,flush=True)
   with urllib.request.urlopen(url,timeout=90) as r,part.open('wb') as f:
    size=0;last=0
    while True:
     b=r.read(8*1024*1024)
     if not b:break
     f.write(b);size+=len(b)
     if size-last>=128*1024*1024:print('downloaded_MB',size//1024//1024,flush=True);last=size
   assert part.stat().st_size==1200794887 and digest(part)==EXPECTED,'Weight integrity mismatch'
   part.replace(MODEL);return
  except Exception as ex:print('download error',repr(ex),flush=True)
 raise RuntimeError('DAPT weight download failed; training not started')
def main():
 download();print('DAPT SHA256 verified',flush=True)
 sys.path.insert(0,str(UP/'基线/代码'))
 import torch
 from torch import nn
 import core
 # Python3.10 server compatibility: identical streaming SHA256, no training change.
 core.sha=digest
 from decode import predict,prepare,branch_for
 from score import score_records
 torch.set_num_threads(4);torch.manual_seed(42)
 class Rank32(nn.Module):
  def __init__(self,base):
   super().__init__();self.base=base;self.A=nn.Parameter(torch.empty(32,base.in_features));self.B=nn.Parameter(torch.zeros(base.out_features,32));nn.init.kaiming_uniform_(self.A,a=5**.5);self.dropout=nn.Dropout(.05)
  @property
  def weight(self):return self.base.weight
  @property
  def bias(self):return self.base.bias
  def forward(self,x):return self.base(x)+2*(self.dropout(x)@self.A.t())@self.B.t()
 model=core.load_model(MODEL)
 assert model.shared.weight.data_ptr()!=model.lm_head.weight.data_ptr()
 for p in model.parameters():p.requires_grad=False
 layers=[]
 for name,layer in list(model.named_modules()):
  if re.fullmatch(r'(?:encoder|decoder)\.block\.\d+\.layer\.\d+\.(?:SelfAttention|EncDecAttention)\.[qkvo]|(?:encoder|decoder)\.block\.\d+\.layer\.\d+\.DenseReluDense\.(?:wi_0|wi_1|wo)',name):
   parent,key=name.rsplit('.',1);wrapped=Rank32(layer).cuda()
   # Replay the full-run A initialization for all144 targets; discarded attention
   # adapters consume the same CPU RNG draws, keeping retained A matrices aligned.
   if '.DenseReluDense.' not in name:
    del wrapped
    continue
   model.get_submodule(parent)._modules[key]=wrapped;layers.append(name)
 assert len(layers)==48,len(layers)
 trainable=sum(p.numel() for p in model.parameters() if p.requires_grad);assert trainable==2359296,trainable
 def adapters():return {n:p.detach().cpu().clone() for n,p in model.named_parameters() if p.requires_grad}
 def restore(state):
  params=dict(model.named_parameters())
  for n,p in state.items():params[n].data.copy_(p.to(params[n].device))
 spm=core.tokenizer();train=core.load_inputs('train');dev=core.load_inputs('dev');choices=[r for r in train if branch_for(r)=='choice'];devchoice=[r for r in dev if branch_for(r)=='choice']
 keys=[]
 for r in dev:
  vals=json.loads(r['target'])['prediction'];k={'id':r['id'],'question_type':r['question_type'],'canonical_prediction':vals}
  if r['question_type']=='fill_blank':k['accepted_per_blank']=[[v] for v in vals]
  keys.append(k)
 raw=[json.loads(line) for line in (UP/'基线/评测/dev-02/raw.jsonl').read_text(encoding='utf8').splitlines() if line.strip()]
 base_summary,_=score_records(dev,keys,raw);assert base_summary['correct']==265,base_summary
 core.save(OUT/'baseline-recomputed.json',base_summary)
 tr=prepare(choices,spm,True);dv=prepare(devchoice,spm)
 ck=Path(os.environ.get('EDU_ABLATION_CHECKPOINTS',str(OUT/'checkpoints')))
 checkpoint_meta=json.loads((OUT/'checkpoint-e12.json').read_text(encoding='utf8'))
 source=ck/'epoch-12.pt'
 assert digest(source)==checkpoint_meta['sha256'],'Resume checkpoint hash mismatch'
 assert not any(ck.glob('epoch-1[3-9].pt')) and not (ck/'epoch-20.pt').exists(),'Continuation already exists'
 state=torch.load(source,map_location='cpu',weights_only=False)
 assert state['epoch']==12 and state['config']['target_modules']==layers
 params=dict(model.named_parameters())
 assert set(state['adapter'])=={n for n,p in params.items() if p.requires_grad}
 restore(state['adapter'])
 assert all(torch.equal(params[n].detach().cpu(),v) for n,v in state['adapter'].items())
 optimizer=core.optimizer_for(model,1e-4);optimizer.load_state_dict(state['optimizer'])
 assert len(optimizer.state)>0
 config=dict(state['config']);config.update(early_stopping=False,patience_each_metric=None,epochs=20,training_policy='fixed20; resume original epoch12 including optimizer and RNG',resume_from_epoch=12,resume_checkpoint_sha256=checkpoint_meta['sha256'])
 config['budget_note']='Same original training protocol and data; extend from epoch12 to epoch20 without early stopping; validation remains for checkpoint selection only'
 initial=OUT/'config-initial-earlystop.json'
 if not initial.exists():core.save(initial,state['config'])
 prior=OUT/'status-before-fixed20.json'
 if not prior.exists():core.save(prior,json.loads((OUT/'status.json').read_text(encoding='utf8')))
 core.save(OUT/'config.json',config)
 best_acc=json.loads((OUT/'best-overall.json').read_text(encoding='utf8'))['accuracy']
 best_macro=json.loads((OUT/'best-macro.json').read_text(encoding='utf8'))['macro_by_type']
 progress=json.loads((OUT/'progress.json').read_text(encoding='utf8'));stale_acc=progress['stale_overall'];stale_macro=progress['stale_macro']
 torch.set_rng_state(state['torch_rng']);torch.cuda.set_rng_state_all(state['cuda_rng']);random.setstate(state['python_rng'])
 core.save(OUT/'resume-check.json',{'passed':True,'resume_epoch':12,'start_epoch':13,'target_epoch':20,'adapter_exact_restored':True,'optimizer_restored':True,'cpu_cuda_python_rng_restored':True,'early_stopping':False,'test_used':False})
 core.save(OUT/'status.json',{'completed':False,'last_epoch':12,'target_epoch':20,'early_stopping':False,'resumed':True,'test_used':False})
 print('RESUME VERIFIED: epoch12 adapter + optimizer + CPU/CUDA/Python RNG restored; run epochs13..20; early stopping disabled',flush=True)
 del state
 with (OUT/'train.steps.jsonl').open('a') as log:
  for ep in range(13,21):
   info=core.fit_epoch(model,optimizer,tr,'choice',ep,log)
   answers=predict(model,dv,spm,'dev',f'team-r32-ffn-only-e{ep}',progress=True)
   combined=answers+[r for r in raw if r['question_type']=='fill_blank'];combined_by={r['id']:r for r in combined};combined=[combined_by[r['id']] for r in dev]
   summary,preds=score_records(dev,keys,combined);core.save_rows(OUT/f'dev-e{ep}.raw.jsonl',combined);core.save(OUT/f'dev-e{ep}.json',{'config':config,'summary':summary,'predictions':preds,'training':info});print('RESULT',ep,json.dumps(summary),flush=True)
   state={'adapter':adapters(),'optimizer':optimizer.state_dict(),'config':config,'epoch':ep,'torch_rng':torch.get_rng_state(),'cuda_rng':torch.cuda.get_rng_state_all(),'python_rng':random.getstate(),'summary':summary}
   dest=ck/f'epoch-{ep:02}.pt';temp=ck/f'epoch-{ep:02}.tmp';torch.save(state,temp);temp.replace(dest)
   checkpoint={'epoch':ep,'remote_checkpoint':str(dest),'sha256':digest(dest),'bytes':dest.stat().st_size,'accuracy':summary['accuracy'],'macro_by_type':summary['macro_by_type']}
   core.save(OUT/f'checkpoint-e{ep:02}.json',checkpoint)
   if summary['accuracy']>best_acc:
    best_acc=summary['accuracy'];stale_acc=0;core.save(OUT/'best-overall.json',checkpoint)
   else:stale_acc+=1
   if summary['macro_by_type']>best_macro:
    best_macro=summary['macro_by_type'];stale_macro=0;core.save(OUT/'best-macro.json',checkpoint)
   else:stale_macro+=1
   if ep%5==0:
    trainraw=predict(model,tr,spm,'train',f'train-e{ep}',progress=True);trainkeys=[{'id':r['id'],'question_type':r['question_type'],'canonical_prediction':json.loads(r['target'])['prediction']} for r in choices];trainsummary,_=score_records(choices,trainkeys,trainraw);core.save(OUT/f'train-full-e{ep}.json',trainsummary)
   core.save(OUT/'progress.json',{'epoch':ep,'stale_overall':stale_acc,'stale_macro':stale_macro,'best_overall':best_acc,'best_macro':best_macro,'checkpoint':checkpoint})
 core.save(OUT/'status.json',{'completed':True,'last_epoch':ep,'best_overall':best_acc,'best_macro':best_macro,'early_stopping':False,'target_epoch':20,'test_used':False})
if __name__=='__main__':main()
