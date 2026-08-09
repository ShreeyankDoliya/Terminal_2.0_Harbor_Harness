#!/usr/bin/env python3
"""SNIDX v1.0 encoder. Usage: python3 encode.py <document.json> <output.snidx>"""
import sys
import json
import zlib

KIND_CODES = {"file": 0, "dir": 1, "symlink": 2}


def common_prefix_len(a, b):
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


def encode(doc):
    flags_obj = doc["flags"]
    has_targets = bool(flags_obj["has_targets"])
    packed = bool(flags_obj["packed"])
    version = doc["version"]
    entry_count = doc["entry_count"]
    base_time = doc["base_time"]
    entries = doc["entries"]

    flags = (0x01 if has_targets else 0) | (0x02 if packed else 0)

    out = bytearray()
    out += b"SNIDX"
    out.append(version & 0xFF)
    out.append(flags & 0xFF)
    out += entry_count.to_bytes(2, "little")
    out += (base_time & 0xFFFFFFFF).to_bytes(4, "little")
    out += b"\x00\x00\x00"  # reserved

    prev_name = b""
    for e in entries:
        name = e["name"].encode("ascii")
        kind = KIND_CODES[e["kind"]]
        size = e["size"]
        mtime_off = e["mtime"] - base_time

        if packed:
            pl = common_prefix_len(prev_name, name)
            suffix = name[pl:]
            out.append(pl)
            out.append(len(suffix))
            out += suffix
        else:
            out.append(len(name))
            out += name
        prev_name = name

        out.append(kind)
        out += size.to_bytes(8, "little")
        out += (mtime_off & 0xFFFFFFFF).to_bytes(4, "little")

        if kind == 2 and has_targets:
            target = e["target"]
            tb = ("" if target is None else target).encode("ascii")
            out.append(len(tb))
            out += tb

    crc = zlib.crc32(bytes(out)) & 0xFFFFFFFF
    out += crc.to_bytes(4, "little")
    return bytes(out)


def main():
    if len(sys.argv) != 3:
        sys.stderr.write("usage: encode.py <document.json> <output.snidx>\n")
        return 2
    with open(sys.argv[1], "r") as f:
        doc = json.load(f)
    data = encode(doc)
    with open(sys.argv[2], "wb") as f:
        f.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
