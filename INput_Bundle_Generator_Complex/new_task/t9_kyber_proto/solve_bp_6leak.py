"""
solve_bp_6leak.py - SASCA reference oracle for the Primas-style 6-leak layout.

Reads ONLY trace.npy.  No expected_s.txt / layout_truth.json.

Implements max-product SASCA on the NTT factor graph via dynamic programming
on the FFT junction tree (pair -> quad -> octet -> full).  Each butterfly
contributes soft information on FIVE intermediate values:
    in1, in2, prod = w*in2, out1 = in1+prod, out2 = in1-prod
Each intermediate is masked with fresh uniform shares mod q and both share
HWs leak; state values 1..L-1 additionally get a second independent share
pair from the next layer's in1/in2 leak (mask refresh across operations),
raising to two 2nd-order-combined obs per middle-layer state.

Level assignments (a state or prod obs is scored at the lowest atom level
that fully determines its value):
    Level 0 (pair):    state[0][a,b], state[1][a,b], prod at bf(l=0,a,b)
    Level 1 (quad):    state[2][all pos in quad],   prod at bfs(l=1) in quad
    Level 2 (octet):   state[3][all pos in octet],  prod at bfs(l=2) in octet
    Level 3 (root):    state[4][all pos],           prod at bfs(l=3)

Beam-prunes to top BEAM=2000 configs per atom above level 1; unpruned root
would need 5^16 configs.
"""
import numpy as np
import sys
import time

N = 16
Q = 257
L = 4
OMEGA = 249
CAND = np.array([-2, -1, 0, 1, 2], dtype=np.int64)
BEAM = 2000
PRIOR_PENALTY = 80.0


def hw(v):
    return bin(int(v) & 0x1FF).count("1")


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
                w_exp = (n // (2 * stride)) * j
                w = pow(int(omega), int(w_exp), int(q))
                bfs.append((l, k + j, k + j + stride, w))
    return bfs


def build_share_pairs(bfs):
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


def compute_all_obs(trace, sigma, state_pairs, prod_pairs):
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


def apply_cbd_prior(state_obs):
    cand_mod = (CAND % Q).astype(np.int64)
    penalty = np.full(Q, -PRIOR_PENALTY)
    penalty[cand_mod] = 0.0
    state_obs[0] += penalty[None, :]
    return state_obs


def build_level0_atoms(bfs, state_obs, prod_obs):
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


def merge_two_atoms(left, right, bfs, state_obs, prod_obs, merge_layer, beam):
    lp = list(left['positions'])
    rp = list(right['positions'])
    merged_positions = lp + rp
    K_l = left['s'].shape[0]
    K_r = right['s'].shape[0]
    K = K_l * K_r
    atom_size = len(merged_positions)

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


def main():
    sigma = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
    t0 = time.time()
    trace = np.load("trace.npy").astype(np.float64)
    bfs = butterfly_graph(N, L, Q, OMEGA)
    state_pairs, prod_pairs = build_share_pairs(bfs)

    state_obs, prod_obs = compute_all_obs(trace, sigma, state_pairs, prod_pairs)
    state_obs = apply_cbd_prior(state_obs)

    atoms = build_level0_atoms(bfs, state_obs, prod_obs)

    for merge_layer in range(1, L):
        pairs = find_atom_pairs_to_merge(atoms, merge_layer, bfs)
        new_atoms = []
        for li, ri in pairs:
            new_atoms.append(merge_two_atoms(atoms[li], atoms[ri],
                                             bfs, state_obs, prod_obs,
                                             merge_layer, BEAM))
        atoms = new_atoms

    assert len(atoms) == 1, f"expected single root atom, got {len(atoms)}"
    root = atoms[0]
    best_idx = int(np.argmax(root['score']))
    best_s_by_pos = root['s'][best_idx]
    positions = root['positions']
    recovered = np.zeros(N, dtype=np.int64)
    for i, p in enumerate(positions):
        recovered[p] = int(best_s_by_pos[i])

    for v in recovered:
        print(int(v))
    dt = time.time() - t0
    sys.stderr.write(f"solve_bp_6leak wall={dt:.2f}s best_score={float(root['score'][best_idx]):.2f}\n")


if __name__ == "__main__":
    main()
