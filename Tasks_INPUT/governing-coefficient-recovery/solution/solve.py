from __future__ import annotations

import hashlib
import hmac
import json
import os
import struct
import sys
import zlib
from fractions import Fraction
from pathlib import Path

BUILD_SEED = b"gcr-v2-hardened-2026-08-06"


def _stable_prng(label: bytes, count: int) -> list[int]:
    out: list[int] = []
    ctr = 0
    while len(out) < count:
        block = hashlib.sha256(BUILD_SEED + label + ctr.to_bytes(8, "little")).digest()
        for i in range(0, 32, 4):
            out.append(int.from_bytes(block[i : i + 4], "little", signed=True))
            if len(out) >= count:
                break
        ctr += 1
    return out


def _xor_stream(data: bytes, key: bytes) -> bytes:
    out = bytearray(len(data))
    i = 0
    ctr = 0
    while i < len(data):
        block = hashlib.sha256(key + ctr.to_bytes(8, "little")).digest()
        for b in block:
            if i >= len(data):
                break
            out[i] = data[i] ^ b
            i += 1
        ctr += 1
    return bytes(out)


def _unpermute(data: bytes, seed: bytes) -> bytes:
    n = len(data)
    perm = list(range(n))
    rnd = _stable_prng(b"perm:" + seed, n)
    for idx, i in enumerate(range(n - 1, 0, -1)):
        j = rnd[idx] % (i + 1)
        perm[i], perm[j] = perm[j], perm[i]
    out = bytearray(n)
    for i in range(n):
        out[i] = data[perm[i]]
    return bytes(out)


def _load_files(data_dir: Path) -> tuple[dict, bytes, bytes]:
    manifest_path = data_dir / "manifest.json"
    if not manifest_path.exists():
        raise SystemExit("manifest.json missing from data directory")
    manifest = json.loads(manifest_path.read_text())

    for required in manifest.get("requires", []):
        if not (data_dir / required).exists():
            raise SystemExit(f"required file missing: {required}")

    cal = (data_dir / manifest["calibration_file"]).read_bytes()
    campaign = (data_dir / manifest["campaign_file"]).read_bytes()
    return manifest, cal, campaign


def _parse_calibration(cal: bytes) -> tuple[bytes, bytes]:
    if cal[:8] != b"CAL2\x00\x00\x00\x00":
        raise SystemExit("calibration.bin has wrong magic bytes")
    version = struct.unpack("<Q", cal[8:16])[0]
    if version != 2:
        raise SystemExit(f"unsupported calibration version: {version}")
    master_key = cal[16:48]
    mac_salt = cal[48:80]
    return master_key, mac_salt


def _verify_header_and_decode(campaign: bytes, master_key: bytes, mac_salt: bytes) -> tuple[list[list[int]], list[int], int, int]:
    header_prefix = campaign[:24]
    tag = campaign[24:40]
    nonce = campaign[0:8]
    k, m = struct.unpack("<II", campaign[16:24])

    expected_tag = hmac.new(mac_salt, header_prefix, hashlib.sha256).digest()[:16]
    if not hmac.compare_digest(tag, expected_tag):
        raise SystemExit("header MAC verification failed - calibration key does not match")

    def _subkey(role: bytes) -> bytes:
        return hmac.new(master_key, nonce + role, hashlib.sha256).digest()

    kA = _subkey(b"A")
    kB = _subkey(b"B")
    kC = _subkey(b"C")
    kP1 = _subkey(b"P1")[:8]
    kP2 = _subkey(b"P2")[:8]

    body_compressed = campaign[40:]
    body = zlib.decompress(body_compressed)

    body = _xor_stream(body, kA)
    body = _unpermute(body, kP1)
    body = _xor_stream(body, kB)
    body = _unpermute(body, kP2)
    body = _xor_stream(body, kC)

    mat_bytes = k * k * 16
    vec_bytes = m * 16
    matrix_raw = body[:mat_bytes]
    vector_raw = body[mat_bytes : mat_bytes + vec_bytes]
    trailer = body[mat_bytes + vec_bytes : mat_bytes + vec_bytes + 32]

    expected_trailer = hashlib.sha256(body[: mat_bytes + vec_bytes]).digest()
    if trailer != expected_trailer:
        raise SystemExit("trailer SHA-256 verification failed - decode is corrupt")

    matrix = [
        [int.from_bytes(matrix_raw[(i * k + j) * 16 : (i * k + j + 1) * 16], "little", signed=True) for j in range(k)]
        for i in range(m)
    ]
    vector = [int.from_bytes(vector_raw[i * 16 : (i + 1) * 16], "little", signed=True) for i in range(m)]
    return matrix, vector, k, m


def _solve_exact(matrix: list[list[int]], vector: list[int], k: int, m: int) -> list[int]:
    rows = [[Fraction(matrix[i][j]) for j in range(k)] + [Fraction(vector[i])] for i in range(m)]
    r = 0
    pivots: list[int] = []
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
        raise SystemExit("linear system is rank-deficient")
    sol = [Fraction(0)] * k
    for i, col in enumerate(pivots):
        sol[col] = rows[i][k]
    for v in sol:
        if v.denominator != 1:
            raise SystemExit("solution is not integer-valued - exact recovery failed")
    return [int(v) for v in sol]


def _verify_forward(matrix: list[list[int]], vector: list[int], solution: list[int], k: int, m: int) -> None:
    for i in range(m):
        s = 0
        for j in range(k):
            s += matrix[i][j] * solution[j]
        if s != vector[i]:
            raise SystemExit(f"forward check failed at row {i}: {s} != {vector[i]}")


def main() -> None:
    data_dir = Path(os.environ.get("DATA_DIR", "/app/data"))
    output_path = Path(os.environ.get("OUTPUT_PATH", "/app/answer.txt"))

    manifest, cal, campaign = _load_files(data_dir)
    master_key, mac_salt = _parse_calibration(cal)
    matrix, vector, k, m = _verify_header_and_decode(campaign, master_key, mac_salt)
    solution = _solve_exact(matrix, vector, k, m)
    _verify_forward(matrix, vector, solution, k, m)

    output_path.write_text(" ".join(str(v) for v in solution) + "\n")
    print(f"wrote {len(solution)} coefficients to {output_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
