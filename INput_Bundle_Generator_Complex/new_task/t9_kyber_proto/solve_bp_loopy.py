"""
Loopy sum-product BP for the Primas-style 6-leak SASCA factor graph.

Reads trace.npy only.  Never opens expected_s.txt / layout_truth.json /
gen_meta.txt.  Params (n, q, L, omega, sigma) are public design constants
passed on the CLI.

Factor graph (per radix-2 butterfly):
    variables:   in1, in2, prod, out1, out2  in Z_q
    F_mul:  prod = w * in2                 (deterministic permutation)
    F_add:  out1 = in1 + prod               (cyclic-convolution factor)
    F_sub:  out2 = in1 - prod               (cyclic-convolution factor)

Message-update math for F_add(in1, prod, out1):
    m_F->in1(a)  =  sum_p  m_prod(p)  m_out1((a+p) mod q)      (cyclic correlation)
    m_F->prod(p) =  sum_a  m_in1(a)   m_out1((a+p) mod q)      (cyclic correlation)
    m_F->out1(c) =  sum_p  m_prod(p)  m_in1((c-p) mod q)       (cyclic convolution)

For F_sub(in1, prod, out2):
    m_F->in1(a)  =  sum_p  m_prod(p)  m_out2((a-p) mod q)      (convolution)
    m_F->prod(p) =  sum_b  m_out2(b)  m_in1((b+p) mod q)       (correlation)
    m_F->out2(d) =  sum_p  m_prod(p)  m_in1((d+p) mod q)       (correlation)

For F_mul(in2, prod), prod = w * in2:
    m_F->in2(b)  =  m_prod(w*b mod q)
    m_F->prod(p) =  m_in2(w^{-1} * p mod q)

All convolutions computed via numpy rfft/irfft on length-q vectors (batched
across factors for throughput).  Works in linear (probability) domain with
per-message max-normalization to avoid over/underflow at large q.
"""
import numpy as np
import sys
import time

CAND = np.array([-2, -1, 0, 1, 2], dtype=np.int64)

BP_ITERS_DEFAULT = 30
DAMPING_DEFAULT = 0.3
PRIOR_PENALTY = 1e30    # not used in linear domain; we use hard-zero prior instead
CONVERGE_EPS = 1e-5


def hw_factory(mask):
    def hw(v):
        return bin(int(v) & mask).count("1")
    return hw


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


def modinv(a, q):
    return pow(int(a), q - 2, q)


def compute_2ord_obs(L1, L2, hw_arr, sigma, Q):
    term1 = -((L1 - hw_arr) ** 2) / (2 * sigma ** 2)
    term2 = -((L2 - hw_arr) ** 2) / (2 * sigma ** 2)
    s1_grid = np.arange(Q)[None, :]
    v_grid = np.arange(Q)[:, None]
    s2_grid = (v_grid - s1_grid) % Q
    M = term1[s1_grid] + term2[s2_grid]
    m_max = np.max(M, axis=1)
    log_obs = m_max + np.log(np.sum(np.exp(M - m_max[:, None]), axis=1))
    log_obs -= np.max(log_obs)
    obs = np.exp(log_obs)
    obs /= obs.sum()
    return obs


def build_obs(trace, sigma, N, Q, L, bfs, hw):
    hw_arr = np.array([hw(v) for v in range(Q)], dtype=np.float64)
    state_obs = np.ones((L + 1, N, Q))
    prod_obs = np.ones((len(bfs), Q))
    for bf_idx, (l, a_pos, b_pos, w) in enumerate(bfs):
        base = 10 * bf_idx
        state_obs[l, a_pos]     *= compute_2ord_obs(trace[base + 0], trace[base + 1], hw_arr, sigma, Q)
        state_obs[l, b_pos]     *= compute_2ord_obs(trace[base + 2], trace[base + 3], hw_arr, sigma, Q)
        prod_obs[bf_idx]        *= compute_2ord_obs(trace[base + 4], trace[base + 5], hw_arr, sigma, Q)
        state_obs[l + 1, a_pos] *= compute_2ord_obs(trace[base + 6], trace[base + 7], hw_arr, sigma, Q)
        state_obs[l + 1, b_pos] *= compute_2ord_obs(trace[base + 8], trace[base + 9], hw_arr, sigma, Q)

    for l in range(L + 1):
        for pos in range(N):
            m = state_obs[l, pos].max()
            if m > 0:
                state_obs[l, pos] /= m
    for bf_idx in range(len(bfs)):
        m = prod_obs[bf_idx].max()
        if m > 0:
            prod_obs[bf_idx] /= m
    return state_obs, prod_obs


def apply_cbd_prior(state_obs, Q):
    cand_mod = (CAND % Q).astype(np.int64)
    mask = np.zeros(Q)
    mask[cand_mod] = 1.0
    state_obs[0] *= mask[None, :]
    return state_obs


def norm_max(x, axis=-1):
    m = np.maximum(np.max(x, axis=axis, keepdims=True), 1e-300)
    return x / m


def cyclic_corr(f_fft, g_fft, Q):
    """(f corr g)(a) = sum_p f(p) g((a+p) mod q). Length q."""
    return np.fft.irfft(np.conj(f_fft) * g_fft, n=Q, axis=-1)


