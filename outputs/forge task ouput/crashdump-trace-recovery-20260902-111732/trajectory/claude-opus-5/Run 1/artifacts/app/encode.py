#!/usr/bin/env python3
"""COREZ container encoder.

Reads the JSON document shape emitted by ``decode.py`` and rebuilds the
original container byte for byte.
"""

import json
import sys
import zlib

MAGIC = b"\x54\x52\x41\x43\x45"
TRAILER_SIZE = 4
DEFAULT_VERSION = 4

MODE_BIT_LOW = 2         # contributes 1
MODE_BIT_HIGH = 5        # contributes 2
LONG_KEY_BIT = 1
WIDE_VALUE_BIT = 7

MODE_IDS = {"delta": 0, "dict": 1, "dictionary": 1, "raw": 2}


def uvarint(value):
    if value < 0:
        raise ValueError("uvarint of negative value")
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
    """n >= 0 -> 2n; n < 0 -> 2|n| - 1."""
    return (n << 1) if n >= 0 else ((-n << 1) - 1)


def to_bytes_signed(value, width):
    return (value & ((1 << (width * 8)) - 1)).to_bytes(width, "little")


def encode_record(record):
    mode_name = record["mode"]
    mode = MODE_IDS[mode_name]

    long_key = bool(record.get("long_key", isinstance(record.get("key"), str)))
    wide_value = bool(record.get("wide_value", False))

    selector = 0
    if mode & 1:
        selector |= 1 << MODE_BIT_LOW
    if mode & 2:
        selector |= 1 << MODE_BIT_HIGH
    if long_key:
        selector |= 1 << LONG_KEY_BIT
    if wide_value:
        selector |= 1 << WIDE_VALUE_BIT

    out = bytearray()
    out.append(selector)

    key = record["key"]
    if long_key:
        key_bytes = key.encode("utf-8") if isinstance(key, str) else bytes(key)
        out += uvarint(len(key_bytes))
        out += key_bytes
    else:
        out.append(int(key) & 0xFF)

    if mode == 2:  # raw
        out += to_bytes_signed(int(record["raw_value"]), 4 if wide_value else 2)
    elif mode == 0:  # delta
        out += uvarint(zigzag_encode(int(record["delta_raw"])))
    else:  # dictionary
        out.append(int(record["dict_index"]) & 0xFF)

    return bytes(out)


def encode(document):
    flags = 0
    doc_flags = document.get("flags") or {}
    if doc_flags.get("reserved_bit_0"):
        flags |= 0x01

    records = document.get("records") or []
    record_count = int(document.get("record_count", len(records)))
    base_value = int(document.get("base_value", 0))
    version = int(document.get("version", DEFAULT_VERSION))

    header = bytearray()
    header += MAGIC
    header.append(flags & 0xFF)
    header += (record_count & 0xFFFF).to_bytes(2, "little")
    header += b"\x00\x00\x00"
    header.append(version & 0xFF)
    header += to_bytes_signed(base_value, 4)

    body = bytearray()
    for record in records:
        body += encode_record(record)

    crc = zlib.crc32(bytes(header[len(MAGIC):]) + bytes(body)) & 0xFFFFFFFF
    return bytes(header) + bytes(body) + crc.to_bytes(TRAILER_SIZE, "little")


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: encode.py <document.json> <output.cor>\n")
        return 2
    with open(argv[1], "r", encoding="utf-8") as handle:
        document = json.load(handle)
    with open(argv[2], "wb") as handle:
        handle.write(encode(document))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
