import numpy as np, hashlib, copy, math

SEED_DATA=1234; SEED_DROP=5678; SEED_INIT=42
NIN,NH,NOUT=8,16,4
NTRAIN=40; B=4; A=3; DROP=0.5

_rng=np.random.default_rng(999)
X=_rng.standard_normal((NTRAIN,NIN)); Y=_rng.standard_normal((NTRAIN,NOUT))

class Trainer:
    def __init__(self):
        ri=np.random.default_rng(SEED_INIT)
        self.W1=ri.standard_normal((NIN,NH))*0.1; self.b1=np.zeros(NH)
        self.W2=ri.standard_normal((NH,NOUT))*0.1; self.b2=np.zeros(NOUT)
        self.vW1=np.zeros_like(self.W1); self.vb1=np.zeros_like(self.b1)
        self.vW2=np.zeros_like(self.W2); self.vb2=np.zeros_like(self.b2)
        self.rng_data=np.random.default_rng(SEED_DATA)
        self.rng_drop=np.random.default_rng(SEED_DROP)
        self.opt_step=0; self.global_step=0; self.epoch=0
        self.perm=self.rng_data.permutation(NTRAIN); self.pos=0
        self._zero_accum()
    def _zero_accum(self):
        self.grad_accum=dict(W1=np.zeros_like(self.W1),b1=np.zeros_like(self.b1),
                             W2=np.zeros_like(self.W2),b2=np.zeros_like(self.b2))
        self.accum_count=0
    def lr(self):
        warm,total=5,50; s=self.opt_step
        if s<warm: return 0.01*(s+1)/warm
        t=(s-warm)/max(1,(total-warm)); return 0.01*0.5*(1+math.cos(math.pi*min(1.0,t)))
    def _next_batch(self):
        if self.pos>=NTRAIN:
            self.epoch+=1; self.perm=self.rng_data.permutation(NTRAIN); self.pos=0
        idx=self.perm[self.pos:self.pos+B]; self.pos+=B; return idx
    def _fb(self,idx):
        x=X[idx]; y=Y[idx]
        hpre=x@self.W1+self.b1; h=np.maximum(0,hpre)
        mask=(self.rng_drop.random(h.shape)>DROP).astype(h.dtype)/(1-DROP); hd=h*mask
        out=hd@self.W2+self.b2; diff=out-y
        gW2=hd.T@diff/len(idx); gb2=diff.mean(0)
        gh=(diff@self.W2.T)*mask*(hpre>0)
        gW1=x.T@gh/len(idx); gb1=gh.mean(0)
        return dict(W1=gW1,b1=gb1,W2=gW2,b2=gb2)
    def step(self):
        g=self._fb(self._next_batch())
        for k in self.grad_accum: self.grad_accum[k]+=g[k]
        self.accum_count+=1
        if self.accum_count==A:
            lr=self.lr(); m=0.9
            self.vW1=m*self.vW1-lr*self.grad_accum['W1']/A; self.W1+=self.vW1
            self.vb1=m*self.vb1-lr*self.grad_accum['b1']/A; self.b1+=self.vb1
            self.vW2=m*self.vW2-lr*self.grad_accum['W2']/A; self.W2+=self.vW2
            self.vb2=m*self.vb2-lr*self.grad_accum['b2']/A; self.b2+=self.vb2
            self.opt_step+=1; self._zero_accum()
        self.global_step+=1
    def whash(self):
        return hashlib.sha256(b''.join(a.tobytes() for a in [self.W1,self.b1,self.W2,self.b2])).hexdigest()[:16]
    def full_state(self):
        return dict(W1=self.W1.copy(),b1=self.b1.copy(),W2=self.W2.copy(),b2=self.b2.copy(),
            vW1=self.vW1.copy(),vb1=self.vb1.copy(),vW2=self.vW2.copy(),vb2=self.vb2.copy(),
            rng_data=copy.deepcopy(self.rng_data.bit_generator.state),
            rng_drop=copy.deepcopy(self.rng_drop.bit_generator.state),
            opt_step=self.opt_step,global_step=self.global_step,epoch=self.epoch,
            perm=self.perm.copy(),pos=self.pos,
            grad_accum={k:v.copy() for k,v in self.grad_accum.items()},accum_count=self.accum_count)
    def load_state(self,st):
        for k in ['W1','b1','W2','b2','vW1','vb1','vW2','vb2','perm']:
            if k in st: setattr(self,k,np.array(st[k]))
        if 'rng_data' in st: self.rng_data.bit_generator.state=copy.deepcopy(st['rng_data'])
        if 'rng_drop' in st: self.rng_drop.bit_generator.state=copy.deepcopy(st['rng_drop'])
        for k in ['opt_step','global_step','epoch','pos','accum_count']:
            if k in st: setattr(self,k,st[k])
        if 'grad_accum' in st: self.grad_accum={kk:np.array(vv) for kk,vv in st['grad_accum'].items()}

def uninterrupted(N):
    t=Trainer()
    for _ in range(N): t.step()
    return t.whash()

def resume(N,k,variant):
    t=Trainer()
    for _ in range(k): t.step()
    full=t.full_state()
    ac=t.accum_count; pos=t.pos
    if variant=='correct': saved=full
    elif variant=='naive': saved={kk:full[kk] for kk in ['W1','b1','W2','b2','vW1','vb1','vW2','vb2']}
    elif variant=='thorough_no_accumbuf': saved={kk:full[kk] for kk in full if kk!='grad_accum'}
    t2=Trainer(); t2.load_state(saved)
    for _ in range(N-k): t2.step()
    return t2.whash(),ac,pos

N,k=30,7
ref=uninterrupted(N)
print(f"checkpoint point k={k}: mid-window(accum_count!=0) and mid-epoch(pos!=0) required")
print(f"reference uninterrupted N={N} whash={ref}")
for v in ['correct','naive','thorough_no_accumbuf']:
    h,ac,pos=resume(N,k,v)
    match = (h==ref)
    tag = "MATCH (bit-exact)" if match else "DIVERGES"
    print(f"  {v:24s} whash={h}  {tag}   [at k: accum_count={ac} pos={pos}]")
print()
print("GO criteria: correct=MATCH, naive=DIVERGES, thorough_no_accumbuf=DIVERGES")