def cyclic_conv(f_fft, g_fft, Q):
    """(f * g)(a) = sum_p f(p) g((a-p) mod q). Length q."""
    return np.fft.irfft(f_fft * g_fft, n=Q, axis=-1)


def run_loopy_bp(state_obs, prod_obs, bfs, N, Q, L, n_iters, damping):
    n_bfs = len(bfs)
    inv_w = np.array([modinv(w, Q) for _, _, _, w in bfs], dtype=np.int64)
    w_arr = np.array([w for _, _, _, w in bfs], dtype=np.int64)

    # Permutation tables for F_mul: idx_wb[bf_idx, b] = w*b mod q
    idx_wb = (w_arr[:, None] * np.arange(Q)[None, :]) % Q
    idx_invwb = (inv_w[:, None] * np.arange(Q)[None, :]) % Q

    # 8 outgoing message slots per butterfly (linear-domain probability, positive).
    #   slot 0: F_mul -> in2
    #   slot 1: F_mul -> prod
    #   slot 2: F_add -> in1
    #   slot 3: F_add -> prod
    #   slot 4: F_add -> out1
    #   slot 5: F_sub -> in1
    #   slot 6: F_sub -> prod
    #   slot 7: F_sub -> out2
    msg = np.ones((n_bfs, 8, Q))
    msg = norm_max(msg)

    # Build adjacency: for each state variable (l, pos), list of (bf_idx, slot).
    # For each prod variable (bf_idx), list of (bf_idx_neighbor, slot).
    state_adj = [[[] for _ in range(N)] for _ in range(L + 1)]
    prod_adj = [[] for _ in range(n_bfs)]
    for bf_idx, (l, a_pos, b_pos, w) in enumerate(bfs):
        state_adj[l][a_pos].append((bf_idx, 2))   # F_add -> in1
        state_adj[l][a_pos].append((bf_idx, 5))   # F_sub -> in1
        state_adj[l][b_pos].append((bf_idx, 0))   # F_mul -> in2
        state_adj[l + 1][a_pos].append((bf_idx, 4))   # F_add -> out1
        state_adj[l + 1][b_pos].append((bf_idx, 7))   # F_sub -> out2
        prod_adj[bf_idx].append((bf_idx, 1))          # F_mul -> prod
        prod_adj[bf_idx].append((bf_idx, 3))          # F_add -> prod
        prod_adj[bf_idx].append((bf_idx, 6))          # F_sub -> prod

    for it in range(n_iters):
        # 1. Compute beliefs.
        state_belief = state_obs.copy()
        for l in range(L + 1):
            for pos in range(N):
                for bf_idx, slot in state_adj[l][pos]:
                    state_belief[l, pos] *= msg[bf_idx, slot]
                state_belief[l, pos] = norm_max(state_belief[l, pos])

        prod_belief = prod_obs.copy()
        for bf_idx in range(n_bfs):
            for _, slot in prod_adj[bf_idx]:
                prod_belief[bf_idx] *= msg[bf_idx, slot]
            prod_belief[bf_idx] = norm_max(prod_belief[bf_idx])

        # 2. Compute incoming msgs (belief / outgoing) and their FFTs.
        # in1_in[bf_idx] = state_belief[l, a_pos] / msg[bf_idx, 2] for F_add's incoming from in1.
        # But in1 gets 2 outgoing msgs from THIS butterfly (F_add + F_sub).  So incoming to
        # F_add from in1 = state_belief[l, a_pos] / msg[bf_idx, 2] (only F_add's own outgoing).
        # Same for F_sub.

        new_msg = np.zeros_like(msg)

        # Gather all incoming msgs per factor slot.
        in1_to_Fadd = np.zeros((n_bfs, Q))
        in1_to_Fsub = np.zeros((n_bfs, Q))
        in2_to_Fmul = np.zeros((n_bfs, Q))
        prod_to_Fmul = np.zeros((n_bfs, Q))
        prod_to_Fadd = np.zeros((n_bfs, Q))
        prod_to_Fsub = np.zeros((n_bfs, Q))
        out1_to_Fadd = np.zeros((n_bfs, Q))
        out2_to_Fsub = np.zeros((n_bfs, Q))

        for bf_idx, (l, a_pos, b_pos, w) in enumerate(bfs):
            eps = 1e-300
            b_in1 = state_belief[l, a_pos]
            b_in2 = state_belief[l, b_pos]
            b_prd = prod_belief[bf_idx]
            b_out1 = state_belief[l + 1, a_pos]
            b_out2 = state_belief[l + 1, b_pos]

            in1_to_Fadd[bf_idx] = b_in1 / np.maximum(msg[bf_idx, 2], eps)
            in1_to_Fsub[bf_idx] = b_in1 / np.maximum(msg[bf_idx, 5], eps)
            in2_to_Fmul[bf_idx] = b_in2 / np.maximum(msg[bf_idx, 0], eps)
            prod_to_Fmul[bf_idx] = b_prd / np.maximum(msg[bf_idx, 1], eps)
            prod_to_Fadd[bf_idx] = b_prd / np.maximum(msg[bf_idx, 3], eps)
            prod_to_Fsub[bf_idx] = b_prd / np.maximum(msg[bf_idx, 6], eps)
            out1_to_Fadd[bf_idx] = b_out1 / np.maximum(msg[bf_idx, 4], eps)
            out2_to_Fsub[bf_idx] = b_out2 / np.maximum(msg[bf_idx, 7], eps)

        in1_Fadd = norm_max(in1_to_Fadd)
        in1_Fsub = norm_max(in1_to_Fsub)
        in2_Fmul = norm_max(in2_to_Fmul)
        prod_Fmul = norm_max(prod_to_Fmul)
        prod_Fadd = norm_max(prod_to_Fadd)
        prod_Fsub = norm_max(prod_to_Fsub)
        out1_Fadd = norm_max(out1_to_Fadd)
        out2_Fsub = norm_max(out2_to_Fsub)

        # 3. F_mul updates (permutation).
        # slot 0: F_mul -> in2:  m_out(b) = prod_Fmul(w*b mod q)
        new_msg[:, 0, :] = np.take_along_axis(prod_Fmul, idx_wb, axis=1)
        # slot 1: F_mul -> prod: m_out(p) = in2_Fmul(w^{-1}*p mod q)
        new_msg[:, 1, :] = np.take_along_axis(in2_Fmul, idx_invwb, axis=1)

        # 4. F_add FFT updates.
        F_in1 = np.fft.rfft(in1_Fadd, n=Q, axis=-1)
        F_prd = np.fft.rfft(prod_Fadd, n=Q, axis=-1)
        F_out = np.fft.rfft(out1_Fadd, n=Q, axis=-1)

        # m_F->in1(a) = corr(prod_Fadd, out1_Fadd)(a).
        new_msg[:, 2, :] = cyclic_corr(F_prd, F_out, Q)
        # m_F->prod(p) = corr(in1_Fadd, out1_Fadd)(p).
        new_msg[:, 3, :] = cyclic_corr(F_in1, F_out, Q)
        # m_F->out1(c) = conv(prod_Fadd, in1_Fadd)(c).
        new_msg[:, 4, :] = cyclic_conv(F_prd, F_in1, Q)

        # 5. F_sub FFT updates.
        F_in1 = np.fft.rfft(in1_Fsub, n=Q, axis=-1)
        F_prd = np.fft.rfft(prod_Fsub, n=Q, axis=-1)
        F_out = np.fft.rfft(out2_Fsub, n=Q, axis=-1)

        # m_F->in1(a) = conv(prod_Fsub, out2_Fsub)(a).
        new_msg[:, 5, :] = cyclic_conv(F_prd, F_out, Q)
        # m_F->prod(p) = corr(out2_Fsub, in1_Fsub)(p).
        new_msg[:, 6, :] = cyclic_corr(F_out, F_in1, Q)
        # m_F->out2(d) = corr(prod_Fsub, in1_Fsub)(d).
        new_msg[:, 7, :] = cyclic_corr(F_prd, F_in1, Q)

        # 6. Clip negatives (FFT noise), normalize, damp.
        new_msg = np.maximum(new_msg, 0.0)
        new_msg = norm_max(new_msg)
        msg = damping * msg + (1.0 - damping) * new_msg
        msg = norm_max(msg)

    # Final beliefs.
    state_belief = state_obs.copy()
    for l in range(L + 1):
        for pos in range(N):
            for bf_idx, slot in state_adj[l][pos]:
                state_belief[l, pos] *= msg[bf_idx, slot]
            state_belief[l, pos] = norm_max(state_belief[l, pos])
    return state_belief


