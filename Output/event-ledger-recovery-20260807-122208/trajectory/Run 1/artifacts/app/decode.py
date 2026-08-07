#!/usr/bin/env python3
"""ELDG v1 decoder. Reads a ledger file and writes one JSON object to stdout."""
import sys
import json
import struct
import zlib

MAGIC = b"ELDG"
VERSION = 1

# Built-in category table (spec §5, reconstructed): low category indices map to
# these names. Extra-category-table entries are indexed starting at len(BUILTIN).
BUILTIN_CATEGORIES = ["auth", "data", "system"]

# Event kinds (spec §6).
KINDS = ["login", "logout", "access", "modify", "alert"]

FLAG_HAS_METADATA = 0x01
FLAG_INCREMENTAL_TABLES = 0x02


class DecodeError(Exception):
    pass


def read_uvarint(buf, pos):
    """LEB128 unsigned varint. Returns (value, new_pos)."""
    result = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise DecodeError("truncated varint")
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
    return result, pos


def decode(data):
    # Precedence 1: magic.
    if len(data) < 4 or data[0:4] != MAGIC:
        return {"error": "bad_magic"}
    # Precedence 2: version.
    if len(data) < 5 or data[4] != VERSION:
        return {"error": "unsupported_version"}
    # Precedence 3: trailer CRC-32.
    if len(data) < 4 or zlib.crc32(data[:-4]) != struct.unpack_from("<I", data, len(data) - 4)[0]:
        return {"error": "trailer_crc_mismatch"}

    flags_byte = data[5]
    has_metadata = bool(flags_byte & FLAG_HAS_METADATA)
    incremental = bool(flags_byte & FLAG_INCREMENTAL_TABLES)
    event_count = struct.unpack_from("<H", data, 6)[0]
    base_time_ns = struct.unpack_from("<Q", data, 8)[0]

    pos = 16

    metadata = None
    if has_metadata:
        mlen, pos = read_uvarint(data, pos)
        metadata = data[pos:pos + mlen].decode("utf-8")
        pos += mlen

    # Actor table.
    actor_count, pos = read_uvarint(data, pos)
    actors = []
    for _ in range(actor_count):
        nlen, pos = read_uvarint(data, pos)
        actors.append(data[pos:pos + nlen].decode("utf-8"))
        pos += nlen

    # Extra-category table.
    cat_count, pos = read_uvarint(data, pos)
    extra_categories = []
    for _ in range(cat_count):
        nlen, pos = read_uvarint(data, pos)
        extra_categories.append(data[pos:pos + nlen].decode("utf-8"))
        pos += nlen

    def category_name(idx):
        if idx < len(BUILTIN_CATEGORIES):
            return BUILTIN_CATEGORIES[idx]
        return extra_categories[idx - len(BUILTIN_CATEGORIES)]

    events = []
    cur_time = base_time_ns
    end = len(data) - 4  # trailer
    for _ in range(event_count):
        delta, pos = read_uvarint(data, pos)
        cur_time += delta
        actor_index, pos = read_uvarint(data, pos)
        category_index, pos = read_uvarint(data, pos)
        seq = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        kind_byte = data[pos]
        pos += 1
        plen, pos = read_uvarint(data, pos)
        payload = data[pos:pos + plen].decode("utf-8")
        pos += plen
        events.append({
            "time_ns": cur_time,
            "actor": actors[actor_index],
            "actor_index": actor_index,
            "category": category_name(category_index),
            "category_index": category_index,
            "seq": seq,
            "kind": KINDS[kind_byte],
            "payload": payload,
        })

    return {
        "version": VERSION,
        "flags": {"has_metadata": has_metadata, "incremental_tables": incremental},
        "metadata": metadata,
        "base_time_ns": base_time_ns,
        "event_count": event_count,
        "actors": actors,
        "extra_categories": extra_categories,
        "events": events,
    }


def main():
    with open(sys.argv[1], "rb") as f:
        data = f.read()
    doc = decode(data)
    sys.stdout.write(json.dumps(doc, indent=2))
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
