#!/usr/bin/env python3
"""HEXBF container encoder.

Reads the JSON document shape emitted by the decoder and rebuilds the original
container byte for byte:

    magic "BYTEA" | base_value:i32 | version:u8 | reserved[3] = 00 00 00
    | record_count:u16 | flags:u8 | records... | crc32:u32 LE

The CRC trailer covers the full file prefix (magic + header + body).
"""

import json
import struct
import sys
import zlib

MAGIC = b"\x42\x59\x54\x45\x41"  # "BYTEA"
RESERVED = b"\x00\x00\x00"

MODE_BIT_LOW = 3
MODE_BIT_HIGH = 7
WIDE_BIT = 1
LONG_KEY_BIT = 0

MODE_IDS = {"raw": 0, "delta": 1, "dictionary": 2, "dict": 2}


def write_uvarint(value):
    """Unsigned LEB128, minimally encoded."""
    if value < 0:
        raise ValueError("uvarint cannot be negative")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def write_sleb128(value):
    """Signed LEB128, minimally encoded (sign-extended final byte)."""
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        done = (value == 0 and not byte & 0x40) or (value == -1 and byte & 0x40)
        if done:
            out.append(byte)
            return bytes(out)
        out.append(byte | 0x80)


def encode_record(record):
    mode_name = record["mode"]
    mode = MODE_IDS[mode_name]
    wide_value = bool(record.get("wide_value", False))
    long_key = bool(record.get("long_key", False))

    selector = 0
    selector |= (mode & 1) << MODE_BIT_LOW
    selector |= ((mode >> 1) & 1) << MODE_BIT_HIGH
    selector |= int(wide_value) << WIDE_BIT
    selector |= int(long_key) << LONG_KEY_BIT

    out = bytearray([selector])

    key = record["key"]
    if long_key:
        key_bytes = key.encode("utf-8") if isinstance(key, str) else bytes(key)
        out += write_uvarint(len(key_bytes))
        out += key_bytes
    else:
        out.append(int(key) & 0xFF)

    if mode == 0:
        raw_value = int(record["raw_value"])
        if wide_value:
            out += struct.pack("<i", raw_value)
        else:
            out += struct.pack("<h", raw_value)
    elif mode == 1:
        out += write_sleb128(int(record["delta_raw"]))
    else:
        out.append(int(record["dict_index"]) & 0xFF)

    return bytes(out)


def encode(document):
    version = int(document.get("version", 1))
    base_value = int(document.get("base_value", 0))
    records = document.get("records") or []
    record_count = int(document.get("record_count", len(records)))

    flags_field = document.get("flags") or {}
    flags = 1 if flags_field.get("reserved_bit_0") else 0

    out = bytearray(MAGIC)
    out += struct.pack("<i", base_value)
    out.append(version & 0xFF)
    out += RESERVED
    out += struct.pack("<H", record_count & 0xFFFF)
    out.append(flags & 0xFF)

    for record in records:
        out += encode_record(record)

    out += struct.pack("<I", zlib.crc32(bytes(out)) & 0xFFFFFFFF)
    return bytes(out)


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: encode.py <document.json> <output.mbin>\n")
        return 2
    with open(argv[1], "r", encoding="utf-8") as handle:
        document = json.load(handle)
    data = encode(document)
    with open(argv[2], "wb") as handle:
        handle.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
