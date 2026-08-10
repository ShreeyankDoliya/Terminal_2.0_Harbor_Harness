#!/usr/bin/env python3
# Candidate-1 ORACLE-FREEDOM probe (throwaway, off-repo).
# Make-or-break question: from the published keystream ALONE, can an agent
# tell whether ONE register-seed guess is correct? If yes -> cheap
# partial-progress oracle -> the exact leak that killed task#7 v1..v5 -> BAD.
# Design: 3 independent 128-bit NFSRs -> streams; combiner mixes them so no
# single/pair register correlates, only the joint triple reproduces keystream.
import numpy as np

rng = np.random.default_rng(20260718)
L = 128
N = 1_600_000          # 200 KB keystream (design scale)

REG = [
 dict(lin=[0,7,38,70,81,96,113], andp=[(11,58),(29,77),(45,101)], a=3,  b=64),
 dict(lin=[0,5,31,52,79,90,101], andp=[(9,63),(33,71),(48,97)],  a=5,  b=70),
 dict(lin=[0,9,26,54,73,88,109], andp=[(13,60),(27,83),(41,99)], a=7,  b=59),
]

def gen(seed_int, taps):
    s = seed_int; lin = taps['lin']; andp = taps['andp']
    a = taps['a']; b = taps['b']; mask = (1<<L)-1
    oa = bytearray(N); ob = bytearray(N)
    for t in range(N):
        oa[t] = (s>>a)&1; ob[t] = (s>>b)&1
        fb = 0
        for i in lin: fb ^= (s>>i)&1
        for (i,j) in andp: fb ^= ((s>>i)&1) & ((s>>j)&1)
        s = ((s>>1) | (fb<<(L-1))) & mask
    return (np.frombuffer(bytes(oa), np.uint8),
            np.frombuffer(bytes(ob), np.uint8))

def seed_int():
    bits = rng.integers(0,2,L,dtype=np.uint8)
    v = 0
    for k in range(L): v |= int(bits[k])<<k
    return v

seeds = [seed_int() for _ in range(3)]
za=[]; zb=[]
for i in range(3):
    oa,ob = gen(seeds[i], REG[i]); za.append(oa); zb.append(ob)
za = np.array(za); zb = np.array(zb)   # (3,N)

def z_of(bits):
    m = float(np.mean(1.0 - 2.0*bits.astype(np.float64)))  # E[(-1)^bit]
    return m*np.sqrt(len(bits)), m

# ---- Candidate combiner: ks = z1a^z2a^z3a ^ (z1b & z2b & z3b) ----
g  = (zb[0]&zb[1]&zb[2])
ks = za[0]^za[1]^za[2]^g

print("== Candidate combiner (AND3 secondary) ==")
c1=[]
for i in range(3):
    z,m = z_of(ks^za[i]); c1.append(abs(z))
    print(f" single reg{i+1} primary   z={z:9.2f} |m|={abs(m):.6f}")
for i in range(3):
    z,m = z_of(ks^zb[i]); c1.append(abs(z))
    print(f" single reg{i+1} secondary z={z:9.2f} |m|={abs(m):.6f}")
zp,_ = z_of(ks^za[0]^za[1]); print(f" pair  reg1+2 primary  z={zp:9.2f}")
zp,_ = z_of(ks^za[1]^za[2]); print(f" pair  reg2+3 primary  z={zp:9.2f}")
zf,_ = z_of(ks^za[0]^za[1]^za[2]^g)
print(f" FULL model residual    z={zf:9.2f} (huge = exact reproduce, expected)")

# ---- Positive control: leaky majority combiner (expect big single-reg z) ----
gm  = (za[0]&za[1])^(za[1]&za[2])^(za[2]&za[0])
ksm = za[0]^za[1]^za[2]^gm
print("== Positive control (majority, expected LEAK) ==")
for i in range(3):
    z,_ = z_of(ksm^za[i]); print(f" single reg{i+1} primary   z={z:9.2f}")

THR = 4.0
worst = max(c1)
print(f"\nVERDICT single-register oracle-freedom: worst |z|={worst:.2f}  threshold={THR}")
print("PASS: no single-register partial-progress oracle" if worst < THR
      else "FAIL: single-register leak (redesign combiner)")
