import numpy as np, math
SEED_INIT=42; SEED_DROP=5678
NIN,NH,NOUT=16,32,8; A=4; DROP=0.5; MOM=0.9; WARM=10; TOTAL=120
RNG_DROP=None
def reset_rng(seed=SEED_DROP):
    global RNG_DROP; RNG_DROP=np.random.default_rng(seed)
def get_rng_state(): return RNG_DROP.bit_generator.state
def set_rng_state(s):
    global RNG_DROP; RNG_DROP.bit_generator.state=s
class Trainer:
    def __init__(self):
        ri=np.random.default_rng(SEED_INIT)
        self.W1=ri.standard_normal((NIN,NH))*0.1; self.b1=np.zeros(NH)
        self.W2=ri.standard_normal((NH,NOUT))*0.1; self.b2=np.zeros(NOUT)
        self.vW1=np.zeros_like(self.W1); self.vb1=np.zeros_like(self.b1)
        self.vW2=np.zeros_like(self.W2); self.vb2=np.zeros_like(self.b2)
        self.opt_step=0; self.global_step=0
    def lr(self):
        s=self.opt_step
        if s<WARM: return 0.02*(s+1)/WARM
        t=(s-WARM)/max(1,TOTAL-WARM); return 0.02*0.5*(1+math.cos(math.pi*min(1.0,t)))
    def apply(self,acc):
        lr=self.lr()
        self.vW1=MOM*self.vW1-lr*acc['W1']/A; self.W1+=self.vW1
        self.vb1=MOM*self.vb1-lr*acc['b1']/A; self.b1+=self.vb1
        self.vW2=MOM*self.vW2-lr*acc['W2']/A; self.W2+=self.vW2
        self.vb2=MOM*self.vb2-lr*acc['b2']/A; self.b2+=self.vb2
        self.opt_step+=1
def forward_backward(tr,x,y):
    hpre=x@tr.W1+tr.b1; h=np.maximum(0.0,hpre)
    mask=(RNG_DROP.random(h.shape)>DROP).astype(np.float64)/(1-DROP); hd=h*mask
    out=hd@tr.W2+tr.b2; diff=out-y
    gW2=hd.T@diff/len(x); gb2=diff.mean(0)
    gh=(diff@tr.W2.T)*mask*(hpre>0)
    gW1=x.T@gh/len(x); gb1=gh.mean(0)
    return {'W1':gW1,'b1':gb1,'W2':gW2,'b2':gb2}
def zeros_params(tr): return {k:np.zeros_like(getattr(tr,k)) for k in ['W1','b1','W2','b2']}
def train_range(tr,batches,accum=None,count=0):
    if accum is None: accum=zeros_params(tr); count=0
    for x,y in batches:
        g=forward_backward(tr,x,y)
        for k in accum: accum[k]=accum[k]+g[k]
        count+=1
        if count==A:
            tr.apply(accum); accum=zeros_params(tr); count=0
        tr.global_step+=1
    return accum,count
def weights_vector(tr):
    return np.concatenate([tr.W1.ravel(),tr.b1,tr.W2.ravel(),tr.b2])
def load_batches(path):
    d=np.load(path); X=d['X']; Y=d['Y']
    return [(X[i],Y[i]) for i in range(len(X))]

# ---- trusted reference helpers (verifier-only) ----
import os, hashlib
def gen(seed, nsteps, B, outdir, K):
    rng=np.random.default_rng(seed)
    X=rng.standard_normal((nsteps,B,NIN)); Y=rng.standard_normal((nsteps,B,NOUT))
    os.makedirs(outdir,exist_ok=True)
    np.savez(os.path.join(outdir,'batches_phase1.npz'),X=X[:K],Y=Y[:K])
    np.savez(os.path.join(outdir,'batches_phase2.npz'),X=X[K:],Y=Y[K:])
def full_run_hash(datadir):
    reset_rng()
    b=load_batches(os.path.join(datadir,'batches_phase1.npz'))+load_batches(os.path.join(datadir,'batches_phase2.npz'))
    tr=Trainer(); train_range(tr,b)
    return hashlib.sha256(weights_vector(tr).tobytes()).hexdigest()
