#!/usr/bin/env python3
"""BTRE1 container encoder.

Reads the JSON document shape produced by decode.py and rebuilds the original
Indexwright BTRE1 ".idx" container byte for byte.
"""

import json
import sys
import zlib

MAGIC = b"\x49\x44\x58\x51\x52"
TRAILER_SIZE = 4
SUPPORTED_VERSION = 5

MODE_IDS = {
    "raw": 1,
    "delta": 0,
    "dict": 2,
    "dictionary": 2,
}


def uvarint(value):
    if value < 0:
        raise ValueError("uvarint cannot encode a negative value")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def zigzag_encode(n):
    """0 -> 0, -1 -> 1, 1 -> 2, -2 -> 3 ..."""
    return -2 * n - 1 if n < 0 else 2 * n


def signed_bytes(value, width):
    limit = 1 << (width * 8)
    return (value & (limit - 1)).to_bytes(width, "little")


def encode_key(record):
    key = record["key"]
    if record.get("long_key", isinstance(key, str)):
        raw = key.encode("utf-8") if isinstance(key, str) else str(key).encode("utf-8")
        return uvarint(len(raw)) + raw
    return bytes([key & 0xFF])


def encode_record(record):
    mode_name = record["mode"]
    if mode_name not in MODE_IDS:
        raise ValueError("unknown record mode: %r" % (mode_name,))
    mode = MODE_IDS[mode_name]

    long_key = bool(record.get("long_key", isinstance(record["key"], str)))
    wide_value = bool(record.get("wide_value", False))

    selector = (mode & 0b11) << 4
    if wide_value:
        selector |= 0b10
    if long_key:
        selector |= 0b1

    out = bytearray()
    out.append(selector)
    out += encode_key(record)

    if mode == 1:
        out += signed_bytes(int(record["raw_value"]), 4 if wide_value else 2)
    elif mode == 0:
        out += uvarint(zigzag_encode(int(record["delta_raw"])))
    else:
        out.append(int(record["dict_index"]) & 0xFF)

    return bytes(out)


def encode(doc):
    flags = doc.get("flags") or {}
    flag_byte = 0b1 if flags.get("reserved_bit_0") else 0
    records = doc.get("records") or []
    record_count = int(doc.get("record_count", len(records)))
    version = int(doc.get("version", SUPPORTED_VERSION))

    out = bytearray()
    out += MAGIC
    out.append(flag_byte & 0xFF)
    out += (record_count & 0xFFFF).to_bytes(2, "little")
    out.append(version & 0xFF)
    out += b"\x00\x00\x00"
    out += signed_bytes(int(doc.get("base_value", 0)), 4)

    for record in records:
        out += encode_record(record)

    out += (zlib.crc32(bytes(out)) & 0xFFFFFFFF).to_bytes(TRAILER_SIZE, "little")
    return bytes(out)


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: encode.py <document.json> <output.idx>\n")
        return 2
    with open(argv[1], "r", encoding="utf-8") as handle:
        doc = json.load(handle)
    with open(argv[2], "wb") as handle:
        handle.write(encode(doc))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
