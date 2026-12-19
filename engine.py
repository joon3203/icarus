import numpy as np
from core import CONFIG
RATE=CONFIG["rate"]

def init():
    rng=np.random.default_rng(18)
    return [rng.normal(0,.12,(15,12)).astype('float32'),np.zeros(12,'f'),
            rng.normal(0,.08,(24,2)).astype('float32'),np.zeros(2,'f')]

class Model:
    def __init__(self,backend='numpy'):
        self.params=init()
        self.backend=backend
        if backend!='numpy':
            import torch
            self.t=torch
            device='mps' if backend=='auto' and torch.backends.mps.is_available() else 'cpu'
            self.backend='torch-'+device
            self.params=[torch.tensor(a,device=device,requires_grad=True) for a in self.params]
    def predict(self,x):
        # shared causal 3-bar convolution, pooled and last hidden states
        a=np.concatenate([x[:-2],x[1:-1],x[2:]],axis=1)
        w,b,u,d=self.params
        if self.backend=='numpy':
            h=np.tanh(a@w+b)
            r=np.r_[h.mean(0),h[-1]]
            p=1/(1+np.exp(-np.clip(r@u+d,-40,40)))
            self.cache=a,h,r,p.copy()
            return p.astype(float)
        t=self.t
        h=t.tanh(t.as_tensor(a,device=w.device)@w+b)
        self.logits=t.cat([h.mean(0),h[-1]])@u+d
        return self.logits.detach().sigmoid().cpu().numpy().astype(float)
    def learn(self,y):
        if self.backend=='numpy':
            a,h,r,p=self.cache
            dz=(p-y)/2
            dr=self.params[2]@dz
            dh=np.tile(dr[:12]/len(h),(len(h),1))
            dh[-1]+=dr[12:]
            da=dh*(1-h*h)
            for param,g in zip(self.params,[a.T@da,da.sum(0),np.outer(r,dz),dz]):
                param-=RATE*g
        else:
            t=self.t
            t.nn.functional.binary_cross_entropy_with_logits(self.logits,t.as_tensor(y,device=self.logits.device)).backward()
            with t.no_grad():
                for p in self.params:
                    p-=RATE*p.grad
                    p.grad=None
    def weights(self):
        return [x if self.backend=='numpy' else x.detach().cpu().numpy() for x in self.params]

