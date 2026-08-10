#!/usr/bin/env python3
"""CATLG page-directory encoder.

Usage:  python3 encode.py <page.json> <out.ctl>

Reads a decoded page JSON object (as produced by decode.py) and writes the
original container bytes back out.  encode(decode(bytes)) reproduces the input
byte-for-byte.
"""
import sys
import json
import struct

MAGIC = b"CATLG"

_POLY = 0x8C0F1E9B
_INIT = 0xA5A5A5A5


def _crc(data, init=_INIT):
    c = init
    for b in data:
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ _POLY if c & 1 else c >> 1
    return c & 0xFFFFFFFF


KIND_CODE = {"page": 0, "slot": 1, "ref": 2}


def encode(obj):
    flags_obj = obj["flags"]
    sorted_ = bool(flags_obj["sorted"])
    packed = bool(flags_obj["packed"])
    has_label = bool(flags_obj["has_label"])

    flags = (0x01 if sorted_ else 0) | (0x02 if packed else 0) | (0x04 if has_label else 0)

    # stride: only packed pages carry a meaningful one; plain pages write 1.
    stride = obj.get("stride", 1)

    version = obj["version"]
    entry_count = obj["entry_count"]
    epoch = obj["epoch"]

    header = bytearray()
    header += MAGIC
    header.append(version & 0xFF)
    header.append(flags & 0xFF)
    header.append(stride & 0xFF)
    header += struct.pack("<H", entry_count & 0xFFFF)
    header += struct.pack("<I", epoch & 0xFFFFFFFF)

    body = bytearray()
    for e in obj["entries"]:
        key = e["key"].encode("latin-1")
        kind = KIND_CODE[e["kind"]]
        value = int(e["value"])
        if packed:
            body += struct.pack("<i", value)
            body.append(kind)
            body += struct.pack("<H", len(key))
            body += key
        else:
            body += struct.pack("<H", len(key))
            body += key
            body.append(kind)
            body += struct.pack("<i", value)

        if kind == 2 and has_label:
            lab = (e["label"] or "").encode("latin-1")
            body += struct.pack("<H", len(lab))
            body += lab

    out = bytes(header) + bytes(body)
    trailer = _crc(out)
    out += struct.pack("<I", trailer)
    return out


def main():
    if len(sys.argv) != 3:
        sys.stderr.write("usage: encode.py <page.json> <out.ctl>\n")
        return 2
    with open(sys.argv[1], "r") as f:
        obj = json.load(f)
    data = encode(obj)
    with open(sys.argv[2], "wb") as f:
        f.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
