import numpy as np, time

# ---- Tail-biting rate-1/2 convolutional code, K=5 (m=4, 16 states) ----
m=4; MASK=(1<<m)-1; NST=1<<m
G0=0o23; G1=0o35   # standard K=5 taps
def par(x): return bin(x).count("1")&1

nxt=np.zeros((NST,2),int); C0=np.zeros((NST,2),int); C1=np.zeros((NST,2),int)
for s in range(NST):
    for u in range(2):
        w=u|(s<<1)
        C0[s,u]=par(w&G0); C1[s,u]=par(w&G1); nxt[s,u]=w&MASK
pred=[[] for _ in range(NST)]
for s in range(NST):
    for u in range(2):
        pred[nxt[s,u]].append((s,u))
pred_s=np.array([[pred[ns][0][0],pred[ns][1][0]] for ns in range(NST)])
pred_u=np.array([[pred[ns][0][1],pred[ns][1][1]] for ns in range(NST)])
pc0=C0[pred_s,pred_u]; pc1=C1[pred_s,pred_u]      # branch out bits per pred-edge (NST,2)
txpc0=1-2*pc0; txpc1=1-2*pc1

def encode_tb(msg):
    N=len(msg); s=0
    for i in range(m): s|=int(msg[N-1-i])<<i
    s0=s; o0=np.empty(N,int); o1=np.empty(N,int)
    for t in range(N):
        w=int(msg[t])|(s<<1); o0[t]=par(w&G0); o1[t]=par(w&G1); s=w&MASK
    assert s==s0, "tail-biting wrap failed"
    return o0,o1

def viterbi(rx0,rx1,start,end,hard=False):
    N=len(rx0); INF=1e18
    pm=np.full(NST,INF)
    if start is None: pm[:]=0.0
    else: pm[start]=0.0
    bp=np.empty((N,NST),np.int8)
    for t in range(N):
        r0=rx0[t]; r1=rx1[t]
        if hard:
            b0=1 if r0<0 else 0; b1=1 if r1<0 else 0
            bm=(pc0!=b0).astype(float)+(pc1!=b1).astype(float)
        else:
            bm=(r0-txpc0)**2+(r1-txpc1)**2
        cand=pm[pred_s]+bm
        idx=np.argmin(cand,axis=1)
        pm=cand[np.arange(NST),idx]; bp[t]=idx.astype(np.int8)
    es=int(np.argmin(pm)) if end is None else end
    dec=np.empty(N,int); ns=es
    for t in range(N-1,-1,-1):
        k=bp[t,ns]; dec[t]=pred_u[ns,k]; ns=pred_s[ns,k]
    return dec,pm[es]

def decode_tb_exact(rx0,rx1,hard=False):
    bestm=1e18; bestdec=None
    for s0 in range(NST):
        dec,em=viterbi(rx0,rx1,s0,s0,hard=hard)
        if em<bestm: bestm=em; bestdec=dec
    return bestdec

# determinism check
rng=np.random.default_rng(7); mmsg=rng.integers(0,2,256)
o0,o1=encode_tb(mmsg); tx0=1-2*o0; tx1=1-2*o1
n0=np.random.default_rng(7).normal(0,0.8,256)
rxA0=tx0+n0; rxA1=tx1+np.random.default_rng(8).normal(0,0.8,256)
d1=decode_tb_exact(rxA0,rxA1); d2=decode_tb_exact(rxA0,rxA1)
print("determinism(identical rerun):", bool(np.array_equal(d1,d2)))

N=256; seeds=40
print("sigma  intended_exact  zerotail_SOFT_exact  zerotail_HARD_exact  med_intended_time")
for sigma in [0.62,0.72,0.82,0.92]:
    ie=zs=zh=0; times=[]
    for sd in range(seeds):
        rng=np.random.default_rng(1000+sd)
        msg=rng.integers(0,2,N); o0,o1=encode_tb(msg)
        tx0=1-2*o0; tx1=1-2*o1
        rx0=tx0+rng.normal(0,sigma,N); rx1=tx1+rng.normal(0,sigma,N)
        t0=time.time(); di=decode_tb_exact(rx0,rx1,False); times.append(time.time()-t0)
        dzs,_=viterbi(rx0,rx1,0,None,False)   # naive: zero-tail assumption, soft
        dzh,_=viterbi(rx0,rx1,0,None,True)    # naive: zero-tail + hard-decision
        ie+=int(np.array_equal(di,msg)); zs+=int(np.array_equal(dzs,msg)); zh+=int(np.array_equal(dzh,msg))
    print(f"{sigma:.2f}   {ie/seeds:.3f}          {zs/seeds:.3f}               {zh/seeds:.3f}            {np.median(times):.4f}s")
