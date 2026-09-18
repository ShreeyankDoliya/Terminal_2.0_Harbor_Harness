#!/usr/bin/env python3
"""FIDX1 container encoder.

Rebuilds a byte-exact FIDX1 (`CATLG`) capture from the JSON document shape
emitted by decode.py.

Header order is magic, base_value (i32 LE), flags (u8), version (u8), three
reserved zero bytes, record_count (u16 LE).  Each record is a selector byte
(mode number in bits 2 and 6, WIDE_VALUE in bit 7, LONG_KEY in bit 3), the key,
and the mode's pre-resolution payload.  The trailer is zlib.crc32 over the whole
preceding file prefix, stored little-endian.
"""

import json
import sys
import zlib

MAGIC = b"\x43\x41\x54\x4c\x47"
SUPPORTED_VERSION = 5

MODE_BIT_LOW = 2      # contributes 1
MODE_BIT_HIGH = 6     # contributes 2
WIDE_BIT = 7
LONG_KEY_BIT = 3

MODE_IDS = {"raw": 0, "delta": 1, "dict": 2, "dictionary": 2}


def write_uvarint(out, value):
    if value < 0:
        raise ValueError("uvarint must be non-negative")
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return


def write_sleb128(out, value):
    """Canonical signed LEB128, the inverse of the decoder's reader."""
    while True:
        byte = value & 0x7F
        value >>= 7
        if (value == 0 and not byte & 0x40) or (value == -1 and byte & 0x40):
            out.append(byte)
            return
        out.append(byte | 0x80)


def encode_record(out, record):
    mode_name = record["mode"]
    if mode_name not in MODE_IDS:
        raise ValueError("unknown record mode: %r" % (mode_name,))
    mode = MODE_IDS[mode_name]

    key = record["key"]
    long_key = bool(record.get("long_key", isinstance(key, str)))
    wide_value = bool(record.get("wide_value", False))

    selector = ((mode & 1) << MODE_BIT_LOW) | (((mode >> 1) & 1) << MODE_BIT_HIGH)
    if wide_value:
        selector |= 1 << WIDE_BIT
    if long_key:
        selector |= 1 << LONG_KEY_BIT
    out.append(selector)

    if long_key:
        key_bytes = key.encode("utf-8") if isinstance(key, str) else bytes([key])
        write_uvarint(out, len(key_bytes))
        out += key_bytes
    else:
        out.append(int(key) & 0xFF)

    if mode == 0:
        width = 4 if wide_value else 2
        out += int(record["raw_value"]).to_bytes(width, "little", signed=True)
    elif mode == 1:
        write_sleb128(out, int(record["delta_raw"]))
    else:
        out.append(int(record["dict_index"]) & 0xFF)


def encode(document):
    out = bytearray()
    out += MAGIC
    out += int(document.get("base_value", 0)).to_bytes(4, "little", signed=True)

    flags = document.get("flags", {})
    flag_byte = 1 if flags.get("reserved_bit_0") else 0
    out.append(flag_byte)

    # A capture only decodes when its version byte is the supported one, so a
    # document that reports anything else still re-encodes to a valid file.
    version = document.get("version", SUPPORTED_VERSION)
    try:
        version = int(version)
    except (TypeError, ValueError):
        version = SUPPORTED_VERSION
    if version != SUPPORTED_VERSION:
        version = SUPPORTED_VERSION
    out.append(version)
    out += b"\x00\x00\x00"

    records = document.get("records", [])
    record_count = int(document.get("record_count", len(records)))
    out += record_count.to_bytes(2, "little")

    for record in records:
        encode_record(out, record)

    out += (zlib.crc32(bytes(out)) & 0xFFFFFFFF).to_bytes(4, "little")
    return bytes(out)


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: encode.py <document.json> <output.mft>\n")
        return 2
    try:
        with open(argv[1], "r", encoding="utf-8") as handle:
            document = json.load(handle)
    except (OSError, ValueError) as exc:
        sys.stderr.write("cannot read %s: %s\n" % (argv[1], exc))
        return 2
    try:
        blob = encode(document)
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError) as exc:
        sys.stderr.write("cannot encode document: %s\n" % (exc,))
        return 1
    try:
        with open(argv[2], "wb") as handle:
            handle.write(blob)
    except OSError as exc:
        sys.stderr.write("cannot write %s: %s\n" % (argv[2], exc))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
