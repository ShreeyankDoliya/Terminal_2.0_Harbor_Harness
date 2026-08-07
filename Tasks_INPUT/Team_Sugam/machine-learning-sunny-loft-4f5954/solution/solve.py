"""Reference VECTF decoder.  Delivered to /app/decode.py by solve.sh.

Reads one store, reconstructs every record's vector, prints one JSON object,
exits zero.  Standard library only, no access to /app/data at run time, no
state carried between invocations."""
from __future__ import annotations

import json
import struct
import sys

MAGIC = b"VECTF"
VERSION = 3
HEADER_SIZE = 13
CHECK_SIZE = 4
FLAG_RESERVED_MASK = 0xFFFF
INT16_MIN = -32768
INT16_MAX = 32767
CHECK_INIT = 0x4D5A3B11
CHECK_STEP = 0x2545F491
_ID_BASE = 100000
SAMPLE_SPECS = [
    {"m": 1, "sub_dim": 1, "k": 4, "records": 3},
    {"m": 2, "sub_dim": 1, "k": 8, "records": 4},
    {"m": 3, "sub_dim": 1, "k": 16, "records": 5},
    {"m": 4, "sub_dim": 1, "k": 2, "records": 6},
    {"m": 2, "sub_dim": 1, "k": 32, "records": 2},
    {"m": 6, "sub_dim": 1, "k": 4, "records": 8},
]
CHALLENGE_SPECS = [
    {"m": 2, "sub_dim": 3, "k": 8, "records": 5},
    {"m": 4, "sub_dim": 2, "k": 16, "records": 6, "residuals": 2},
    {"m": 3, "sub_dim": 4, "k": 32, "records": 8, "residuals": 1,
     "residual_magnitude": 40000},
    {"m": 8, "sub_dim": 2, "k": 5, "records": 10},
    {"m": 2, "sub_dim": 8, "k": 64, "records": 4, "residuals": 3},
]
EVAL_SPECS = [
    {"m": 1, "sub_dim": 1, "k": 4, "records": 2},
    {"m": 2, "sub_dim": 2, "k": 8, "records": 5},
    {"m": 3, "sub_dim": 3, "k": 16, "records": 6},
    {"m": 4, "sub_dim": 2, "k": 4, "records": 7, "residuals": 2},
    {"m": 2, "sub_dim": 5, "k": 32, "records": 4, "residuals": 1, "residual_magnitude": 45000},
    {"m": 6, "sub_dim": 1, "k": 8, "records": 9},
    {"m": 5, "sub_dim": 4, "k": 64, "records": 3, "residuals": 4, "residual_magnitude": 40000},
    {"m": 1, "sub_dim": 9, "k": 2, "records": 2, "residuals": 1},
    {"m": 8, "sub_dim": 3, "k": 16, "records": 12, "residuals": 2},
    {"m": 3, "sub_dim": 6, "k": 5, "records": 6, "residuals": 3, "residual_magnitude": 35000},
]


def store_check(data: bytes) -> int:
    h = CHECK_INIT
    for byte in data:
        h = (h + byte) & 0xFFFFFFFF
        h = (h * CHECK_STEP) & 0xFFFFFFFF
        h ^= h >> 15
    return h


def varint_decode(data: bytes, off: int):
    value = 0
    shift = 0
    while True:
        byte = data[off]
        off += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, off
        shift += 7


def svarint_decode(data: bytes, off: int):
    raw, off = varint_decode(data, off)
    magnitude = raw >> 1
    return (-magnitude if raw & 1 else magnitude), off


def unpack_msb(payload: bytes, width: int, count: int):
    mask = (1 << width) - 1
    acc = 0
    nbits = 0
    pos = 0
    out = []
    for _ in range(count):
        while nbits < width:
            acc = (acc << 8) | payload[pos]
            pos += 1
            nbits += 8
        out.append((acc >> (nbits - width)) & mask)
        nbits -= width
        acc &= (1 << nbits) - 1
    return out


def index_width(k: int) -> int:
    width = 1
    while (1 << width) < k:
        width += 1
    return width


def saturate16(value: int) -> int:
    """Residuals saturate at the int16 boundary rather than wrapping."""
    return max(INT16_MIN, min(INT16_MAX, value))


def _read_codebooks(data: bytes, off: int, m: int, k: int, sub_dim: int):
    books = []
    for _ in range(m):
        book = [[0] * sub_dim for _ in range(k)]
        for dim in range(sub_dim):
            for centroid in range(k):
                (value,) = struct.unpack("<h", data[off:off + 2])
                off += 2
                book[centroid][dim] = value
        books.append(book)
    return books, off


def decode(data: bytes) -> dict:
    if len(data) < 5 or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != VERSION:
        return {"error": "unsupported_version", "version": data[5] if len(data) >= 6 else 0}
    if len(data) < 8:
        return {"error": "trailer_check_mismatch"}
    (flags,) = struct.unpack("<H", data[6:8])
    if flags & FLAG_RESERVED_MASK:
        return {"error": "reserved_flags_set", "flags": flags}
    if len(data) < HEADER_SIZE + CHECK_SIZE:
        return {"error": "trailer_check_mismatch"}
    if store_check(data[:-CHECK_SIZE]) != struct.unpack("<I", data[-CHECK_SIZE:])[0]:
        return {"error": "trailer_check_mismatch"}

    m = data[8]
    sub_dim = data[9]
    k = data[10]
    (record_count,) = struct.unpack("<H", data[11:13])
    books, off = _read_codebooks(data, HEADER_SIZE, m, k, sub_dim)
    width = index_width(k)
    dims = m * sub_dim

    records = []
    for index in range(record_count):
        record_id, off = varint_decode(data, off)
        size = (m * width + 7) // 8
        codes = unpack_msb(data[off:off + size], width, m)
        off += size
        for code in codes:
            if code >= k:
                return {"error": "code_out_of_range", "record": index, "code": code}
        vector = []
        for sub, code in enumerate(codes):
            vector.extend(books[sub][code])
        residual_count = data[off]
        off += 1
        for _ in range(residual_count):
            position, off = varint_decode(data, off)
            delta, off = svarint_decode(data, off)
            if position >= dims:
                return {"error": "residual_out_of_range", "record": index, "position": position}
            vector[position] = saturate16(vector[position] + delta)
        records.append({"id": record_id, "vector": vector})

    return {"version": VERSION, "subquantizers": m, "sub_dim": sub_dim, "centroids": k,
            "record_count": record_count, "records": records}


def main() -> int:
    with open(sys.argv[1], "rb") as fh:
        result = decode(fh.read())
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
