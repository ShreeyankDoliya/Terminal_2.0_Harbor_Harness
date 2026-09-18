#!/usr/bin/env python3
"""RMNDR container encoder.

Reads a decoded document (the JSON shape emitted by decode.py) and rebuilds
the original container byte for byte.

Header fields are written in their generated order -- base_value, version,
record_count, reserved, flags -- after the ASCII magic.  Record selectors are
rebuilt from the mode identifiers and flag bit positions; raw payloads are
little-endian signed i16/i32, delta payloads are signed LEB128, dictionary
payloads are the stored u8 index.  The trailer is zlib.crc32 over the header
bytes after the magic followed by the body.
"""

import json
import sys
import zlib

MAGIC = b"\x52\x4d\x4e\x44\x52"
DEFAULT_VERSION = 2

MODE_IDS = {"raw": 2, "delta": 1, "dict": 0, "dictionary": 0}

LONG_KEY_BIT = 1
MODE_LOW_BIT = 3   # contributes 1
MODE_HIGH_BIT = 5  # contributes 2
WIDE_VALUE_BIT = 6


def write_uvarint(value):
    """Unsigned LEB128."""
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
    """Signed LEB128, canonical (shortest) form."""
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        done = (value == 0 and not byte & 0x40) or (value == -1 and byte & 0x40)
        if done:
            out.append(byte)
            return bytes(out)
        out.append(byte | 0x80)


def build_selector(mode_id, wide_value, long_key):
    selector = 0
    if mode_id & 1:
        selector |= 1 << MODE_LOW_BIT
    if mode_id & 2:
        selector |= 1 << MODE_HIGH_BIT
    if wide_value:
        selector |= 1 << WIDE_VALUE_BIT
    if long_key:
        selector |= 1 << LONG_KEY_BIT
    return selector


def encode_key(key, long_key):
    if not long_key:
        return bytes([int(key) & 0xFF])
    raw = key.encode("utf-8") if isinstance(key, str) else bytes(key)
    return write_uvarint(len(raw)) + raw


def encode_record(record):
    mode_name = record["mode"]
    mode_id = MODE_IDS[mode_name]
    long_key = bool(record.get("long_key", isinstance(record.get("key"), str)))
    wide_value = bool(record.get("wide_value", False))

    out = bytearray()
    out.append(build_selector(mode_id, wide_value, long_key))
    out += encode_key(record["key"], long_key)

    if mode_id == 2:
        payload = int(record["raw_value"])
        width = 4 if wide_value else 2
        out += payload.to_bytes(width, "little", signed=True)
    elif mode_id == 1:
        out += write_sleb128(int(record["delta_raw"]))
    else:
        out.append(int(record["dict_index"]) & 0xFF)

    return bytes(out)


def encode(document):
    records = document.get("records", [])
    record_count = int(document.get("record_count", len(records)))
    base_value = int(document.get("base_value", 0))
    version = int(document.get("version", DEFAULT_VERSION))

    flags_field = document.get("flags", {})
    if isinstance(flags_field, dict):
        flags = 1 if flags_field.get("reserved_bit_0") else 0
    else:
        flags = int(flags_field) & 0xFF

    header_tail = bytearray()
    header_tail += base_value.to_bytes(4, "little", signed=True)
    header_tail.append(version & 0xFF)
    header_tail += (record_count & 0xFFFF).to_bytes(2, "little")
    header_tail += b"\x00\x00\x00"
    header_tail.append(flags)

    body = bytearray()
    for record in records:
        body += encode_record(record)

    covered = bytes(header_tail) + bytes(body)
    crc = zlib.crc32(covered) & 0xFFFFFFFF
    return MAGIC + covered + crc.to_bytes(4, "little")


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: encode.py <document.json> <output.tdo>\n")
        return 2

    with open(argv[1], "r", encoding="utf-8") as handle:
        document = json.load(handle)

    data = encode(document)
    with open(argv[2], "wb") as handle:
        handle.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
