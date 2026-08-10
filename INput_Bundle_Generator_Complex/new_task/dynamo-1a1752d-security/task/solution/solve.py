#!/usr/bin/env python3
"""Reference (Oracle) solution for the Halyard key-recovery task.

Recovers the root attestation private key from the published ledger and writes it to
/app/flag.txt.

The relay's nonce generator for one epoch loses its low bits: every bulletin in that
epoch was signed with a nonce k whose bottom L bits are a fixed known value
(k mod 2^L == C). That makes each of those signatures a hidden-number-problem (HNP)
sample, and enough of them from the same epoch pin the epoch subkey by lattice
reduction. The published per-epoch tweak then peels the subkey down to the root key.

Attack outline:
  1. Parse every ledger record (custom halyard-sig-v2 wire format; sig is s||r, and the
     r component is stored XOR-masked per epoch -> unmask before use).
  2. Group records by epoch. For each epoch large enough to be solvable, assume its
     nonces are low-bit biased and build the HNP lattice:
        k = 2^L*w + C,   0 <= w < n/2^L,   k = s^-1 (z + r*d_e)  (mod n)
        => w ≡ A_i*d_e + B_i (mod n)   with   A_i = 2^-L * s_i^-1 * r_i
                                              B_i = 2^-L * (s_i^-1 * z_i - C)
     Reduce a Boneh-Venkatesan embedding lattice; a short vector exposes d_e.
  3. Verify the recovered subkey against the epoch's published public key Q_e. The
     biased epoch is the one that resolves; every other epoch yields nothing.
  4. Peel the published tweak: d_root = (d_e - t_e) mod n, confirm d_root*G == Q_root,
     and emit d_root as 64 lowercase hex + a trailing newline.
"""
import os
import sys

from fpylll import IntegerMatrix, LLL

BASE = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else "/app"
sys.path.insert(0, os.path.join(BASE, "halyard_spec"))
import halyard_ref as H  # noqa: E402

BIAS_L = 12          # fixed low bits of the biased nonces
BIAS_C = 0           # fixed low-bit value (k mod 2^BIAS_L == BIAS_C)
MIN_SIGS = 24        # feasibility floor for the lattice (m*L must exceed log2(n)=256)


def load_ledger(path):
    recs = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                recs.append(H.decode_record(line))
    return recs


def load_keyring(path):
    root = None
    epochs = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if parts[0] == "root":
                root = (int(parts[1], 16), int(parts[2], 16))
            elif parts[0].startswith("epoch"):
                e = int(parts[0][len("epoch"):])
                epochs[e] = {
                    "Q": (int(parts[1], 16), int(parts[2], 16)),
                    "tweak": int(parts[3], 16),
                }
    if root is None:
        raise ValueError("root public key not found in keyring")
    return root, epochs


def recover_subkey(sigs, Q_e):
    """HNP over one epoch's low-bit-biased signatures. sigs: [(r_true, s, z), ...]."""
    n = H.N
    L = BIAS_L
    W = (n >> L) + 1
    inv2L = H.inverse_mod(1 << L, n)
    m = len(sigs)
    Acoef, Bc = [], []
    for (r, s, z) in sigs:
        sinv = H.inverse_mod(s, n)
        Acoef.append(inv2L * (sinv * r % n) % n)
        Bc.append(((inv2L * ((sinv * z - BIAS_C) % n) % n) - W // 2) % n)

    K = 1 << L  # scale residual columns to match the d-coordinate magnitude
    dim = m + 2
    M = [[0] * dim for _ in range(dim)]
    for i in range(m):
        M[i][i] = K * n
    for i in range(m):
        M[m][i] = K * Acoef[i]
    M[m][m] = 1
    for i in range(m):
        M[m + 1][i] = K * Bc[i]
    M[m + 1][m + 1] = W

    IM = IntegerMatrix.from_matrix(M)
    LLL.reduction(IM)
    for i in range(IM.nrows):
        vm = IM[i, m]
        for dc in (vm % n, (-vm) % n):
            if dc != 0 and H.pubkey_from_priv(dc) == Q_e:
                return dc
    return None


def main():
    ledger = load_ledger(os.path.join(BASE, "halyard_ledger.txt"))
    Q_root, epochs = load_keyring(os.path.join(BASE, "halyard_pubkeys.txt"))

    # Group records by epoch, unmasking the stored r into the true r.
    by_epoch = {}
    for rec in ledger:
        e = rec["epoch"]
        r_true = rec["r"] ^ H.r_mask(e)
        z = H.message_hash(e, rec["seq"], rec["payload"])
        by_epoch.setdefault(e, []).append((r_true, rec["s"], z))

    # Try the solvable epochs (largest first) until one resolves its subkey.
    candidates = sorted(by_epoch.items(), key=lambda kv: -len(kv[1]))
    d_root = None
    for e, sigs in candidates:
        if len(sigs) < MIN_SIGS or e not in epochs:
            continue
        d_e = recover_subkey(sigs, epochs[e]["Q"])
        if d_e is None:
            continue
        cand = (d_e - epochs[e]["tweak"]) % H.N
        if H.pubkey_from_priv(cand) == Q_root:
            d_root = cand
            print("recovered subkey for epoch {} -> root key".format(e))
            break

    if d_root is None:
        raise SystemExit("failed to recover the root attestation key")

    out = os.path.join(BASE, "flag.txt")
    with open(out, "w") as f:
        f.write("{:064x}\n".format(d_root))
    print("wrote {}".format(out))
    print("{:064x}".format(d_root))


if __name__ == "__main__":
    main()
