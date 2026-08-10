"""
solve_bp.py - reference oracle.

Reads ONLY trace.npy.  No expected_s.txt / layout_truth.json.

Uses max-product BP on the *junction tree* of the radix-2 NTT butterfly graph.
At the variable level the NTT graph has cycles (making loopy sum-product get
stuck at wrong fixed points on some seeds); at the "atom" level (pair -> quad
-> octet -> full) it is a TREE, and dynamic-programming max-product on that
tree is provably exact for MAP inference.

Structure for n=16:
  Level 0 atoms:  8 pairs   { {0,1},{2,3},...,{14,15} }         5^2   =    25 configs each
  Level 1 atoms:  4 quads   { {0,1,2,3},...,{12,13,14,15} }     5^4   =   625 configs each
  Level 2 atoms:  2 octets  { {0..7},{8..15} }                  5^8   =390625 configs each
  Level 3 atom :  1 full    { {0..15} }                          5^16 (pruned)

At each level, each atom's config space is the Cartesian product of its two
child-atom config spaces.  Score adds the obs contributions at the intermediate
NTT state produced by applying that level's butterflies.  We keep the top-K
scoring configs at each atom (K=BEAM) so the level-3 merge is K*K, tractable.

Complexity:  K*K per level-3 merge with K=2000, ~4M pair-scores each requiring
16 obs lookups and 8 mod-q butterfly evals.  Well under 15s in numpy.
"""
import numpy as np
import sys
import time

N = 16
Q = 257
L = 4
OMEGA = 249
CAND = np.array([-2, -1, 0, 1, 2], dtype=np.int64)
BEAM = 2000               # top-K per atom above level 1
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


def compute_observations(trace, sigma, hw_arr):
    obs = np.zeros((L + 1, N, Q))
    s_grid_s1 = np.arange(Q)[None, :]
    s_grid_v = np.arange(Q)[:, None]
    s2_grid = (s_grid_v - s_grid_s1) % Q
    for l in range(L + 1):
        for pos in range(N):
            L1 = float(trace[(l * N + pos) * 2])
            L2 = float(trace[(l * N + pos) * 2 + 1])
            term1 = -((L1 - hw_arr) ** 2) / (2 * sigma ** 2)
            term2 = -((L2 - hw_arr) ** 2) / (2 * sigma ** 2)
            M = term1[s_grid_s1] + term2[s2_grid]
            obs[l, pos] = logsumexp(M, axis=1)
    return obs


def apply_cbd_prior(obs):
    cand_mod = (CAND % Q).astype(np.int64)
    penalty = np.full(Q, -PRIOR_PENALTY)
    penalty[cand_mod] = 0.0
    obs[0] += penalty[None, :]
    return obs


def build_level0_atoms(obs, butterflies):
    """For each layer-0 butterfly, enumerate all 25 configs (s[a], s[b])."""
    atoms = []
    bfs_l0 = [b for b in butterflies if b[0] == 0]
    # Layer-0 butterflies at n=16: (0,1),(2,3),...,(14,15).  a_pos < b_pos.
    cand_arr = CAND.astype(np.int64)
    for _, a_pos, b_pos, w in bfs_l0:
        s_a = np.repeat(cand_arr, len(cand_arr))       # (25,)  a runs slow
        s_b = np.tile(cand_arr, len(cand_arr))         # (25,)  b runs fast
        v_a = s_a % Q
        v_b = s_b % Q
        state1_a = (v_a + w * v_b) % Q
        state1_b = (v_a - w * v_b) % Q
        score = (obs[0, a_pos, v_a] + obs[0, b_pos, v_b]
                 + obs[1, a_pos, state1_a] + obs[1, b_pos, state1_b])
        # Store the length-2 s-config (a_pos value, b_pos value)  -- REMEMBER position ORDER = (a_pos, b_pos)
        atoms.append(dict(
            positions=(a_pos, b_pos),           # length 2
            s=np.stack([s_a, s_b], axis=1),      # (25, 2)
            score=score,                         # (25,)
        ))
    return atoms


