import random, math
from math import log

def is_probable_prime(n, rng, rounds=16):
    if n < 2: return False
    for sp in (2,3,5,7,11,13,17,19,23,29,31,37):
        if n % sp == 0: return n == sp
    d = n-1; r=0
    while d%2==0: d//=2; r+=1
    for _ in range(rounds):
        a = rng.randrange(2, n-1)
        x = pow(a,d,n)
        if x==1 or x==n-1: continue
        for _ in range(r-1):
            x = x*x % n
            if x==n-1: break
        else:
            return False
    return True

def getprime(bits, rng):
    while True:
        n = rng.getrandbits(bits) | (1<<(bits-1)) | 1
        if is_probable_prime(n, rng): return n

def genkey(bits, rng, e=65537):
    while True:
        p = getprime(bits, rng); q = getprime(bits, rng)
        if p==q: continue
        phi=(p-1)*(q-1)
        if math.gcd(e,phi)!=1: continue
        d=pow(e,-1,phi)
        dp=d%(p-1); dq=d%(q-1)
        N=p*q
        k=(e*d-1)//phi; kp=(e*dp-1)//(p-1); kq=(e*dq-1)//(q-1)
        return dict(p=p,q=q,e=e,d=d,dp=dp,dq=dq,N=N,phi=phi,k=k,kp=kp,kq=kq,L=bits)

def bitsof(v, L): return [ (v>>i)&1 for i in range(L) ]

def make_obs(key, d01, d10, rng):
    L=key['L']; obs={}
    for c in ('p','q','d','dp','dq'):
        tb=bitsof(key[c], L); o=[]
        for b in tb:
            if b==0: o.append(1 if rng.random()<d01 else 0)
            else:    o.append(0 if rng.random()<d10 else 1)
        obs[c]=o
    return obs

def decode(key, obs, d01, d10, beam, correct=True, dsym=None):
    L=key['L']; N=key['N']; e=key['e']; k=key['k']; kp=key['kp']; kq=key['kq']
    if dsym is None: dsym=(d01+d10)/2.0
    if correct:
        l0o0=log(1-d01); l0o1=log(d01); l1o0=log(d10); l1o1=log(1-d10)
        def sc(b,o):
            if b==0: return l0o0 if o==0 else l0o1
            else:    return l1o0 if o==0 else l1o1
    else:
        lm=log(1-dsym); lmm=log(dsym)
        def sc(b,o): return lm if b==o else lmm
    op=obs['p']; oq=obs['q']; od=obs['d']; odp=obs['dp']; odq=obs['dq']
    m=2
    base=(-1 - k*(N-1))%m; d0=((-base))&1
    dp0=((1))&1; dq0=((1))&1
    base=( -1 - kp*0 )%m; dp0=((-base))&1
    base=( -1 - kq*0 )%m; dq0=((-base))&1
    ll0=sc(1,op[0])+sc(1,oq[0])+sc(d0,od[0])+sc(dp0,odp[0])+sc(dq0,odq[0])
    cands=[(ll0,1,1,d0,dp0,dq0)]
    for i in range(1,L):
        mod=1<<(i+1); nxt=[]
        for (ll,p,q,d,dp,dq) in cands:
            for pi in (0,1):
                p_full=p|(pi<<i)
                qi=(((p_full*q - N)%mod)>>i)&1
                q_full=q|(qi<<i)
                phi_full=N-p_full-q_full+1
                di=((-((e*d-1-k*phi_full)%mod))>>i)&1; d_full=d|(di<<i)
                dpi=((-((e*dp-1-kp*(p_full-1))%mod))>>i)&1; dp_full=dp|(dpi<<i)
                dqi=((-((e*dq-1-kq*(q_full-1))%mod))>>i)&1; dq_full=dq|(dqi<<i)
                nll=ll+sc(pi,op[i])+sc(qi,oq[i])+sc(di,od[i])+sc(dpi,odp[i])+sc(dqi,odq[i])
                nxt.append((nll,p_full,q_full,d_full,dp_full,dq_full))
        nxt.sort(key=lambda t:t[0], reverse=True)
        cands=nxt[:beam]
    for c in cands:
        if c[1]*c[2]==N: return True
    return False

def run(bits, pairs, trials, beam, seed=777):
    rng=random.Random(seed)
    print(f"# HS calib: primes={bits}b (N={2*bits}b), beam={beam}, trials={trials}")
    print(f"{'d01':>6} {'d10':>6} {'mean':>6} | {'correct':>8} {'naive':>8}")
    for (d01,d10) in pairs:
        keys=[genkey(bits, rng) for _ in range(trials)]
        cok=0; nok=0
        for key in keys:
            obs=make_obs(key,d01,d10,rng)
            if decode(key,obs,d01,d10,beam,correct=True): cok+=1
            if decode(key,obs,d01,d10,beam,correct=False,dsym=(d01+d10)/2.0): nok+=1
        print(f"{d01:6.3f} {d10:6.3f} {(d01+d10)/2:6.3f} | {cok/trials:8.2f} {nok/trials:8.2f}", flush=True)

if __name__=='__main__':
    pairs=[(0.05,0.22),(0.06,0.24),(0.04,0.26),(0.05,0.25),(0.08,0.22),(0.06,0.20)]
    run(bits=256, pairs=pairs, trials=12, beam=4000)
