import random, math, time
P=65537

def trim(a):
    a=[c%P for c in a] if a else [0]
    while len(a)>1 and a[-1]==0: a.pop()
    return a
def padd(a,b):
    n=max(len(a),len(b)); r=[0]*n
    for i in range(len(a)): r[i]=(r[i]+a[i])%P
    for i in range(len(b)): r[i]=(r[i]+b[i])%P
    return trim(r)
def pscale(a,s):
    s%=P
    return trim([(c*s)%P for c in a])
def pmul(a,b):
    if (len(a)==1 and a[0]==0) or (len(b)==1 and b[0]==0): return [0]
    r=[0]*(len(a)+len(b)-1)
    for i,ai in enumerate(a):
        if ai==0: continue
        for j,bj in enumerate(b):
            r[i+j]=(r[i+j]+ai*bj)%P
    return trim(r)
def peval(a,x):
    r=0
    for c in reversed(a): r=(r*x+c)%P
    return r
def pdeg(a):
    a=trim(a)
    return -1 if (len(a)==1 and a[0]==0) else len(a)-1

def kernel_vector(M, ncols):
    A=[[x%P for x in row] for row in M]; nrows=len(A)
    where=[-1]*ncols; r=0
    for c in range(ncols):
        piv=None
        for i in range(r,nrows):
            if A[i][c]!=0: piv=i;break
        if piv is None: continue
        A[r],A[piv]=A[piv],A[r]
        inv=pow(A[r][c],-1,P); A[r]=[(x*inv)%P for x in A[r]]
        for i in range(nrows):
            if i!=r and A[i][c]!=0:
                f=A[i][c]; Ar=A[r]; Ai=A[i]
                A[i]=[(Ai[j]-f*Ar[j])%P for j in range(ncols)]
        where[c]=r; r+=1
        if r==nrows: break
    free=[c for c in range(ncols) if where[c]==-1]
    if not free: return None
    fc=free[0]
    v=[0]*ncols; v[fc]=1
    for c in range(ncols):
        if where[c]!=-1:
            row=where[c]; s=0; Arow=A[row]
            for j in range(ncols):
                if j!=c and v[j]: s=(s+Arow[j]*v[j])%P
            v[c]=(-s)%P
    return v

def sudan_interpolate(points,k,D,L):
    mons=[(a,b) for b in range(L+1) for a in range(0, D-(k-1)*b+1)]
    M=[]
    for (xi,yi) in points:
        xp=[pow(xi,a,P) for a in range(D+1)]
        yp=[pow(yi,b,P) for b in range(L+1)]
        M.append([ (xp[a]*yp[b])%P for (a,b) in mons])
    v=kernel_vector(M,len(mons))
    if v is None: return None
    tmp={}
    for idx,(a,b) in enumerate(mons):
        tmp.setdefault(b,{})[a]=v[idx]
    Q=[]
    for b in range(L+1):
        d=tmp.get(b,{}); mx=max(d.keys()) if d else 0
        Q.append(trim([d.get(a,0) for a in range(mx+1)]))
    return Q

def is_yroot(Q,f):
    acc=[0]; fp=[1]
    for b in range(len(Q)):
        acc=padd(acc,pmul(Q[b],fp)); fp=pmul(fp,f)
    return pdeg(acc)==-1
def val(poly):
    for i,c in enumerate(poly):
        if c%P!=0: return i
    return None
def stripx(Q):
    vs=[val(qb) for qb in Q]; vs=[s for s in vs if s is not None]
    if not vs: return Q
    s=min(vs)
    if s==0: return Q
    out=[]
    for qb in Q:
        nb=qb[s:] if len(qb)>s else []
        out.append(trim(nb) if nb else [0])
    return out
def substitute(Q,g):
    Lc=len(Q)-1; newQ=[]
    for t in range(Lc+1):
        acc=[0]
        for j in range(t,Lc+1):
            coef=(math.comb(j,t)%P)*pow(g,j-t,P)%P
            acc=padd(acc,pscale(Q[j],coef))
        acc=[0]*t+acc
        newQ.append(trim(acc))
    return newQ
def evy(poly0,g):
    r=0;gp=1
    for c in poly0:
        r=(r+c*gp)%P; gp=gp*g%P
    return r

def yroots(Qorig,k,cap=20000):
    res=[]; nodes=[0]
    def rec(Q,depth,cur):
        nodes[0]+=1
        if nodes[0]>cap: return
        if cur and is_yroot(Qorig,trim(cur[:])):
            res.append(trim(cur[:])); return
        if depth==k: return
        poly0=[ (Q[b][0] if len(Q[b])>0 else 0) for b in range(len(Q)) ]
        if all(c%P==0 for c in poly0): return
        roots=[g for g in range(P) if evy(poly0,g)==0]
        for g in roots:
            rec(stripx(substitute(Q,g)),depth+1,cur+[g])
    rec(Qorig,0,[])
    seen=set(); out=[]
    for f in res:
        key=tuple(f)
        if key not in seen and pdeg(f)<k:
            seen.add(key); out.append(f)
    return out,nodes[0]

def main():
    rng=random.Random(20260717)
    n=420;k=35;e=230;D=189;L=5
    t=n-e; unique_r=(n-k)//2
    rs=(n/t)**k
    print(f"# HARD GS probe: P={P} n={n} k={k} e={e} t={t} unique_radius={unique_r}")
    print(f"# beyond-unique: e({e})>{unique_r} = {e>unique_r}")
    print(f"# Sudan m=1 radius sqrt(2n(k-1))={math.sqrt(2*n*(k-1)):.1f} (need t>this): t={t} -> {t>math.sqrt(2*n*(k-1))}")
    print(f"# random-subset-solve cost ~ (n/t)^k = 2^{math.log2(rs):.1f}  (must be infeasible)")
    xs=random.Random(1).sample(range(1,P),n)
    f_true=[rng.randrange(P) for _ in range(k)]
    cw=[peval(f_true,x) for x in xs]
    epos=rng.sample(range(n),e); y=cw[:]
    for i in epos:
        b=rng.randrange(P)
        while b==cw[i]: b=rng.randrange(P)
        y[i]=b
    points=list(zip(xs,y))
    T0=time.time()
    Q=sudan_interpolate(points,k,D,L)
    T1=time.time()
    print(f"[interp] Q y-degs={[pdeg(qb) for qb in Q]}  nonzero={any(pdeg(qb)>=0 for qb in Q)}  time={T1-T0:.1f}s")
    print(f"[check ] (y-f_true)|Q = {is_yroot(Q,f_true)}")
    roots,nodes=yroots(Q,k)
    T2=time.time()
    inlist=any(r==f_true for r in roots)
    print(f"[RR    ] candidates={len(roots)} f_true_in_list={inlist} RRnodes={nodes} time={T2-T1:.1f}s")
    print(f"[TOTAL ] oracle wall time = {T2-T0:.1f}s")
    for r in roots:
        print(f"    cand deg{pdeg(r)} agree={sum(1 for (x,yy) in points if peval(r,x)==yy)} == f_true:{r==f_true}")

main()
