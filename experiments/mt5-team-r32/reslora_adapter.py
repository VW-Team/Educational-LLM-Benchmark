"""mT5 port of ResLoRA BI+IA identity projections, upstream commit39439f6.
No global PEFT patch. Default scale/dropout match our rank32 control, not paper presets.
"""
import math
import torch
from torch import nn
class ResLoRALinear(nn.Module):
 def __init__(self,base,rank=32,scaling=2.,dropout=.05):
  super().__init__();self.base=base;self.rank=rank;self.scaling=scaling
  din,dout=base.in_features,base.out_features
  assert din%rank==0 and dout%rank==0
  for p in base.parameters():p.requires_grad=False
  self.A=nn.Parameter(torch.empty(rank,din,device=base.weight.device,dtype=base.weight.dtype));self.B=nn.Parameter(torch.zeros(dout,rank,device=base.weight.device,dtype=base.weight.dtype))
  nn.init.kaiming_uniform_(self.A,a=math.sqrt(5));self.A.data.mul_(.0001/math.sqrt(math.sqrt(din/rank)))
  self.dropout=nn.Dropout(dropout)
 @property
 def weight(self):return self.base.weight
 @property
 def bias(self):return self.base.bias
 def forward(self,x):
  z=self.dropout(x);r=self.rank
  projected=z.reshape(*z.shape[:-1],self.base.in_features//r,r).sum(-2)
  bi=projected@self.B.t();a=z@self.A.t()
  ia=a.unsqueeze(-2).expand(*a.shape[:-1],self.base.out_features//r,r).reshape(*a.shape[:-1],self.base.out_features)
  return self.base(x)+self.scaling*(bi+ia)
 def delta(self):
  r=self.rank;din=self.base.in_features;dout=self.base.out_features
  p=torch.eye(r,device=self.A.device,dtype=self.A.dtype).repeat(1,din//r);q=torch.eye(r,device=self.A.device,dtype=self.A.dtype).repeat(dout//r,1)
  return self.scaling*(self.B@p+q@self.A)
