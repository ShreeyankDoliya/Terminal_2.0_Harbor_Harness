#!/usr/bin/env python3
# Candidate-1 probe v2: (a) confirm candidate combiner oracle-free,
# (b) VALIDATE the metric by a PROPER leaky control (must show huge single-reg z),
# (c) two-known diagnostic (reg1,reg2 known -> is reg3 detectable? = BP signal).
import numpy as np
rng = np.random.default_rng(20260718)
L=128; N=1_600_000
REG=[dict(lin=[0,7,38,70,81,96,113],andp=[(11,58),(29,77),(45,101)],a=3,b=64),
     dict(lin=[0,5,31,52,79,90,101],andp=[(9,63),(33,71),(48,97)],a=5,b=70),
     dict(lin=[0,9,26,54,73,88,109],andp=[(13,60),(27,83),(41,99)],a=7,b=59)]
def gen(s,t):
    lin=t['lin'];andp=t['andp'];a=t['a'];b=t['b'];mask=(1<<L)-1
    oa=bytearray(N);ob=bytearray(N)
    for k in range(N):
        oa[k]=(s>>a)&1;ob[k]=(s>>b)&1
        fb=0
        for i in lin: fb^=(s>>i)&1
        for (i,j) in andp: fb^=((s>>i)&1)&((s>>j)&1)
        s=((s>>1)|(fb<<(L-1)))&mask
    return np.frombuffer(bytes(oa),np.uint8),np.frombuffer(bytes(ob),np.uint8)
def si():
    bits=rng.integers(0,2,L,dtype=np.uint8);v=0
    for k in range(L): v|=int(bits[k])<<k
    return v
seeds=[si() for _ in range(3)]
za=[];zb=[]
for i in range(3):
    oa,ob=gen(seeds[i],REG[i]);za.append(oa);zb.append(ob)
za=np.array(za);zb=np.array(zb)
def z(bits):
    m=float(np.mean(1.0-2.0*bits.astype(np.float64)));return m*np.sqrt(len(bits))

g=(zb[0]&zb[1]&zb[2]); ks=za[0]^za[1]^za[2]^g
print("== Candidate (AND3): single-register correlations ==")
w=0
for i in range(3):
    zz=z(ks^za[i]); w=max(w,abs(zz)); print(f" reg{i+1} primary   z={zz:9.2f}")
for i in range(3):
    zz=z(ks^zb[i]); w=max(w,abs(zz)); print(f" reg{i+1} secondary z={zz:9.2f}")
print(f" -> worst single-reg |z|={w:.2f}  (want < 4)")

print("== PROPER leaky control  ks_leak = z1a ^ (z2a & z3a) ==")
ksl=za[0]^(za[1]&za[2])
for i in range(3):
    print(f" reg{i+1} primary   z={z(ksl^za[i]):9.2f}   (reg1 MUST be huge => metric is sensitive)")

print("== Two-known diagnostic (candidate): reg1&reg2 known, is reg3 visible? ==")
print(f" corr(ks ^ z1a ^ z2a , z3a) z={z(ks^za[0]^za[1]^za[2]):9.2f}  (BP signal once 2 regs pinned)")
print(f" corr(ks ^ z1a ^ z2a , z3b) z={z(ks^za[0]^za[1]^zb[2]):9.2f}")
