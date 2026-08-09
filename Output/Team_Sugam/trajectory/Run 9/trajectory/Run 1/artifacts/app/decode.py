#!/usr/bin/env python3
"""Decoder for WGHT1 v1.0 optimiser-state checkpoint shards (format OPTST)."""
import sys
import json

MAGIC = b"WGHT1"
VERSION = 3
CKSUM_INIT = 0x1F35C0A9
CKSUM_K = 0x9E37
BLOCK = 64


def _rotl(x, n):
    return ((x << n) | (x >> (32 - n))) & 0xFFFFFFFF


def checksum(data):
    reg = CKSUM_INIT
    for b in data:
        reg = (_rotl(reg, 7) + b + CKSUM_K) & 0xFFFFFFFF
    return reg


class _Reject(Exception):
    def __init__(self, obj):
        self.obj = obj


def _uvarint(data, pos):
    """Unsigned varint: 7 bits/byte, high bit = continuation, big-endian digits."""
    val = 0
    while True:
        b = data[pos]
        pos += 1
        val = (val << 7) | (b & 0x7F)
        if not (b & 0x80):
            break
    return val, pos


def _svarint(data, pos):
    """Signed varint: wraps the unsigned one, sign-magnitude with sign in the LSB."""
    u, pos = _uvarint(data, pos)
    mag = u >> 1
    return (-mag if (u & 1) else mag), pos


def _to_i32(u):
    return u - 0x100000000 if u & 0x80000000 else u


def _decode_dense(data, pos, count):
    values = []
    for _ in range(count):
        v = int.from_bytes(data[pos:pos + 4], "little")
        values.append(_to_i32(v))
        pos += 4
    return values, pos


def _decode_sparse(data, pos, count):
    values = [0] * count
    nblocks, pos = _uvarint(data, pos)
    for _ in range(nblocks):
        blocknum, pos = _uvarint(data, pos)
        nentries, pos = _uvarint(data, pos)
        prev = 0
        for e in range(nentries):
            field, pos = _uvarint(data, pos)
            v, pos = _svarint(data, pos)
            if e == 0:
                p = field
            else:
                p = prev + field + 1
            prev = p
            values[blocknum * BLOCK + p] = v
    return values, pos


def _decode_runlength(data, pos, count):
    values = []
    while len(values) < count:
        field, pos = _uvarint(data, pos)
        v, pos = _svarint(data, pos)
        run = field + 1
        values.extend([v] * run)
    return values, pos


def decode(data):
    # 1. magic
    if data[:5] != MAGIC:
        raise _Reject({"error": "bad_magic"})
    # 2. version
    version = data[5]
    if version != VERSION:
        raise _Reject({"error": "unsupported_version", "version": version})
    # 3. flags
    flags = int.from_bytes(data[6:8], "little")
    if flags & ~1:
        raise _Reject({"error": "reserved_flags_set", "flags": flags})

    shard_index = data[8]
    shard_total = data[9]
    record_count = int.from_bytes(data[10:12], "little")

    index_start = len(data) - 8 - 4 * record_count

    # 4. trailer check: covers every byte before the index table
    stored_trailer = int.from_bytes(data[-4:], "little")
    if checksum(data[:index_start]) != stored_trailer:
        raise _Reject({"error": "trailer_check_mismatch"})

    # 5. index check: covers the index table bytes alone
    index_bytes = data[index_start:index_start + 4 * record_count]
    stored_index_check = int.from_bytes(
        data[index_start + 4 * record_count:index_start + 4 * record_count + 4], "little")
    if checksum(index_bytes) != stored_index_check:
        raise _Reject({"error": "index_check_mismatch"})

    # 6. walk records
    pos = 12
    records = []
    record_starts = []
    for i in range(record_count):
        record_starts.append(pos)
        kind = data[pos]
        pos += 1
        if kind not in (0, 1, 2):
            raise _Reject({"error": "unsupported_record_kind",
                           "record": i + 1, "kind": kind})
        name_len = data[pos]
        pos += 1
        name = data[pos:pos + name_len].decode("ascii")
        pos += name_len
        count, pos = _uvarint(data, pos)
        if kind == 0:
            values, pos = _decode_dense(data, pos, count)
        elif kind == 1:
            values, pos = _decode_sparse(data, pos, count)
        else:
            values, pos = _decode_runlength(data, pos, count)
        records.append({"name": name, "kind": kind, "count": count, "values": values})

    # 7. index-offset check, after the whole record region has been walked
    entries = [int.from_bytes(data[index_start + 4 * i:index_start + 4 * i + 4], "little")
               for i in range(record_count)]
    if flags & 1:
        acc = 0
        recon = []
        for e in entries:
            acc = (acc + e) & 0xFFFFFFFF
            recon.append(acc)
    else:
        recon = entries
    for i in range(record_count):
        if recon[i] != record_starts[i]:
            raise _Reject({"error": "index_offset_mismatch", "record": i + 1})

    return {
        "version": version,
        "shard_index": shard_index,
        "shard_total": shard_total,
        "record_count": record_count,
        "records": records,
    }


def main():
    path = sys.argv[1]
    with open(path, "rb") as f:
        data = f.read()
    try:
        result = decode(data)
    except _Reject as r:
        result = r.obj
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
