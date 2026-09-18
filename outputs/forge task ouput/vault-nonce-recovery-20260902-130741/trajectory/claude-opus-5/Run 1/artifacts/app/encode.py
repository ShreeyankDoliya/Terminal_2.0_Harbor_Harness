#!/usr/bin/env python3
"""Encoder for the NONCE ciphered record container (v1.0 spec, version byte 5).

Usage:  python3 encode.py <document.json> <output.vlt>

Reads the JSON document shape emitted by decode.py and rebuilds the original
container byte for byte.
"""

import json
import sys
import zlib

MAGIC = b"\x53\x45\x41\x4c\x42"
VERSION = 5

MODE_BIT_LOW = 3          # contributes 1
MODE_BIT_HIGH = 5         # contributes 2
LONG_KEY_BIT = 1
WIDE_VALUE_BIT = 7

MODE_IDS = {
    "delta": 0,
    "dict": 1,
    "dictionary": 1,
    "raw": 2,
}


def uvarint(value):
    out = bytearray()
    value = int(value)
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def sleb128(value):
    """Canonical minimal signed LEB128."""
    out = bytearray()
    value = int(value)
    while True:
        byte = value & 0x7F
        value >>= 7            # Python's >> is arithmetic, so this sign-extends.
        done = (value == 0 and not (byte & 0x40)) or (value == -1 and (byte & 0x40))
        if done:
            out.append(byte)
            return bytes(out)
        out.append(byte | 0x80)


def selector_byte(mode_id, wide_value, long_key):
    selector = 0
    if mode_id & 1:
        selector |= 1 << MODE_BIT_LOW
    if mode_id & 2:
        selector |= 1 << MODE_BIT_HIGH
    if wide_value:
        selector |= 1 << WIDE_VALUE_BIT
    if long_key:
        selector |= 1 << LONG_KEY_BIT
    return bytes([selector])


def encode_key(key, long_key):
    if long_key:
        raw = key.encode("utf-8") if isinstance(key, str) else str(key).encode("utf-8")
        return uvarint(len(raw)) + raw
    return bytes([int(key) & 0xFF])


def encode_record(record):
    mode_name = record["mode"]
    mode_id = MODE_IDS[mode_name]
    key = record["key"]
    long_key = bool(record.get("long_key", isinstance(key, str)))
    wide_value = bool(record.get("wide_value", False))

    out = bytearray()
    out += selector_byte(mode_id, wide_value, long_key)
    out += encode_key(key, long_key)

    if mode_id == 2:      # raw
        payload = int(record["raw_value"])
        width = 4 if wide_value else 2
        out += (payload & ((1 << (width * 8)) - 1)).to_bytes(width, "little")
    elif mode_id == 0:    # delta
        out += sleb128(int(record["delta_raw"]))
    else:                 # dictionary
        out += bytes([int(record["dict_index"]) & 0xFF])
    return bytes(out)


def encode(document):
    flags_field = document.get("flags") or {}
    if isinstance(flags_field, int):
        flags = flags_field & 0xFF
    else:
        flags = 0x01 if flags_field.get("reserved_bit_0") else 0x00

    version = int(document.get("version", VERSION))
    records = document.get("records") or []
    record_count = int(document.get("record_count", len(records)))
    base_value = int(document.get("base_value", 0))

    body = bytearray()
    for record in records:
        body += encode_record(record)

    header = bytearray()
    header += MAGIC
    header.append(flags & 0xFF)
    header.append(version & 0xFF)
    header += (record_count & 0xFFFF).to_bytes(2, "little")
    header += (base_value & 0xFFFFFFFF).to_bytes(4, "little")
    header += b"\x00\x00\x00"

    payload = bytes(header) + bytes(body)
    crc = zlib.crc32(payload[len(MAGIC):]) & 0xFFFFFFFF
    return payload + crc.to_bytes(4, "little")


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: encode.py <document.json> <output.vlt>\n")
        return 2
    with open(argv[1], "r", encoding="utf-8") as handle:
        document = json.load(handle)
    with open(argv[2], "wb") as handle:
        handle.write(encode(document))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
