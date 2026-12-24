import torch,json
from torch import nn
from reslora_adapter import ResLoRALinear
records=[]
for din,dout in [(512,384),(384,512),(512,1024),(1024,512)]:
 torch.manual_seed(42);layer=ResLoRALinear(nn.Linear(din,dout,bias=False).cuda(),dropout=0).eval();x=torch.randn(2,3,din,device="cuda");y=layer(x);dense=nn.functional.linear(x,layer.base.weight+layer.delta());err=float((y-dense).abs().max());assert torch.allclose(y,dense,atol=3e-6,rtol=2e-5)
 y.square().mean().backward();assert layer.A.grad.abs().sum()>0 and layer.B.grad.abs().sum()>0 and layer.base.weight.grad is None
 clone=ResLoRALinear(nn.Linear(din,dout,bias=False).cuda(),dropout=0).eval();clone.load_state_dict(layer.state_dict());assert torch.equal(y,clone(x))
 records.append({"in":din,"out":dout,"max_dense_merge_error":err,"both_factors_receive_gradient":True,"base_frozen":True,"reload_exact":True})
print(json.dumps({"passed":True,"cases":records},indent=2))
