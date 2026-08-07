#!/usr/bin/env python3
"""ELDG v1 encoder. Byte-exact inverse of decode.py."""
import sys
import json
import struct
import zlib

MAGIC = b"ELDG"
VERSION = 1

BUILTIN_CATEGORIES = ["auth", "data", "system"]
KINDS = ["login", "logout", "access", "modify", "alert"]
KIND_INDEX = {k: i for i, k in enumerate(KINDS)}

FLAG_HAS_METADATA = 0x01
FLAG_INCREMENTAL_TABLES = 0x02


def write_uvarint(value):
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def encode_str(s):
    b = s.encode("utf-8")
    return write_uvarint(len(b)) + b


def encode(doc):
    flags = 0
    if doc["flags"]["has_metadata"]:
        flags |= FLAG_HAS_METADATA
    if doc["flags"]["incremental_tables"]:
        flags |= FLAG_INCREMENTAL_TABLES

    event_count = doc["event_count"]
    base_time_ns = doc["base_time_ns"]

    header = MAGIC + bytes([VERSION, flags]) + struct.pack("<H", event_count) + struct.pack("<Q", base_time_ns)

    body = bytearray(header)

    if doc["flags"]["has_metadata"]:
        body += encode_str(doc["metadata"])

    # Actor table.
    actors = doc["actors"]
    body += write_uvarint(len(actors))
    for a in actors:
        body += encode_str(a)

    # Extra-category table.
    extra = doc["extra_categories"]
    body += write_uvarint(len(extra))
    for c in extra:
        body += encode_str(c)

    # Events.
    cur_time = base_time_ns
    for e in doc["events"]:
        delta = e["time_ns"] - cur_time
        cur_time = e["time_ns"]
        body += write_uvarint(delta)
        body += write_uvarint(e["actor_index"])
        body += write_uvarint(e["category_index"])
        body += struct.pack("<H", e["seq"])
        body += bytes([KIND_INDEX[e["kind"]]])
        body += encode_str(e["payload"])

    body += struct.pack("<I", zlib.crc32(bytes(body)))
    return bytes(body)


def main():
    with open(sys.argv[1]) as f:
        doc = json.load(f)
    data = encode(doc)
    with open(sys.argv[2], "wb") as f:
        f.write(data)


if __name__ == "__main__":
    main()
