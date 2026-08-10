"""
Off-repo probe for task#7 Option (A): Wagner k=4 generalized-birthday.

Question this probe answers empirically:
  Is there a parameter cell where the AUTHOR oracle (clamped Wagner, memory 2^m)
  finishes fast in pure python, while the agent's NAIVE 2-list MITM (memory 2^2m)
  is infeasible? That memory gap is the ONLY asymmetry for a *unique*-solution 4-XOR.

Design:
  - n-bit words, n = 3*m  (Wagner-efficient regime: list size 2^m == 2^(n/3)).
  - 4 lists L0..L3 of 2^m random n-bit words (deterministic seed).
  - Plant one solution (x0*,x1*,x2*,x3*) with XOR == T on all n bits.
  - There are ~2^m solutions total to XOR==T; we disambiguate THE intended one by a
    published w-bit tag = low_w( SHA256(x0||x1||x2||x3) ), w chosen so ~1 survivor.
  - Author/oracle must recover the tuple matching BOTH XOR==T AND the tag.

Oracle strategy tested here (clamped Wagner, single pass):
  clamp low m bits of (x0^x1) to c_left and of (x2^x3) to c_right with
  c_left ^ c_right == low_m(T); sweep clamp value c until the tag matches.
  Cost per clamp ~ 2^m ; number of clamps needed to hit the tagged solution ~ 2^m
  => ~2^2m worst case. We MEASURE how bad it really is and whether the planted
  solution is found reliably.

We run small m to validate correctness + measure time scaling, then extrapolate.
"""
import hashlib, os, time, random

def tagbits(xs, w):
    h = hashlib.sha256(b"".join(x.to_bytes(16,'big') for x in xs)).digest()
    v = int.from_bytes(h, 'big')
    return v & ((1<<w)-1)

def build(m, seed):
    rng = random.Random(seed)
    n = 3*m
    mask = (1<<n)-1
    N = 1<<m
    L = [[rng.getrandbits(n) for _ in range(N)] for _ in range(4)]
    # plant a solution: pick indices, force L0[i0] so XOR==T for a chosen random T
    idx = [rng.randrange(N) for _ in range(4)]
    T = rng.getrandbits(n)
    # set L0[idx0] = T ^ L1[idx1] ^ L2[idx2] ^ L3[idx3]
    L[0][idx[0]] = T ^ L[1][idx[1]] ^ L[2][idx[2]] ^ L[3][idx[3]]
    planted = tuple(L[k][idx[k]] for k in range(4))
    assert planted[0]^planted[1]^planted[2]^planted[3] == T
    return n, mask, N, L, T, idx, planted

def count_solutions(L, T, N):
    # brute count of 4-XOR==T solutions via 2-list MITM (small m only): dict of L0^L1
    from collections import defaultdict
    d = defaultdict(int)
    for a in L[0]:
        for b in L[1]:
            d[a^b]+=1
    cnt=0
    for c in L[2]:
        for e in L[3]:
            cnt += d.get(T^c^e,0)
    return cnt

def wagner_oracle(m, n, mask, N, L, T, want_tag, w):
    """Clamped Wagner sweeping clamp value until XOR==T AND tag matches.
       Returns (solution_tuple, clamps_used, elapsed)."""
    lowm = (1<<m)-1
    Tlow = T & lowm
    t0=time.time()
    # index L0 by low m bits of value, L2 by low m bits
    from collections import defaultdict
    L0by=defaultdict(list); 
    for a in L[0]: L0by[a&lowm].append(a)
    L2by=defaultdict(list)
    for c in L[2]: L2by[c&lowm].append(c)
    # For clamp value cl: left pairs (a,b): a^b low == cl ; right pairs (c,e): c^e low == Tlow^cl
    # Build left list values (a^b) high bits; match right on next m bits, then full check + tag.
    clamps=0
    for cl in range(N):  # up to 2^m clamp values
        clamps+=1
        rl = Tlow ^ cl
        # left: for each b in L1, need a with a_low == b_low ^ cl
        left=defaultdict(list)  # key: mid m bits of (a^b) -> list of (a^b full)
        for b in L[1]:
            key = (b&lowm)^cl
            for a in L0by.get(key,()):
                v=a^b
                left[(v>>m)&lowm].append((v,a,b))
        if not left: continue
        # right: for each e in L3, need c with c_low == e_low ^ rl
        for e in L[3]:
            key=(e&lowm)^rl
            for c in L2by.get(key,()):
                v2=c^e
                midneed=((T>>m)&lowm)^((v2>>m)&lowm)
                for (v,a,b) in left.get(midneed,()):
                    if (a^b^c^e)==T:
                        xs=(a,b,c,e)
                        if tagbits(xs,w)==want_tag:
                            return xs, clamps, time.time()-t0
    return None, clamps, time.time()-t0

def main():
    print(f"{'m':>3} {'n':>3} {'N':>7} {'#sol':>6} {'w':>3} {'found':>6} {'clamps':>7} {'sec':>8}")
    for m in (6,8,10,12):
        n=3*m
        _,mask,N,L,T,idx,planted = build(m, seed=20260718+m)
        nsol = count_solutions(L,T,N) if m<=10 else -1
        w = m+8
        want = tagbits(planted, w)
        sol, clamps, sec = wagner_oracle(m,n,mask,N,L,T,want,w)
        ok = (sol==planted) if sol else False
        print(f"{m:>3} {n:>3} {N:>7} {nsol:>6} {w:>3} {str(ok):>6} {clamps:>7} {sec:>8.2f}")
        if sol and sol!=planted:
            print("   NOTE: found a DIFFERENT tuple with same XOR+tag (tag collision)")
        if not sol:
            print("   NOTE: oracle exhausted all clamps WITHOUT finding tagged solution")

if __name__=="__main__":
    main()
