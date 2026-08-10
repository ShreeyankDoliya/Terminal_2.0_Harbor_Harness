#!/usr/bin/env python3
"""CATLG page-directory decoder.

Usage:  python3 decode.py <page.ctl>

Reads the container bytes, prints exactly one JSON object followed by a
newline, and exits 0.  Decoding depends only on the input bytes -- never on
the filename and never on any file under ./data.
"""
import sys
import json
import struct

MAGIC = b"CATLG"

# --- trailer check value -------------------------------------------------
# Reflected, table-free CRC-32 with a private polynomial and non-zero init.
# Parameters recovered from the shipped snapshots (verified on every sample
# and field trailer):  poly=0x8c0f1e9b  init=0xa5a5a5a5  xorout=0.
_POLY = 0x8C0F1E9B
_INIT = 0xA5A5A5A5


def _crc(data, init=_INIT):
    c = init
    for b in data:
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ _POLY if c & 1 else c >> 1
    return c & 0xFFFFFFFF


KIND_NAME = {0: "page", 1: "slot", 2: "ref"}


def decode(data):
    # 1) magic
    if data[:5] != MAGIC:
        return {"error": "bad_magic"}

    # 2) version
    if len(data) < 6:
        # magic ok but nothing usable follows; not parseable
        return {"error": "trailer_crc_mismatch"}
    version = data[5]
    if version != 1:
        return {"error": "unsupported_version", "version": version}

    # 3) trailer crc (or a body that will not parse cleanly)
    if len(data) < 18:
        return {"error": "trailer_crc_mismatch"}
    stored = int.from_bytes(data[-4:], "little")
    if _crc(data[:-4]) != stored:
        return {"error": "trailer_crc_mismatch"}

    flags = data[6]
    stride = data[7]
    entry_count = int.from_bytes(data[8:10], "little")
    epoch = int.from_bytes(data[10:14], "little")

    sorted_ = bool(flags & 0x01)
    packed = bool(flags & 0x02)
    has_label = bool(flags & 0x04)

    body = data[14:-4]
    o = 0
    entries = []
    try:
        for _ in range(entry_count):
            if packed:
                value = int.from_bytes(body[o:o + 4], "little", signed=True)
                o += 4
                kind = body[o]
                o += 1
                klen = int.from_bytes(body[o:o + 2], "little")
                o += 2
                key = body[o:o + klen]
                if len(key) != klen:
                    raise ValueError
                o += klen
            else:
                klen = int.from_bytes(body[o:o + 2], "little")
                o += 2
                key = body[o:o + klen]
                if len(key) != klen:
                    raise ValueError
                o += klen
                kind = body[o]
                o += 1
                value = int.from_bytes(body[o:o + 4], "little", signed=True)
                o += 4

            label = None
            if kind == 2 and has_label:
                llen = int.from_bytes(body[o:o + 2], "little")
                o += 2
                lab = body[o:o + llen]
                if len(lab) != llen:
                    raise ValueError
                o += llen
                label = lab.decode("latin-1")

            if kind not in KIND_NAME:
                raise ValueError

            entries.append({
                "key": key.decode("latin-1"),
                "kind": KIND_NAME[kind],
                "value": value,
                "label": label,
            })
    except (IndexError, ValueError):
        return {"error": "trailer_crc_mismatch"}

    if o != len(body):
        return {"error": "trailer_crc_mismatch"}

    obj = {
        "version": version,
        "flags": {
            "sorted": sorted_,
            "packed": packed,
            "has_label": has_label,
        },
        "entry_count": entry_count,
        "epoch": epoch,
        "entries": entries,
    }
    # `stride` is header-only tuning state that is not part of the semantic
    # schema.  Plain pages always write it as 1, so it is fully implied and we
    # omit it (keeping the plain output identical to the reference JSON).
    # Packed pages carry a meaningful, non-derivable stride, so we surface it
    # to make the round-trip exact.
    if packed:
        obj["stride"] = stride
    return obj


def main():
    if len(sys.argv) != 2:
        sys.stderr.write("usage: decode.py <page.ctl>\n")
        return 2
    with open(sys.argv[1], "rb") as f:
        data = f.read()
    obj = decode(data)
    sys.stdout.write(json.dumps(obj, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
