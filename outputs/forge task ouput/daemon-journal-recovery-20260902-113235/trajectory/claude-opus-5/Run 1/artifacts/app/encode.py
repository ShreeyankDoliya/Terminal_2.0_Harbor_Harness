#!/usr/bin/env python3
"""LOGRC container encoder.

Reads a decoded LOGRC document (the JSON shape emitted by decode.py) and
writes the container it came from, byte for byte.

  header  magic "LOGRC" | flags u8 | base_value i32 LE | reserved 3x 0x00 |
          version u8 | record_count u16 LE
  body    one record per document record, in document order
  trailer u32 LE zlib.crc32 over the whole file prefix before the trailer
"""

import json
import sys
import zlib

MAGIC = b"LOGRC"
DEFAULT_VERSION = 2

MODE_BIT_LOW = 5          # contributes 1 to the mode number
MODE_BIT_HIGH = 7         # contributes 2 to the mode number
WIDE_VALUE_BIT = 6
LONG_KEY_BIT = 3

MODE_IDS = {"delta": 0, "dictionary": 1, "dict": 1, "raw": 2}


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


def zigzag_encode(value):
    """n >= 0 -> 2n; n < 0 -> 2|n| - 1."""
    return 2 * value if value >= 0 else 2 * (-value) - 1


def encode_key(key, long_key):
    if long_key:
        raw = key.encode("utf-8") if isinstance(key, str) else str(key).encode("utf-8")
        return uvarint(len(raw)) + raw
    return bytes([int(key) & 0xFF])


def encode_record(record):
    mode_name = record["mode"]
    mode = MODE_IDS[mode_name]

    key = record["key"]
    if "long_key" in record:
        long_key = bool(record["long_key"])
    else:
        long_key = isinstance(key, str)

    if "wide_value" in record:
        wide_value = bool(record["wide_value"])
    elif mode == 2:
        payload = int(record.get("raw_value", record["value"]))
        wide_value = not (-0x8000 <= payload <= 0x7FFF)
    else:
        wide_value = False

    selector = 0
    if mode & 1:
        selector |= 1 << MODE_BIT_LOW
    if mode & 2:
        selector |= 1 << MODE_BIT_HIGH
    if wide_value:
        selector |= 1 << WIDE_VALUE_BIT
    if long_key:
        selector |= 1 << LONG_KEY_BIT

    out = bytearray()
    out.append(selector)
    out += encode_key(key, long_key)

    if mode == 2:  # raw
        payload = int(record.get("raw_value", record["value"]))
        width = 4 if wide_value else 2
        out += payload.to_bytes(width, "little", signed=True)
    elif mode == 0:  # delta
        delta = int(record["delta_raw"])
        out += uvarint(zigzag_encode(delta))
    else:  # dictionary
        out.append(int(record["dict_index"]) & 0xFF)

    return bytes(out)


def encode(document):
    flags = document.get("flags") or {}
    flag_byte = 0x01 if flags.get("reserved_bit_0") else 0x00
    base_value = int(document.get("base_value", 0))
    version = int(document.get("version", DEFAULT_VERSION))
    records = document.get("records") or []
    record_count = int(document.get("record_count", len(records)))

    out = bytearray()
    out += MAGIC
    out.append(flag_byte & 0xFF)
    out += base_value.to_bytes(4, "little", signed=True)
    out += b"\x00\x00\x00"
    out.append(version & 0xFF)
    out += record_count.to_bytes(2, "little")

    for record in records:
        out += encode_record(record)

    out += (zlib.crc32(bytes(out)) & 0xFFFFFFFF).to_bytes(4, "little")
    return bytes(out)


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: encode.py <document.json> <output.mtab>\n")
        return 2

    with open(argv[1], "r", encoding="utf-8") as handle:
        document = json.load(handle)

    if isinstance(document, dict) and "error" in document:
        sys.stderr.write("refusing to encode an error document\n")
        return 2

    data = encode(document)
    with open(argv[2], "wb") as handle:
        handle.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
