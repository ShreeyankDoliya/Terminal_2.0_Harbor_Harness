#!/usr/bin/env python3
"""VECTF v3 product-quantized embedding store reader.

Invoked as: python3 decode.py <store.inf>
Prints exactly one JSON object to stdout followed by a newline, then exits 0.
"""
import sys
import json
import struct

MASK = (1 << 32) - 1
MULT = 0x2545F491          # trailer multiplier (recovered from labelled stores)
INIT = 0x4D5A3B11          # trailer initial register


def trailer_checksum(body):
    reg = INIT
    for byte in body:
        reg = (reg + byte) & MASK
        reg = (reg * MULT) & MASK
        reg = (reg ^ (reg >> 15)) & MASK
    return reg


def bits_for(k):
    """Smallest number of bits able to address k centroids."""
    b = 0
    while (1 << b) < k:
        b += 1
    return b


def read_uvarint(data, pos):
    """Unsigned LEB128: 7 bits/byte, LSB first, continuation in high bit."""
    result = 0
    shift = 0
    while True:
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            break
        shift += 7
    return result, pos


def read_svarint(data, pos):
    """Signed LEB128 (SLEB128): two's-complement sign extension, not zig-zag."""
    result = 0
    shift = 0
    while True:
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        shift += 7
        if not (byte & 0x80):
            if byte & 0x40:
                result |= (-1 << shift)
            break
    return result, pos


def to_int16(v):
    """Wrap an integer into the signed int16 range."""
    return ((v + 0x8000) & 0xFFFF) - 0x8000


def emit(obj):
    sys.stdout.write(json.dumps(obj))
    sys.stdout.write("\n")
    sys.exit(0)


def main():
    path = sys.argv[1]
    with open(path, "rb") as f:
        data = f.read()

    # 1. magic
    if len(data) < 5 or data[0:5] != b"VECTF":
        emit({"error": "bad_magic"})

    # 2. version
    version = data[5]
    if version != 3:
        emit({"error": "unsupported_version", "version": version})

    # 3. flags
    flags = struct.unpack_from("<H", data, 6)[0]
    if flags != 0:
        emit({"error": "reserved_flags_set", "flags": flags})

    # 4. trailer check over every preceding byte
    body = data[:-4]
    trailer = struct.unpack_from("<I", data, len(data) - 4)[0]
    if trailer_checksum(body) != trailer:
        emit({"error": "trailer_check_mismatch"})

    m = data[8]
    sub_dim = data[9]
    k = data[10]
    record_count = struct.unpack_from("<H", data, 11)[0]

    width = bits_for(k)
    dims = m * sub_dim

    # codebooks: m * k * sub_dim int16, centroid-major within each subquantizer:
    #   value(sq, centroid, d) = cents[(sq * k + centroid) * sub_dim + d]
    ncb = m * k * sub_dim
    cents = list(struct.unpack_from("<%dh" % ncb, data, 13))
    pos = 13 + ncb * 2

    # Structurally parse every record, collecting range errors so precedence
    # (all code errors before any residual error) can be applied globally.
    records = []          # (id, idxs, residuals)
    code_error = None     # (record_index, code)
    residual_error = None  # (record_index, position)

    for r in range(record_count):
        rid, pos = read_uvarint(data, pos)
        nbytes = (m * width + 7) // 8
        packed = int.from_bytes(data[pos:pos + nbytes], "big")
        pos += nbytes
        total_bits = nbytes * 8
        idxs = []
        for j in range(m):
            shift = total_bits - (j + 1) * width
            idxs.append((packed >> shift) & ((1 << width) - 1))
        if code_error is None:
            for idx in idxs:
                if idx >= k:
                    code_error = (r, idx)
                    break

        res_count = data[pos]
        pos += 1
        residuals = []
        for _ in range(res_count):
            dim, pos = read_uvarint(data, pos)
            delta, pos = read_svarint(data, pos)
            residuals.append((dim, delta))
            if residual_error is None and dim >= dims:
                residual_error = (r, dim)
        records.append((rid, idxs, residuals))

    # 5. code_out_of_range takes precedence over residual_out_of_range
    if code_error is not None:
        emit({"error": "code_out_of_range", "record": code_error[0], "code": code_error[1]})

    # 6. residual_out_of_range
    if residual_error is not None:
        emit({"error": "residual_out_of_range", "record": residual_error[0], "position": residual_error[1]})

    # Assemble vectors.
    out_records = []
    for rid, idxs, residuals in records:
        vec = []
        for sq in range(m):
            base = (sq * k + idxs[sq]) * sub_dim
            for d in range(sub_dim):
                vec.append(cents[base + d])
        for dim, delta in residuals:
            vec[dim] = to_int16(vec[dim] + delta)
        out_records.append({"id": rid, "vector": vec})

    emit({
        "version": version,
        "subquantizers": m,
        "sub_dim": sub_dim,
        "centroids": k,
        "record_count": record_count,
        "records": out_records,
    })


if __name__ == "__main__":
    main()
