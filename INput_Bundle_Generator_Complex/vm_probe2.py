# Tightened probe: separate skip accounting; measure intended-solver success AMONG
# WELL-FORMED instances only (retry seeds until all c opcodes are constructible).
# Confirms the real oracle recovers 100% while naive stays silently wrong & tunable.
import random
MOD=256

def gen_op(rng,s1,s2,st,S):
    for _ in range(20000):
        p=rng.randrange(S); q=rng.randrange(S)
        sum1=(s1[p]+s1[q])%MOD; sum2=(s2[p]+s2[q])%MOD; sumt=(st[p]+st[q])%MOD
        D=(sum1-sum2)%MOD
        if sum1%2==1 and D%4==2 and (sumt+sum1)%2==1:
            At=rng.randrange(0,128)*2+1
            return dict(p=p,q=q,sum1=sum1,sum2=sum2,sumt=sumt,At=At,
                        k1=(At*sum1)%MOD,k2=(At*sum2)%MOD,kt=(At*sumt)%MOD)
    return None

def cons(op):
    r=[]
    for A in range(256):
        C=(op['k1']-A*op['sum1'])%MOD
        if (A*op['sum2']+C)%MOD==op['k2']: r.append((A,C))
    return r

def intended_byte(op):
    for (A,C) in cons(op):
        if C==0 and A%2==1: return (A*op['sumt']+C)%MOD
    return None

def naive_byte(rng,op):
    c=cons(op); rng.shuffle(c); A,C=c[0]
    vok=((A*op['sum1']+C)%MOD==op['k1']) and ((A*op['sum2']+C)%MOD==op['k2'])
    return (A*op['sumt']+C)%MOD, vok

def run(c,N,master):
    rng=random.Random(master^(c*0x9E3779B1)); S=8
    completed=0; retries=0
    intended_ok=0; naive_ok=0; naive_wrong=0; silent=0; two=0; opn=0
    while completed<N:
        s1=[rng.randrange(256) for _ in range(S)]
        s2=[rng.randrange(256) for _ in range(S)]
        st=[rng.randrange(256) for _ in range(S)]
        ops=[]; bad=False
        for _ in range(c):
            o=gen_op(rng,s1,s2,st,S)
            if o is None: bad=True; break
            ops.append(o)
        if bad: retries+=1; continue
        completed+=1
        for o in ops:
            opn+=1
            if len(cons(o))==2: two+=1
        if [intended_byte(o) for o in ops]==[o['kt'] for o in ops]: intended_ok+=1
        nk=[]; av=True
        for o in ops:
            b,v=naive_byte(rng,o); nk.append(b); av=av and v
        if nk==[o['kt'] for o in ops]: naive_ok+=1
        else:
            naive_wrong+=1
            if av: silent+=1
    return dict(c=c,completed=completed,retries=retries,
                intended=intended_ok/N, naive_fail=1-naive_ok/N,
                silent=(silent/naive_wrong if naive_wrong else 1.0),
                two=two/opn)

print("Tightened VM ambiguity probe (intended measured among WELL-FORMED instances)")
print(f"{'c':>2} {'N':>5} {'retries':>8} {'intended':>9} {'naive_fail':>10} {'silent':>8} {'2cand':>7}")
for c in (1,2,3,4,5):
    r=run(c,600,0x4F5350524559)
    print(f"{c:>2} {600:>5} {r['retries']:>8} {r['intended']:>9.3f} {r['naive_fail']:>10.3f} {r['silent']:>8.3f} {r['two']:>7.3f}")
print()
print("If intended==1.000 across all c: oracle is reliable (validation gate safe).")
print("silent==1.000: naive wrong key reproduces all vectors => no partial-progress oracle.")
print("Recommend real-task ambiguous-opcode count from naive_fail column (target strong, e.g. c=4 ~0.95).")
