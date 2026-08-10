# Throwaway off-repo calibration probe for candidate #1 (bytecode-VM key derivation).
# Goal: confirm the DESIGN MECHANISM is (i) recoverable by an invariant-aware "intended"
# solver, (ii) ambiguous for a naive solver that ignores the documented invariant, and
# (iii) SILENT -- the naive wrong key still reproduces ALL public vectors (no partial-
# progress oracle). This isolates Oracle's filter #2. It does NOT run GPT-5.4.
#
# Abstract model of one undocumented opcode used at a key position (single affine layer):
#   key_byte = A*(x+y) + C  (mod 256),  documented GLOBAL invariant: A odd AND C==0 (op(0,0)=0).
# Two public (seed->key) vectors give 2 equations in (A,C). We engineer each opcode so the
# 2 vectors admit EXACTLY TWO consistent (A,C) pairs -- (Atrue,0) and (Atrue+128, 128*sum1) --
# both reproducing both vectors. Only the invariant C==0 selects the true one. On the target
# seed the two interpretations differ by 128 => a naive pick is silently wrong ~50%/opcode.

import random
MOD = 256

def gen_op(rng, s1, s2, st, S):
    for _ in range(20000):
        p = rng.randrange(S); q = rng.randrange(S)
        sum1 = (s1[p] + s1[q]) % MOD
        sum2 = (s2[p] + s2[q]) % MOD
        sumt = (st[p] + st[q]) % MOD
        D = (sum1 - sum2) % MOD
        # sum1 odd => the false (A+128) interpretation gets C=128 (not 0) -> invariant cuts it.
        # D ≡ 2 (mod 4) => gcd(D,256)=2 => exactly two consistent A (differ by 128), fully
        #   vector-consistent (128*D ≡ 0 mod 256). (sumt+sum1) odd => target byte differs by 128.
        if sum1 % 2 == 1 and D % 4 == 2 and (sumt + sum1) % 2 == 1:
            Atrue = rng.randrange(0, 128) * 2 + 1   # odd
            C = 0
            return dict(p=p, q=q, sum1=sum1, sum2=sum2, sumt=sumt,
                        Atrue=Atrue,
                        k1=(Atrue*sum1) % MOD, k2=(Atrue*sum2) % MOD, kt=(Atrue*sumt) % MOD)
    return None

def consistent_pairs(op):
    res = []
    for A in range(256):
        C = (op['k1'] - A*op['sum1']) % MOD
        if (A*op['sum2'] + C) % MOD == op['k2']:
            res.append((A, C))
    return res

def intended_byte(op):                      # invariant-aware: C==0 and A odd
    for (A, C) in consistent_pairs(op):
        if C == 0 and A % 2 == 1:
            return (A*op['sumt'] + C) % MOD
    return None

def naive_byte(rng, op):                     # ignores invariant: pick any consistent pair
    cands = consistent_pairs(op)
    rng.shuffle(cands)
    A, C = cands[0]
    ok_vec = ((A*op['sum1']+C) % MOD == op['k1']) and ((A*op['sum2']+C) % MOD == op['k2'])
    return (A*op['sumt'] + C) % MOD, ok_vec

def run(c, N, master):
    rng = random.Random(master ^ (c*0x9E3779B1))
    S = 8
    intended_ok = 0
    naive_ok = 0
    naive_wrong = 0
    naive_wrong_but_vecs_ok = 0     # silent-failure count
    two_cand = 0; ops_total = 0
    for _ in range(N):
        s1 = [rng.randrange(256) for _ in range(S)]
        s2 = [rng.randrange(256) for _ in range(S)]
        st = [rng.randrange(256) for _ in range(S)]
        ops = []
        bad = False
        for _ in range(c):
            o = gen_op(rng, s1, s2, st, S)
            if o is None: bad = True; break
            ops.append(o)
        if bad: continue
        for o in ops:
            ops_total += 1
            if len(consistent_pairs(o)) == 2: two_cand += 1
        ikey = [intended_byte(o) for o in ops]
        tkey = [o['kt'] for o in ops]
        if ikey == tkey: intended_ok += 1
        nkey = []; all_vecs_ok = True
        for o in ops:
            b, vok = naive_byte(rng, o)
            nkey.append(b); all_vecs_ok = all_vecs_ok and vok
        if nkey == tkey:
            naive_ok += 1
        else:
            naive_wrong += 1
            if all_vecs_ok: naive_wrong_but_vecs_ok += 1
    return dict(c=c, N=N,
                intended=intended_ok/N,
                naive_success=naive_ok/N,
                naive_fail=1-naive_ok/N,
                silent_frac=(naive_wrong_but_vecs_ok/naive_wrong if naive_wrong else 1.0),
                two_cand_frac=(two_cand/ops_total if ops_total else 0))

print("Candidate #1 VM ambiguity/silence calibration probe (abstract single-layer model)")
print("per-opcode consistent interpretations should be exactly 2; naive picks 50/50; intended uses invariant.")
print(f"{'c':>2} {'N':>5} {'intended':>9} {'naive_ok':>9} {'naive_fail':>10} {'silent':>8} {'2cand':>7}")
for c in (1,2,3,4,5):
    r = run(c, 600, master=0x4F5350524559)
    print(f"{r['c']:>2} {r['N']:>5} {r['intended']:>9.3f} {r['naive_success']:>9.3f} "
          f"{r['naive_fail']:>10.3f} {r['silent_frac']:>8.3f} {r['two_cand_frac']:>7.3f}")
print()
print("Interpretation: intended≈1.000 (invariant recovers exact target key);")
print("silent≈1.000 means every naive WRONG key still reproduces all public vectors")
print("=> NO cheap partial-progress oracle (Oracle filter #2 satisfied);")
print("naive_fail rises with ambiguous-opcode count c => difficulty is tunable by c.")
