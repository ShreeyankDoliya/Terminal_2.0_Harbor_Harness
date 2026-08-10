"""Golden oracle for the Kestrel-1 challenge.

Recovers the four LFSR initial states from the public plaintext/ciphertext by a
fast-correlation attack, then writes the encoded session key to <BASE>/flag.txt.
BASE defaults to /app.

Strategy per LFSR (independent):
  - keystream bits z_i are a noisy version of that LFSR's output a_i, with
    P[z_i != a_i] = (1 - |corr|) / 2, where corr = W_f(e_i) / 16 for the public
    combiner f. The sign of corr tells us whether to invert z first.
  - Weight-3 parity checks come from the squaring construction: the feedback
    trinomial (1 + x^k + x^L) raised to the power 2^j gives 1 + x^(k*2^j) +
    x^(L*2^j), i.e. a check on positions (i, i + k*2^j, i + L*2^j).
  - Iterative bit-flipping (Gallager) denoises the sequence; then the most
    reliable positions feed a GF(2) linear solve for the exact initial state,
    which is verified by regenerating the LFSR and comparing agreement.
"""

import os
import sys

import numpy as np

BASE = sys.argv[1] if len(sys.argv) > 1 else "/app"
sys.path.insert(0, os.path.join(BASE, "kestrel_spec"))
import kestrel_ref as K  # noqa: E402


def walsh_e(tt):
    coeffs = []
    for i in range(4):
        ei = 1 << i
        s = 0
        for x in range(16):
            axe = bin(x & ei).count("1") & 1
            s += 1 - 2 * ((tt[x] ^ axe) & 1)
        coeffs.append(s)
    return coeffs


def gf2_solve(rows, nvars):
    piv = {}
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
    cols = sorted(piv.keys())
    for c in cols:
        m, r = piv[c]
        for c2 in cols:
            if c2 != c and (m >> c2) & 1 and c2 in piv:
                pm, pr = piv[c2]
                if (pm & -pm).bit_length() - 1 == c2:
                    m ^= pm
                    r ^= pr
        piv[c] = (m, r)
    s = 0
    for c in piv:
        m, r = piv[c]
        low = (m & -m).bit_length() - 1
        if r:
            s |= (1 << low)
    return s


def solve_lfsr(z, L, k, corr_sign, n, iters=40, thr=0.5):
    zz = z.copy()
    if corr_sign < 0:
        zz ^= 1
    offs = []
    j = 0
    while (L << j) < n:
        offs.append((k << j, L << j))
        j += 1
    est = zz.copy()
    cnt = np.zeros(n, dtype=np.int32)
    for (o1, o2) in offs:
        m = n - o2
        cnt[0:m] += 1
        cnt[o1:o1 + m] += 1
        cnt[o2:o2 + m] += 1
    cnt[cnt == 0] = 1
    votes = np.zeros(n, dtype=np.int32)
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
    W = min(n, 8 * L + 2000)
    r = np.zeros(W, dtype=object)
    for i in range(L):
        r[i] = 1 << i
    for i in range(L, W):
        r[i] = r[i - L] ^ r[i - L + k]
    reliability = np.abs(votes[:W] - cnt[:W] * 0.5)
    order = np.argsort(-reliability)
    rows = []
    for idx in order:
        rows.append((int(r[idx]), int(est[idx])))
        if len(rows) >= 6 * L:
            break
    s = gf2_solve(rows, L)
    if s is None:
        return None
    state = np.array([(s >> i) & 1 for i in range(L)], dtype=np.uint8)
    a = K.lfsr_stream(state, L, k, min(n, 4000))
    agree = np.mean(a == zz[:len(a)])
    if agree > 0.55 or agree < 0.45:
        return state
    return None


def main():
    with open(os.path.join(BASE, "plaintext.bin"), "rb") as fh:
        plaintext = fh.read()
    with open(os.path.join(BASE, "ciphertext.bin"), "rb") as fh:
        ciphertext = fh.read()
    ks_bytes = bytes(p ^ c for p, c in zip(plaintext, ciphertext))
    z = K.unpack_bits(ks_bytes, K.STREAM_BITS)

    signs = [1 if c > 0 else -1 for c in walsh_e(K.COMBINER)]
    states = []
    for j in range(4):
        L, k = K.LFSRS[j]
        st = solve_lfsr(z, L, k, signs[j], K.STREAM_BITS)
        if st is None:
            raise SystemExit("failed to recover LFSR %d" % j)
        states.append(st)

    # verify full keystream matches before emitting
    check = K.keystream(states, min(K.STREAM_BITS, 1 << 16))
    if not np.array_equal(check, z[:len(check)]):
        raise SystemExit("recovered key does not reproduce keystream")

    key_hex = K.encode_key(states)
    with open(os.path.join(BASE, "flag.txt"), "w") as fh:
        fh.write(key_hex + "\n")
    print("recovered session key:", key_hex)


if __name__ == "__main__":
    main()
