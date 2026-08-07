"""Reference WGHT1 decoder.  Delivered to /app/decode.py by solve.sh.

Reads one shard, prints one JSON object, exits zero.  Standard library only,
no access to /app/data at run time, no state carried between invocations."""
from __future__ import annotations

import json
import struct
import sys

MAGIC = b"WGHT1"
VERSION = 3
HEADER_SIZE = 12
CHECK_SIZE = 4
FLAG_INDEX_DELTA = 0x0001
FLAG_RESERVED_MASK = 0xFFFE
KIND_DENSE = 0
KIND_SPARSE = 1
KIND_RLE = 2
KINDS_ALLOWED = (KIND_DENSE, KIND_SPARSE, KIND_RLE)
SPARSE_BLOCK = 64
CHECK_INIT = 0x1F35C0A9
CHECK_ROT = 7
CHECK_ADD = 0x9E37
_NAME_STEMS = ("layer0", "layer1", "layer2", "embed", "head", "adapter",
               "norm", "router", "expert3", "expert7")
_NAME_LEAVES = ("weight", "bias", "exp_avg", "exp_avg_sq", "grad_accum", "momentum")
SAMPLE_SPECS = [
    {"shard_index": 0, "shard_total": 1, "records": [{"kind": 0, "count": 4}]},
    {"shard_index": 0, "shard_total": 1, "records": [{"kind": 0, "count": 1}]},
    {"shard_index": 0, "shard_total": 1, "records": [{"kind": 0, "count": 6},
                                                     {"kind": 0, "count": 3}]},
    {"shard_index": 1, "shard_total": 2, "records": [{"kind": 1, "count": 40, "nnz": 5}]},
    {"shard_index": 0, "shard_total": 1, "records": [{"kind": 1, "count": 64, "nnz": 9}]},
    {"shard_index": 2, "shard_total": 4, "records": [{"kind": 0, "count": 8},
                                                     {"kind": 1, "count": 32, "nnz": 3}]},
]
CHALLENGE_SPECS = [
    {"shard_index": 2, "shard_total": 4, "records": [{"kind": 1, "count": 300, "nnz": 11}]},
    {"shard_index": 0, "shard_total": 4, "records": [{"kind": 2, "count": 250, "runs": 5}]},
    {"flags": 1, "shard_index": 1, "shard_total": 4,
     "records": [{"kind": 0, "count": 10}, {"kind": 1, "count": 512, "nnz": 6},
                 {"kind": 2, "count": 64, "runs": 4}]},
    {"shard_index": 3, "shard_total": 4, "records": [{"kind": 1, "count": 200, "nnz": 20}]},
    {"flags": 1, "shard_index": 0, "shard_total": 1, "records": [{"kind": 2, "count": 1000, "runs": 2}]},
]
EVAL_SPECS = [
    {"shard_index": 0, "shard_total": 1, "records": [{"kind": 0, "count": 3}]},
    {"shard_index": 5, "shard_total": 8, "records": [{"kind": 1, "count": 50, "nnz": 4}]},
    {"shard_index": 0, "shard_total": 2, "records": [{"kind": 1, "count": 400, "nnz": 12}]},
    {"shard_index": 1, "shard_total": 3, "records": [{"kind": 2, "count": 120, "runs": 3}]},
    {"shard_index": 0, "shard_total": 1, "records": [{"kind": 2, "count": 77, "runs": 1}]},
    {"flags": 1, "shard_index": 2, "shard_total": 2,
     "records": [{"kind": 0, "count": 1}, {"kind": 1, "count": 130, "nnz": 5},
                 {"kind": 2, "count": 30, "runs": 4}]},
    {"shard_index": 0, "shard_total": 6, "records": [{"kind": 1, "count": 900, "nnz": 9},
                                                     {"kind": 0, "count": 7}]},
    {"flags": 1, "shard_index": 4, "shard_total": 6, "records": [{"kind": 2, "count": 300, "runs": 9},
                                                                 {"kind": 1, "count": 128, "nnz": 2}]},
    {"shard_index": 0, "shard_total": 1, "records": [{"kind": 0, "count": 20},
                                                     {"kind": 2, "count": 40, "runs": 6},
                                                     {"kind": 1, "count": 448, "nnz": 10},
                                                     {"kind": 0, "count": 2}]},
    {"shard_index": 7, "shard_total": 8, "records": [{"kind": 1, "count": 2048, "nnz": 14}]},
]