def merge_atoms(left, right, obs, butterflies, next_state_idx, beam):
    """Merge two atoms (left, right) using butterflies of layer next_state_idx-1.

    next_state_idx = the state layer whose obs contributes to the merged score.
    Butterflies at layer (next_state_idx - 1) connect one position from left to
    one position from right (in radix-2 CT this is stride = size of left atom).
    """
    lp = list(left['positions'])
    rp = list(right['positions'])
    merged_positions = lp + rp
    K_l = left['s'].shape[0]
    K_r = right['s'].shape[0]

    # Find butterflies at layer (next_state_idx - 1) that connect lp <-> rp.
    layer_idx = next_state_idx - 1
    bfs_here = [b for b in butterflies if b[0] == layer_idx and b[1] in lp and b[2] in rp]
    # Sanity: butterfly count should equal len(lp) = len(rp)
    if len(bfs_here) != len(lp):
        # Also check the reverse direction (some might be b<a); shouldn't happen but be safe
        bfs_here = [b for b in butterflies if b[0] == layer_idx
                    and ((b[1] in lp and b[2] in rp) or (b[1] in rp and b[2] in lp))]

    # Positions in merged atom - we need state values at every position in merged_positions
    # After left+right subgraphs run through their own butterflies we have their
    # state (at the value BEFORE THIS BUTTERFLY LAYER) attached to each config.
    # But we didn't track that.  Simpler: reconstruct state at layer (next_state_idx - 1)
    # by running the NTT forward from the s-config for the positions of interest.
    #
    # Actually we need the *layer_idx state values* at positions lp+rp to feed
    # into butterflies.  These depend on all s-values in the atom.  We recompute
    # them below.

    K = K_l * K_r
    s_left = left['s']                              # (K_l, |lp|)
    s_right = right['s']                            # (K_r, |rp|)
    scores_left = left['score']                     # (K_l,)
    scores_right = right['score']                   # (K_r,)

    # Full merged s: (K, |lp|+|rp|), positions in order lp+rp
    s_full = np.concatenate([
        np.repeat(s_left, K_r, axis=0),             # (K, |lp|)
        np.tile(s_right, (K_l, 1)),                 # (K, |rp|)
    ], axis=1)
    base_score = np.repeat(scores_left, K_r) + np.tile(scores_right, K_l)   # (K,)

    # Compute state values at positions merged_positions after all butterflies
    # from layer 0 up through layer (next_state_idx - 1) applied to s_full,
    # restricted to those positions.
    #
    # Efficient: since merged_positions is a subset closed under this NTT
    # subgraph (both left and right are self-contained NTT subgraphs of half
    # size), we can run forward NTT on the merged atom.
    state = (s_full % Q).astype(np.int64)               # (K, atom_size)
    atom_size = len(merged_positions)
    # Map global pos -> local index in state
    pos_to_local = {p: i for i, p in enumerate(merged_positions)}

    # Apply butterflies from layers 0 .. (next_state_idx - 1)  restricted
    # to those internal to the merged atom, in canonical NTT order.
    layer_bfs = [[] for _ in range(next_state_idx)]
    for (l, a_pos, b_pos, w) in butterflies:
        if l < next_state_idx and a_pos in pos_to_local and b_pos in pos_to_local:
            layer_bfs[l].append((a_pos, b_pos, w))

    delta = np.zeros(K)
    for lyr in range(next_state_idx):
        for a_pos, b_pos, w in layer_bfs[lyr]:
            la = pos_to_local[a_pos]
            lb = pos_to_local[b_pos]
            in1 = state[:, la].copy()
            in2 = state[:, lb].copy()
            state[:, la] = (in1 + w * in2) % Q
            state[:, lb] = (in1 - w * in2) % Q
        # After finishing this layer, if lyr+1 is the state we're contributing to,
        # add obs.  We haven't added left/right's own obs contributions here,
        # only the merger-layer output.  Actually the child atoms already added
        # their own obs on their own positions up through state (next_state_idx - 1)
        # only for pos in their own atom.  Right after finishing layer lyr on
        # this merged view we get state at layer lyr+1 for merged positions.
    # The score contributed at each merger step should be obs at state (next_state_idx)
    # for the merged_positions only.  We add obs at the FINAL state.
    for local_i, pos in enumerate(merged_positions):
        delta += obs[next_state_idx, pos, state[:, local_i]]

    total = base_score + delta

    # Beam prune
    if total.shape[0] > beam:
        idx = np.argpartition(-total, beam - 1)[:beam]
        s_full = s_full[idx]
        total = total[idx]

    return dict(
        positions=tuple(merged_positions),
        s=s_full,
        score=total,
    )


def find_atom_pair(atoms, layer_idx, butterflies):
    """Return list of (left_idx, right_idx) pairs to merge at this layer."""
    # Butterflies at layer_idx connect position pairs.  Group into merger
    # pairs by identifying which atoms hold the positions.
    pos_to_atom = {}
    for i, a in enumerate(atoms):
        for p in a['positions']:
            pos_to_atom[p] = i
    pairs_set = set()
    for (l, a_pos, b_pos, w) in butterflies:
        if l == layer_idx:
            la = pos_to_atom[a_pos]
            ra = pos_to_atom[b_pos]
            if la == ra:
                continue
            pairs_set.add((min(la, ra), max(la, ra)))
    return sorted(pairs_set)


def main():
    sigma = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
    t0 = time.time()
    trace = np.load("trace.npy").astype(np.float64)
    hw_arr = np.array([hw(v) for v in range(Q)], dtype=np.float64)

    obs = compute_observations(trace, sigma, hw_arr)
    obs = apply_cbd_prior(obs)
    butterflies = butterfly_graph(N, L, Q, OMEGA)

    # Level 0: enumerate all 25 configs per layer-0 pair.
    atoms = build_level0_atoms(obs, butterflies)  # 8 atoms

    # Merge upward: layer 1 (produces state 2), ..., layer L-1 (produces state L).
    for merge_layer in range(1, L):
        pairs = find_atom_pair(atoms, merge_layer, butterflies)
        new_atoms = []
        for li, ri in pairs:
            merged = merge_atoms(atoms[li], atoms[ri], obs, butterflies,
                                 next_state_idx=merge_layer + 1, beam=BEAM)
            new_atoms.append(merged)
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
    sys.stderr.write(f"solve_bp wall={dt:.2f}s best_score={float(root['score'][best_idx]):.2f}\n")


if __name__ == "__main__":
    main()