def main():
    SIGMA = float(sys.argv[1])
    N = int(sys.argv[2])
    Q = int(sys.argv[3])
    L = int(sys.argv[4])
    OMEGA = int(sys.argv[5])
    n_iters = int(sys.argv[6]) if len(sys.argv) > 6 else BP_ITERS_DEFAULT
    damping = float(sys.argv[7]) if len(sys.argv) > 7 else DAMPING_DEFAULT

    MASK = 0x1FF if Q == 257 else 0xFFF
    hw = hw_factory(MASK)

    t0 = time.time()
    trace = np.load("trace.npy").astype(np.float64)
    bfs = butterfly_graph(N, L, Q, OMEGA)

    state_obs, prod_obs = build_obs(trace, SIGMA, N, Q, L, bfs, hw)
    state_obs = apply_cbd_prior(state_obs, Q)
    state_belief = run_loopy_bp(state_obs, prod_obs, bfs, N, Q, L, n_iters, damping)

    cand_mod = (CAND % Q).astype(np.int64)
    recovered = np.zeros(N, dtype=np.int64)
    for pos in range(N):
        scores = state_belief[0, pos, cand_mod]
        recovered[pos] = CAND[int(np.argmax(scores))]

    for v in recovered:
        print(int(v))
    dt = time.time() - t0
    sys.stderr.write(f"solve_bp_loopy wall={dt:.2f}s n_iters={n_iters}\n")


if __name__ == "__main__":
    main()
