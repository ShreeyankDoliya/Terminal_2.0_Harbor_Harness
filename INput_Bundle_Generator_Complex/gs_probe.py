import random, math
P=251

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
def pdivmod(a,b):
    a=trim(a[:]); b=trim(b[:]); db=pdeg(b)
    if db<0: raise ZeroDivisionError
    inv=pow(b[-1],-1,P); q=[0]*max(1,pdeg(a)-db+1)
    a=a[:]
    while pdeg(a)>=db:
        d=pdeg(a); coef=(a[-1]*inv)%P; sh=d-db
        q[sh]=coef
        for i in range(len(b)):
            a[sh+i]=(a[sh+i]-coef*b[i])%P
        a=trim(a)
    return trim(q),trim(a)

def kernel_vector(M, ncols, skip=0):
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
                f=A[i][c]; A[i]=[(A[i][j]-f*A[r][j])%P for j in range(ncols)]
        where[c]=r; r+=1
        if r==nrows: break
    free=[c for c in range(ncols) if where[c]==-1]
    if not free: return None
    fc=free[min(skip,len(free)-1)]
    v=[0]*ncols; v[fc]=1
    for c in range(ncols):
        if where[c]!=-1:
            row=where[c]; s=0
            for j in range(ncols):
                if j!=c: s=(s+A[row][j]*v[j])%P
            v[c]=(-s)%P
    return v

def sudan_interpolate(points,k,D,L):
    mons=[(a,b) for b in range(L+1) for a in range(0, D-(k-1)*b+1)]
    M=[]
    for (xi,yi) in points:
        M.append([ (pow(xi,a,P)*pow(yi,b,P))%P for (a,b) in mons])
    v=kernel_vector(M,len(mons))
    if v is None: return None
    Q=[[0] for _ in range(L+1)]
    tmp={}
    for idx,(a,b) in enumerate(mons):
        tmp.setdefault(b,{})[a]=v[idx]
    for b in range(L+1):
        d=tmp.get(b,{}); mx=max(d.keys()) if d else 0
        Q[b]=trim([d.get(a,0) for a in range(mx+1)])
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

def yroots(Qorig,k):
    res=[]
    def rec(Q,depth,cur):
        if is_yroot(Qorig,trim(cur[:] if cur else [0])) and cur:
            res.append(trim(cur[:]))
        if depth==k: return
        poly0=[ (Q[b][0] if len(Q[b])>0 else 0) for b in range(len(Q)) ]
        if all(c%P==0 for c in poly0):
            return
        roots=[g for g in range(P) if evy(poly0,g)==0]
        for g in roots:
            Q2=stripx(substitute(Q,g))
            rec(Q2,depth+1,cur+[g])
    rec(Qorig,0,[])
    seen=set(); out=[]
    for f in res:
        key=tuple(f)
        if key not in seen and pdeg(f)<k:
            seen.add(key); out.append(f)
    return out

def berlekamp_welch(points,k,eb):
    # unknowns: E_0..E_eb (eb+1), N_0..N_{eb+k-1}
    nE=eb+1; nN=eb+k; ncols=nE+nN
    M=[]
    for (xi,yi) in points:
        row=[0]*ncols
        for a in range(nN): row[nE+a]=pow(xi,a,P)          # +N(x_i)
        for a in range(nE): row[a]=(-yi*pow(xi,a,P))%P     # -y_i E(x_i)
        M.append(row)
    v=kernel_vector(M,ncols)
    if v is None: return None
    E=trim(v[:nE]); N=trim(v[nE:])
    if pdeg(E)<0: return None
    q,r=pdivmod(N,E)
    if pdeg(r)>=0: return None
    return trim(q)

def main():
    rng=random.Random(20260717)
    n=30;k=5;e=14;D=15;L=3
    unique_r=(n-k)//2
    xs=list(range(1,n+1))
    f_true=[rng.randrange(P) for _ in range(k)]
    cw=[peval(f_true,x) for x in xs]
    err_pos=rng.sample(range(n),e)
    y=cw[:]
    for i in err_pos:
        bad=rng.randrange(P)
        while bad==cw[i]: bad=rng.randrange(P)
        y[i]=bad
    points=list(zip(xs,y))
    print(f"# GS probe: P={P} n={n} k={k} e={e} unique_radius={unique_r} (e>{unique_r} => beyond unique)")
    print(f"# f_true = {f_true}")
    Q=sudan_interpolate(points,k,D,L)
    nz = Q is not None and any(pdeg(qb)>=0 for qb in Q)
    print(f"[1] Q exists (nonzero) : {nz}")
    print(f"    Q y-degrees        : {[pdeg(qb) for qb in Q]}")
    print(f"[2] (y-f_true) | Q     : {is_yroot(Q,f_true)}   <-- decisive: interpolation encodes f_true")
    bw=berlekamp_welch(points,k,unique_r)
    print(f"[3] Berlekamp-Welch unique-decode recovers f_true : {bw==f_true}  (got {bw})  <-- expect False (beyond unique)")
    roots=yroots(Q,k)
    inlist = any(r==f_true for r in roots)
    print(f"[4] Roth-Ruckenstein y-roots found : {len(roots)} candidates; f_true in list: {inlist}")
    for r in roots: print(f"      cand deg{pdeg(r)}: {r}  agree={sum(1 for (x,yy) in points if peval(r,x)==yy)}")
    print(f"# list-size>1 motivates checksum disambiguator: list={len(roots)}")

main()
