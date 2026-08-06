import glob
import hashlib
import os
import struct
import sys


def xor_stream(data, seed):
    out = bytearray(len(data))
    i = 0
    counter = 0
    while i < len(data):
        block = hashlib.sha256(seed + counter.to_bytes(8, "little")).digest()
        for b in block:
            if i >= len(data):
                break
            out[i] = data[i] ^ b
            i += 1
        counter += 1
    return bytes(out)


def _prng_ints(seed, count):
    out = []
    counter = 0
    while len(out) < count:
        block = hashlib.sha256(seed + counter.to_bytes(8, "little")).digest()
        for i in range(0, 32, 4):
            out.append(int.from_bytes(block[i:i + 4], "little"))
            if len(out) >= count:
                break
        counter += 1
    return out


def _permutation(n, seed):
    perm = list(range(n))
    rnd = _prng_ints(seed, max(n - 1, 0))
    for idx, i in enumerate(range(n - 1, 0, -1)):
        j = rnd[idx] % (i + 1)
        perm[i], perm[j] = perm[j], perm[i]
    return perm


def _unpermute(data, seed):
    perm = _permutation(len(data), seed)
    out = bytearray(len(data))
    for i in range(len(data)):
        out[perm[i]] = data[i]
    return bytes(out)


def _deobfuscate(payload, seed, mode):
    if mode == 0:
        return xor_stream(payload, seed)
    sa = hashlib.sha256(seed + b"A").digest()[:8]
    sb = hashlib.sha256(seed + b"B").digest()[:8]
    sc = hashlib.sha256(seed + b"C").digest()[:8]
    return xor_stream(_unpermute(xor_stream(payload, sc), sb), sa)


def _read_artifact():
    data_dir = os.environ.get("DATA_DIR", "/app/data")
    files = sorted(p for p in glob.glob(os.path.join(data_dir, "*")) if os.path.isfile(p))
    if not files:
        raise SystemExit("no input artifact found under DATA_DIR")
    with open(files[0], "rb") as fh:
        return fh.read()


def _write_output(text):
    dest = os.environ.get("OUTPUT_PATH", "/app/answer.txt")
    with open(dest, "w") as fh:
        fh.write(text + "\n")


def main():
    from fractions import Fraction

    blob = _read_artifact()
    if blob[:4] != b"LOBS":
        raise SystemExit("unexpected container magic")
    mode = blob[4]
    seed = blob[5:13]
    k, m = struct.unpack("<II", blob[13:21])
    raw = _deobfuscate(blob[21:], seed, mode)
    off = 4 * m * k
    m_entries = struct.unpack("<" + "i" * (m * k), raw[:off])
    y = struct.unpack("<" + "q" * m, raw[off:off + 8 * m])
    rows = []
    for i in range(m):
        row = [Fraction(m_entries[i * k + j]) for j in range(k)]
        row.append(Fraction(y[i]))
        rows.append(row)
    r = 0
    pivots = []
    for col in range(k):
        piv = -1
        for i in range(r, m):
            if rows[i][col] != 0:
                piv = i
                break
        if piv == -1:
            continue
        rows[r], rows[piv] = rows[piv], rows[r]
        pv = rows[r][col]
        rows[r] = [x / pv for x in rows[r]]
        for i in range(m):
            if i != r and rows[i][col] != 0:
                f = rows[i][col]
                rows[i] = [a - f * b for a, b in zip(rows[i], rows[r])]
        pivots.append(col)
        r += 1
        if r == k:
            break
    if len(pivots) != k:
        raise SystemExit("observation matrix is rank-deficient")
    sol = [Fraction(0)] * k
    for i, col in enumerate(pivots):
        sol[col] = rows[i][k]
    _write_output(" ".join(str(int(x)) for x in sol))


if __name__ == "__main__":
    main()
