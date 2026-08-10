import time
import numpy as np

# 4 primitive trinomials x^L + x^k + 1, pairwise-coprime lengths, total 192 bits.
LFSRS = [(41, 3), (47, 5), (49, 9), (55, 24)]
NBITS = sum(L for L, _ in LFSRS)  # 192
N = 1 << 20  # keystream length


def lfsr_stream(state_bits, L, k, n):
    """Generate n output bits of the Fibonacci LFSR x^L + x^k + 1.
    state_bits: length-L uint8 array = a_0..a_{L-1}. Output a_0..a_{n-1}."""
    a = np.zeros(n, dtype=np.uint8)
    a[:L] = state_bits
    block = L - k  # all deps within past by >= k
    i = L
    while i < n:
        b = min(block, n - i)
        # a[i] = a[i-L] ^ a[i-L+k]
        a[i:i + b] = a[i - L:i - L + b] ^ a[i - L + k:i - L + k + b]
        i += b
    return a


def walsh_e(tt):
    """Return the four Walsh coefficients W_f(e_i) for i=1..4, tt = 16-entry truth table."""
    # W_f(a) = sum_x (-1)^(f(x) ^ a.x)
    coeffs = []
    for i in range(4):
        ei = 1 << i
        s = 0
        for x in range(16):
            axe = bin(x & ei).count("1") & 1
            s += 1 - 2 * ((tt[x] ^ axe) & 1)
        coeffs.append(s)
    return coeffs


def find_combiner():
    """Brute-search all balanced 4-var boolean fns for a BALANCED correlation
    profile: maximize min_i |W_f(e_i)|, then minimize max_i |W_f(e_i)| so no
    single LFSR is a trivial giveaway. Scan all 12870 balanced truth tables."""
    from itertools import combinations
    best_key = None
    best_tt = None
    for ones in combinations(range(16), 8):
        tt = [0] * 16
        for o in ones:
            tt[o] = 1
        w = walsh_e(tt)
        aw = [abs(c) for c in w]
        mn = min(aw)
        mx = max(aw)
        key = (mn, -mx)
        if best_key is None or key > best_key:
            best_key = key
            best_tt = (tt, w)
    return best_tt, best_key[0]


def combine(tt, streams):
    """streams: list of 4 uint8 arrays. Return keystream via truth-table lookup."""
    idx = (streams[0].astype(np.int64)
           | (streams[1].astype(np.int64) << 1)
           | (streams[2].astype(np.int64) << 2)
           | (streams[3].astype(np.int64) << 3))
    ttarr = np.array(tt, dtype=np.uint8)
    return ttarr[idx]


def solve_lfsr(z, L, k, corr_sign, n, iters=40, thr=0.5):
    """Fast-correlation Gallager decode + GF(2) endgame. z = observed bits (uint8).
    corr_sign: +1 if f correlated to this input, -1 if anti. Returns recovered L-bit state or None."""
    zz = z.copy()
    if corr_sign < 0:
        zz ^= 1
    # build squaring-construction weight-3 checks: offsets (0, k*2^j, L*2^j)
    offs = []
    j = 0
    while (L << j) < n:
        offs.append((k << j, L << j))
        j += 1
    est = zz.copy()
    # precompute counts
    cnt = np.zeros(n, dtype=np.int32)
    for (o1, o2) in offs:
        m = n - o2
        cnt[0:m] += 1
        cnt[o1:o1 + m] += 1
        cnt[o2:o2 + m] += 1
    cnt[cnt == 0] = 1
    for _ in range(iters):
        votes = np.zeros(n, dtype=np.int32)
        for (o1, o2) in offs:
            m = n - o2
            synd = est[0:m] ^ est[o1:o1 + m] ^ est[o2:o2 + m]
            votes[0:m] += synd
            votes[o1:o1 + m] += synd
            votes[o2:o2 + m] += synd
        flip = votes > (cnt * thr)
        if not flip.any():
            break
        est[flip] ^= 1
    # endgame: GF(2) solve using most reliable positions
    # r_i = linear map from initial state (L bits) to a_i
    W = min(n, 8 * L + 2000)
    r = np.zeros(W, dtype=object)
    for i in range(L):
        r[i] = 1 << i
    for i in range(L, W):
        r[i] = r[i - L] ^ r[i - L + k]
    reliability = np.abs(votes[:W] - cnt[:W] * 0.5)
    order = np.argsort(-reliability)  # most reliable first
    # take enough equations
    rows = []
    for idx in order:
        rows.append((int(r[idx]), int(est[idx])))
        if len(rows) >= 6 * L:
            break
    s = gf2_solve(rows, L)
    if s is None:
        return None
    state = np.array([(s >> i) & 1 for i in range(L)], dtype=np.uint8)
    # verify
    a = lfsr_stream(state, L, k, min(n, 4000))
    agree = np.mean(a == zz[:len(a)])
    if agree > 0.55 or agree < 0.45:
        return state
    return None


def gf2_solve(rows, nvars):
    """Solve GF(2) system. rows: list of (mask, rhs). Return int solution or None."""
    piv = {}  # col -> (mask, rhs)
    for mask, rhs in rows:
        m, r = mask, rhs
        while m:
            c = (m & -m).bit_length() - 1
            if c in piv:
                pm, pr = piv[c]
                m ^= pm
                r ^= pr
            else:
                piv[c] = (m, r)
                break
        # if m==0 and r==1 -> inconsistent, skip
    s = 0
    # back-substitute: pivots may not be fully reduced; do reduced solve
    cols = sorted(piv.keys())
    # ensure reduced row echelon
    for c in cols:
        m, r = piv[c]
        for c2 in cols:
            if c2 != c and (m >> c2) & 1 and c2 in piv:
                pm, pr = piv[c2]
                if (pm >> c2) & 1 and (pm & -pm).bit_length() - 1 == c2:
                    m ^= pm
                    r ^= pr
        piv[c] = (m, r)
    for c in piv:
        m, r = piv[c]
        low = (m & -m).bit_length() - 1
        if r:
            s |= (1 << low)
    return s


def main():
    rng = np.random.default_rng(12345)
    # generate secret states
    states = [rng.integers(0, 2, size=L, dtype=np.uint8) for L, _ in LFSRS]
    for st in states:
        if not st.any():
            st[0] = 1
    (tt, w), mm = find_combiner()
    print("combiner truth table:", tt)
    print("Walsh e coeffs:", w, "min|W|=", mm, "corr=", [c / 16 for c in w])
    signs = [1 if c > 0 else -1 for c in w]

    t0 = time.time()
    streams = [lfsr_stream(states[i], LFSRS[i][0], LFSRS[i][1], N) for i in range(4)]
    z = combine(tt, streams)
    print("keystream gen %.2fs" % (time.time() - t0))

    recovered = []
    ok = True
    for i in range(4):
        L, k = LFSRS[i]
        t1 = time.time()
        st = solve_lfsr(z, L, k, signs[i], N)
        dt = time.time() - t1
        if st is None:
            print("LFSR %d (L=%d) FAILED in %.1fs" % (i, L, dt))
            ok = False
            recovered.append(None)
        else:
            match = np.array_equal(st, states[i])
            print("LFSR %d (L=%d) recovered in %.1fs match=%s" % (i, L, dt, match))
            recovered.append(st)
            if not match:
                ok = False
    print("TOTAL %.1fs  ALL_OK=%s" % (time.time() - t0, ok))


if __name__ == "__main__":
    main()
