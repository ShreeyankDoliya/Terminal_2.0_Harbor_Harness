#!/usr/bin/env python3
"""Reference oracle solver: recovers dp from trace.npy ALONE.

Pipeline:
1. Envelope-detect all high-amplitude segments (modmults) vs low-amplitude noise padding.
2. Represent each segment as a 32-D vector centered on its peak.
3. Cluster segments by pairwise Pearson correlation (single-linkage, threshold 0.6).
4. Large clusters (>=3 members) are the recurring templates T[0..7].
   Singletons are: SQ segments (unique running product) and decoys (unique random operand).
5. Label clusters by first-occurrence order -> T[0], T[1], ..., T[7].
   (Precomp naturally computes T[0..7] in ascending order after the decoy prefix.)
6. Precomp block = first appearance of each of the 8 labels. Main loop = everything after.
7. Emit a SQ/MUL(j) schedule for the main loop; feed into sliding-window w=4 decoder to recover dp.

MUST NOT open expected_dp.txt or layout_truth.json.
"""

import os
import sys
import time
import numpy as np

SEG_LEN = 32
SEG_MARGIN = 2
W = 4
BITS = 512

# forbid cheating
_FORBIDDEN = ("expected_dp.txt", "layout_truth.json")


def _guard():
    real_open = open

    def guarded(path, *a, **kw):
        base = os.path.basename(str(path))
        if base in _FORBIDDEN:
            raise RuntimeError(f"solver attempted to read forbidden file {base}")
        return real_open(path, *a, **kw)

    import builtins
    builtins.open = guarded


_guard()


# --------- segmentation ---------
def detect_segments(trace: np.ndarray, seg_len: int = SEG_LEN):
    """Find modmult segments via envelope thresholding.

    HW noise samples ~ N(0, sigma). Segment samples ~ HW(limb) + N(0, sigma), mean ~8.
    Threshold on smoothed |trace|: pad regions ~sigma, segment regions ~8.
    """
    win = 8
    kernel = np.ones(win, dtype=np.float32) / win
    env = np.convolve(np.abs(trace), kernel, mode="same")
    thr = 60.0
    mask = env > thr
    # find contiguous True runs; keep runs of length >= seg_len/2
    segs = []
    N = len(mask)
    i = 0
    while i < N:
        if mask[i]:
            s = i
            while i < N and mask[i]:
                i += 1
            e = i
            if e - s >= seg_len // 2:
                segs.append((s, e))
        else:
            i += 1
    ext = seg_len + 2 * SEG_MARGIN
    fixed = []
    for s, e in segs:
        c = (s + e) // 2
        s2 = max(0, c - ext // 2)
        e2 = min(len(trace), s2 + ext)
        if e2 - s2 == ext:
            fixed.append((s2, e2))
    return fixed


def seg_vecs(trace: np.ndarray, segs):
    return np.array([trace[s:e] for s, e in segs], dtype=np.float32)


# --------- correlation clustering ---------
def normalize(v: np.ndarray) -> np.ndarray:
    v = v - v.mean(axis=-1, keepdims=True)
    n = np.linalg.norm(v, axis=-1, keepdims=True) + 1e-9
    return v / n


def shift_corr_matrix(vecs_wide: np.ndarray, seg_len: int = SEG_LEN, margin: int = SEG_MARGIN) -> np.ndarray:
    N = vecs_wide.shape[0]
    ref = normalize(vecs_wide[:, margin:margin + seg_len])
    best = np.full((N, N), -np.inf, dtype=np.float32)
    for s in range(2 * margin + 1):
        cand = normalize(vecs_wide[:, s:s + seg_len])
        c = cand @ ref.T
        best = np.maximum(best, c)
    return np.maximum(best, best.T)


def cluster(vecs_wide: np.ndarray, thr: float = 0.65, K: int = 8, min_size: int = 3):
    N = vecs_wide.shape[0]
    corr = shift_corr_matrix(vecs_wide)
    remaining = np.ones(N, dtype=bool)
    clusters = []
    for _ in range(K):
        if remaining.sum() == 0:
            break
        counts = ((corr > thr) & remaining[None, :]).sum(axis=1) * remaining
        best = int(np.argmax(counts))
        if counts[best] < min_size:
            break
        matched = [int(x) for x in np.where((corr[best] > thr) & remaining)[0]]
        clusters.append(matched)
        for i in matched:
            remaining[i] = False
    for i in np.where(remaining)[0]:
        clusters.append([int(i)])
    return clusters


# --------- sliding-window decoder ---------
def decode(schedule, bit_length: int = BITS) -> int:
    """Reverse LR sliding-window w=4 recoding into dp integer."""
    chunks = []
    sq_run = 0
    for instr in schedule:
        if instr[0] == "SQ":
            sq_run += 1
        else:
            j = instr[1]
            chunks.append((sq_run, j))
            sq_run = 0
    tail = sq_run

    bits = []
    for L_total, j in chunks:
        v = 2 * j + 1
        Lw = v.bit_length()
        Lz = L_total - Lw
        if Lz < 0:
            # inconsistent schedule; treat as zero window
            Lz = 0
        bits.extend([0] * Lz)
        for k in range(Lw - 1, -1, -1):
            bits.append((v >> k) & 1)
    bits.extend([0] * tail)

    e = 0
    for b in bits:
        e = (e << 1) | b
    return e


# --------- solve ---------
def solve(trace_path: str = "trace.npy") -> str:
    trace = np.load(trace_path)
    segs = detect_segments(trace)
    if len(segs) < 32:
        return "0" * 128
    V = seg_vecs(trace, segs)
    groups = cluster(V, thr=0.85)

    # candidate templates = clusters with size >= 3
    large = [g for g in groups if len(g) >= 3]
    # order by first occurrence (segment position) -> labels 0..k-1
    large.sort(key=lambda g: min(g))
    if len(large) < 8:
        # too permissive: raise threshold
        return "0" * 128
    if len(large) > 8:
        # keep the 8 largest (by cluster size)
        large = sorted(large, key=lambda g: (-len(g), min(g)))[:8]
        large.sort(key=lambda g: min(g))

    seg_to_label = [-1] * len(segs)
    for lbl, g in enumerate(large):
        for i in g:
            seg_to_label[i] = lbl

    # first-appearance of each label -> precomp block
    first_pos = [None] * 8
    for i, lbl in enumerate(seg_to_label):
        if lbl >= 0 and first_pos[lbl] is None:
            first_pos[lbl] = i
    if any(fp is None for fp in first_pos):
        return "0" * 128
    precomp_end = max(first_pos)

    # main loop = segments after precomp_end
    schedule = []
    for i in range(precomp_end + 1, len(segs)):
        lbl = seg_to_label[i]
        if lbl >= 0:
            schedule.append(("MUL", lbl))
        else:
            schedule.append(("SQ",))

    dp = decode(schedule, BITS)
    return format(dp, "0128x")


if __name__ == "__main__":
    trace_path = sys.argv[1] if len(sys.argv) > 1 else "trace.npy"
    t0 = time.time()
    hex_dp = solve(trace_path)
    dt = time.time() - t0
    print(hex_dp)
    print(f"# time={dt:.3f}s", file=sys.stderr)