def rolling_check(data: bytes) -> int:
    h = CHECK_INIT
    for byte in data:
        h = (((h << CHECK_ROT) | (h >> (32 - CHECK_ROT))) & 0xFFFFFFFF)
        h = (h + byte + CHECK_ADD) & 0xFFFFFFFF
    return h


def varint_decode(data: bytes, off: int):
    value = 0
    while True:
        byte = data[off]
        off += 1
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, off


def svarint_decode(data: bytes, off: int):
    raw, off = varint_decode(data, off)
    magnitude = raw >> 1
    return (-magnitude if raw & 1 else magnitude), off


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
    if len(data) < HEADER_SIZE + 8:
        return {"error": "trailer_check_mismatch"}

    shard_index = data[8]
    shard_total = data[9]
    (record_count,) = struct.unpack("<H", data[10:12])
    index_start = len(data) - 8 - 4 * record_count
    if index_start < HEADER_SIZE:
        return {"error": "trailer_check_mismatch"}
    if rolling_check(data[:index_start]) != struct.unpack("<I", data[-4:])[0]:
        return {"error": "trailer_check_mismatch"}

    index_bytes = data[index_start:index_start + 4 * record_count]
    (stored_check,) = struct.unpack("<I", data[index_start + 4 * record_count:index_start + 4 * record_count + 4])
    if rolling_check(index_bytes) != stored_check:
        return {"error": "index_check_mismatch"}
    wire = [struct.unpack("<I", index_bytes[i * 4:i * 4 + 4])[0] for i in range(record_count)]
    if flags & FLAG_INDEX_DELTA:
        stored = []
        running = 0
        for value in wire:
            running = (running + value) & 0xFFFFFFFF
            stored.append(running)
    else:
        stored = wire

    off = HEADER_SIZE
    actual = []
    records = []
    for index in range(record_count):
        actual.append(off)
        kind = data[off]
        off += 1
        if kind not in KINDS_ALLOWED:
            return {"error": "unsupported_record_kind", "record": index, "kind": kind}
        name_len = data[off]
        off += 1
        name = data[off:off + name_len].decode("ascii")
        off += name_len
        count, off = varint_decode(data, off)
        if kind == KIND_DENSE:
            values = [struct.unpack("<i", data[off + i * 4:off + i * 4 + 4])[0] for i in range(count)]
            off += 4 * count
        elif kind == KIND_SPARSE:
            block_count, off = varint_decode(data, off)
            values = [0] * count
            for _ in range(block_count):
                block_index, off = varint_decode(data, off)
                entries, off = varint_decode(data, off)
                prev = None
                for _ in range(entries):
                    gap, off = varint_decode(data, off)
                    value, off = svarint_decode(data, off)
                    if prev is None:
                        position = block_index * SPARSE_BLOCK + gap
                    else:
                        position = prev + 1 + gap
                    values[position] = value
                    prev = position
        else:
            values = []
            while len(values) < count:
                length, off = varint_decode(data, off)
                value, off = svarint_decode(data, off)
                values.extend([value] * (length + 1))
        records.append({"name": name, "kind": kind, "count": count, "values": values})

    if actual != stored:
        first = next(i for i in range(record_count) if actual[i] != stored[i])
        return {"error": "index_offset_mismatch", "record": first}

    return {"version": VERSION, "shard_index": shard_index, "shard_total": shard_total,
            "record_count": record_count, "records": records}


def main() -> int:
    with open(sys.argv[1], "rb") as fh:
        result = decode(fh.read())
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
