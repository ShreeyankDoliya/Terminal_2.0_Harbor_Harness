"""Reference solver (oracle). Reads only /app/data/{trace.npy,params.json};
writes the recovered secret to /app/flag.txt.

Joint maximum-a-posteriori inference over the NTT butterfly network: each
intermediate is reconstructed from its two additive shares, and the shares are
tied together through the twiddle multiplications and butterfly additions along
the whole transform, so the secret coefficients are pinned jointly rather than
one at a time.
"""
import os
import json
import numpy as np

CAND = np.array([-2, -1, 0, 1, 2], dtype=np.int64)
PRIOR_PENALTY = 80.0
BEAM = 2000


def hw_factory(mask):
    def hw(v):
        return bin(int(v) & mask).count("1")
    return hw


def logsumexp(a, axis=None):
    m = np.max(a, axis=axis, keepdims=True)
    out = m + np.log(np.sum(np.exp(a - m), axis=axis, keepdims=True))
    if axis is None:
        return float(out.reshape(()))
    return np.squeeze(out, axis=axis)


def butterfly_graph(n, L, q, omega):
    bfs = []
    for l in range(L):
        stride = 1 << l
        for k in range(0, n, 2 * stride):
            for j in range(stride):
                w = pow(int(omega), (n // (2 * stride)) * j, int(q))
                bfs.append((l, k + j, k + j + stride, w))
    return bfs


def build_share_pairs(bfs, N, L):
    state_pairs = [[[] for _ in range(N)] for _ in range(L + 1)]
    prod_pairs = [None] * len(bfs)
    for bf_idx, (l, a_pos, b_pos, w) in enumerate(bfs):
        base = 10 * bf_idx
        state_pairs[l][a_pos].append((base + 0, base + 1))
        state_pairs[l][b_pos].append((base + 2, base + 3))
        state_pairs[l + 1][a_pos].append((base + 6, base + 7))
        state_pairs[l + 1][b_pos].append((base + 8, base + 9))
        prod_pairs[bf_idx] = (base + 4, base + 5)
    return state_pairs, prod_pairs


def combine_one_pair(trace, sigma, hw_arr, share_pair, s1_grid, s2_grid):
    L1 = float(trace[share_pair[0]])
    L2 = float(trace[share_pair[1]])
    term1 = -((L1 - hw_arr) ** 2) / (2 * sigma ** 2)
    term2 = -((L2 - hw_arr) ** 2) / (2 * sigma ** 2)
    M = term1[s1_grid] + term2[s2_grid]
    return logsumexp(M, axis=1)


def compute_all_obs(trace, sigma, state_pairs, prod_pairs, N, Q, L, hw):
    hw_arr = np.array([hw(v) for v in range(Q)], dtype=np.float64)
    s1_grid = np.arange(Q)[None, :]
    s2_grid = (np.arange(Q)[:, None] - s1_grid) % Q

    state_obs = np.zeros((L + 1, N, Q))
    for l in range(L + 1):
        for pos in range(N):
            total = np.zeros(Q)
            for sp in state_pairs[l][pos]:
                total += combine_one_pair(trace, sigma, hw_arr, sp, s1_grid, s2_grid)
            state_obs[l, pos] = total

    prod_obs = np.zeros((len(prod_pairs), Q))
    for bf_idx, sp in enumerate(prod_pairs):
        prod_obs[bf_idx] = combine_one_pair(trace, sigma, hw_arr, sp, s1_grid, s2_grid)

    return state_obs, prod_obs


def apply_cbd_prior(state_obs, Q):
    cand_mod = (CAND % Q).astype(np.int64)
    penalty = np.full(Q, -PRIOR_PENALTY)
    penalty[cand_mod] = 0.0
    state_obs[0] += penalty[None, :]
    return state_obs


def build_level0_atoms(bfs, state_obs, prod_obs, Q):
    atoms = []
    cand_arr = CAND.astype(np.int64)
    s_a = np.repeat(cand_arr, len(cand_arr))
    s_b = np.tile(cand_arr, len(cand_arr))
    v_a = s_a % Q
    v_b = s_b % Q

    for bf_idx, (l, a_pos, b_pos, w) in enumerate(bfs):
        if l != 0:
            continue
        prod0 = (w * v_b) % Q
        state1_a = (v_a + prod0) % Q
        state1_b = (v_a - prod0) % Q

        score = (state_obs[0, a_pos, v_a]
                 + state_obs[0, b_pos, v_b]
                 + prod_obs[bf_idx, prod0]
                 + state_obs[1, a_pos, state1_a]
                 + state_obs[1, b_pos, state1_b])

        atoms.append(dict(
            positions=(a_pos, b_pos),
            s=np.stack([s_a, s_b], axis=1),
            score=score,
        ))
    return atoms


def find_atom_pairs_to_merge(atoms, layer_idx, bfs):
    pos_to_atom = {}
    for i, a in enumerate(atoms):
        for p in a['positions']:
            pos_to_atom[p] = i
    pairs_set = set()
    for bf_idx, (l, a_pos, b_pos, w) in enumerate(bfs):
        if l != layer_idx:
            continue
        la = pos_to_atom[a_pos]
        ra = pos_to_atom[b_pos]
        if la == ra:
            continue
        pairs_set.add((min(la, ra), max(la, ra)))
    return sorted(pairs_set)


def merge_two_atoms(left, right, bfs, state_obs, prod_obs, merge_layer, beam, Q):
    lp = list(left['positions'])
    rp = list(right['positions'])
    merged_positions = lp + rp
    K_l = left['s'].shape[0]
    K_r = right['s'].shape[0]
    K = K_l * K_r

    s_full = np.concatenate([
        np.repeat(left['s'], K_r, axis=0),
        np.tile(right['s'], (K_l, 1)),
    ], axis=1)
    base_score = np.repeat(left['score'], K_r) + np.tile(right['score'], K_l)

    pos_to_local = {p: i for i, p in enumerate(merged_positions)}
    state = (s_full % Q).astype(np.int64)

    for lyr in range(merge_layer):
        for bf_idx, (l, a_pos, b_pos, w) in enumerate(bfs):
            if l != lyr:
                continue
            if a_pos not in pos_to_local or b_pos not in pos_to_local:
                continue
            la = pos_to_local[a_pos]
            lb = pos_to_local[b_pos]
            in1 = state[:, la].copy()
            in2 = state[:, lb].copy()
            state[:, la] = (in1 + w * in2) % Q
            state[:, lb] = (in1 - w * in2) % Q

    delta = np.zeros(K)
    for bf_idx, (l, a_pos, b_pos, w) in enumerate(bfs):
        if l != merge_layer:
            continue
        if a_pos not in pos_to_local or b_pos not in pos_to_local:
            continue
        la = pos_to_local[a_pos]
        lb = pos_to_local[b_pos]
        in1 = state[:, la]
        in2 = state[:, lb]
        prod_val = (w * in2) % Q
        state_out1 = (in1 + prod_val) % Q
        state_out2 = (in1 - prod_val) % Q

        delta += prod_obs[bf_idx, prod_val]
        delta += state_obs[merge_layer + 1, a_pos, state_out1]
        delta += state_obs[merge_layer + 1, b_pos, state_out2]

        state[:, la] = state_out1
        state[:, lb] = state_out2

    total = base_score + delta
    if total.shape[0] > beam:
        idx = np.argpartition(-total, beam - 1)[:beam]
        s_full = s_full[idx]
        total = total[idx]

    return dict(
        positions=tuple(merged_positions),
        s=s_full,
        score=total,
    )


def serialize_secret(s, q):
    b = bytearray()
    for c in s:
        r = int(c) % q
        b.append((r >> 8) & 0xFF)
        b.append(r & 0xFF)
    return b.hex()


def main():
    with open("/app/data/params.json") as f:
        p = json.load(f)
    N = int(p["n"])
    Q = int(p["q"])
    L = int(p["layers"])
    OMEGA = int(p["omega"])
    SIGMA = float(p["sigma"])

    MASK = 0x1FF if Q == 257 else 0xFFF
    hw = hw_factory(MASK)

    raw = np.load("/app/data/trace.npy").astype(np.float64)
    trace = raw.reshape(-1)

    bfs = butterfly_graph(N, L, Q, OMEGA)
    state_pairs, prod_pairs = build_share_pairs(bfs, N, L)
    state_obs, prod_obs = compute_all_obs(trace, SIGMA, state_pairs, prod_pairs, N, Q, L, hw)
    state_obs = apply_cbd_prior(state_obs, Q)

    atoms = build_level0_atoms(bfs, state_obs, prod_obs, Q)
    for merge_layer in range(1, L):
        pairs = find_atom_pairs_to_merge(atoms, merge_layer, bfs)
        atoms = [merge_two_atoms(atoms[li], atoms[ri], bfs, state_obs, prod_obs,
                                 merge_layer, BEAM, Q) for li, ri in pairs]

    root = atoms[0]
    best = int(np.argmax(root['score']))
    best_s = root['s'][best]
    recovered = np.zeros(N, dtype=np.int64)
    for i, pos in enumerate(root['positions']):
        recovered[pos] = int(best_s[i])

    flag = serialize_secret(recovered, Q)
    os.makedirs("/app", exist_ok=True)
    with open("/app/flag.txt", "w") as f:
        f.write(flag + "\n")


if __name__ == "__main__":
    main()
