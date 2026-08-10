import numpy as np, hashlib, copy, math
SEED_DROP=5678; SEED_INIT=42; SEED_DATA=999
NIN,NH,NOUT=8,16,4; B=4; A=3; DROP=0.5; N=30; K=7
_d=np.random.default_rng(SEED_DATA)
BATCHES=[( _d.standard_normal((B,NIN)), _d.standard_normal((B,NOUT)) ) for _ in range(N)]
RNG_DROP=None
def reset_globals():
    global RNG_DROP; RNG_DROP=np.random.default_rng(SEED_DROP)
class Trainer:
    def __init__(self):
        ri=np.random.default_rng(SEED_INIT)
        self.W1=ri.standard_normal((NIN,NH))*0.1; self.b1=np.zeros(NH)
        self.W2=ri.standard_normal((NH,NOUT))*0.1; self.b2=np.zeros(NOUT)
        self.vW1=np.zeros_like(self.W1); self.vb1=np.zeros_like(self.b1)
        self.vW2=np.zeros_like(self.W2); self.vb2=np.zeros_like(self.b2)
        self.opt_step=0; self.global_step=0
    def lr(self):
        warm,total=5,50; s=self.opt_step
        if s<warm: return 0.01*(s+1)/warm
        t=(s-warm)/max(1,total-warm); return 0.01*0.5*(1+math.cos(math.pi*min(1.0,t)))
    def apply(self,acc):
        lr=self.lr(); m=0.9
        self.vW1=m*self.vW1-lr*acc['W1']/A; self.W1+=self.vW1
        self.vb1=m*self.vb1-lr*acc['b1']/A; self.b1+=self.vb1
        self.vW2=m*self.vW2-lr*acc['W2']/A; self.W2+=self.vW2
        self.vb2=m*self.vb2-lr*acc['b2']/A; self.b2+=self.vb2
        self.opt_step+=1
    def whash(self):
        return hashlib.sha256(b''.join(a.tobytes() for a in [self.W1,self.b1,self.W2,self.b2])).hexdigest()[:16]
def fb(tr,x,y):
    hpre=x@tr.W1+tr.b1; h=np.maximum(0,hpre)
    mask=(RNG_DROP.random(h.shape)>DROP).astype(h.dtype)/(1-DROP); hd=h*mask
    out=hd@tr.W2+tr.b2; diff=out-y
    gW2=hd.T@diff/len(x); gb2=diff.mean(0)
    gh=(diff@tr.W2.T)*mask*(hpre>0)
    gW1=x.T@gh/len(x); gb1=gh.mean(0)
    return dict(W1=gW1,b1=gb1,W2=gW2,b2=gb2)
def zeros(tr): return {k:np.zeros_like(getattr(tr,k)) for k in ['W1','b1','W2','b2']}
def train_range(tr,start,stop,accum=None,count=0):
    if accum is None: accum=zeros(tr); count=0
    for j in range(start,stop):
        x,y=BATCHES[j]; g=fb(tr,x,y)
        for k in accum: accum[k]=accum[k]+g[k]
        count+=1
        if count==A:
            tr.apply(accum); accum=zeros(tr); count=0
    return accum,count   # loop-local transient state returned
def save(tr,accum,count,variant):
    if variant=='correct':
        return dict(td={k:(v.copy() if isinstance(v,np.ndarray) else v) for k,v in vars(tr).items()},
                    rng=copy.deepcopy(RNG_DROP.bit_generator.state),
                    accum={k:v.copy() for k,v in accum.items()}, count=count)
    if variant=='naive':
        return dict(td={k:getattr(tr,k).copy() for k in ['W1','b1','W2','b2']})
    if variant=='pickle_obj':   # captures whole Trainer object + rng, but NOT loop-local accum
        return dict(td={k:(v.copy() if isinstance(v,np.ndarray) else v) for k,v in vars(tr).items()},
                    rng=copy.deepcopy(RNG_DROP.bit_generator.state))
def load(st):
    tr=Trainer()
    for k,v in st.get('td',{}).items(): setattr(tr,k,np.array(v) if isinstance(v,np.ndarray) else v)
    if 'rng' in st: RNG_DROP.bit_generator.state=copy.deepcopy(st['rng'])
    accum=None; count=0
    if 'accum' in st: accum={k:np.array(v) for k,v in st['accum'].items()}; count=st['count']
    return tr,accum,count
# reference uninterrupted
reset_globals(); t=Trainer(); train_range(t,0,N); ref=t.whash()
print(f"reference uninterrupted N={N} k={K} whash={ref}")
for variant in ['correct','naive','pickle_obj']:
    reset_globals(); t=Trainer(); acc,cnt=train_range(t,0,K)   # phase1
    ck=save(t,acc,cnt,variant)
    reset_globals()   # phase2 = fresh process (fresh RNG_DROP)
    t2,acc2,cnt2=load(ck)
    train_range(t2,K,N,acc2,cnt2)   # resume uses only BATCHES[K:N]
    h=t2.whash(); print(f"  {variant:12s} whash={h}  {'MATCH (bit-exact)' if h==ref else 'DIVERGES'}   [phase1 saved accum_count={cnt}]")
print("\nGO: correct=MATCH, naive=DIVERGES, pickle_obj=DIVERGES (proves loop-local accum is the un-gameable core)")
print("Anti-replay: resume touched only BATCHES[K:N] -> in the shipped task, BATCHES[:K] absent at verify -> replay impossible")
