#!/usr/bin/env python3
"""COREZ container decoder.

Reads a COREZ capture (magic ``TRACE``, version 4) and prints exactly one JSON
object on stdout, exiting 0 even for damaged captures.

Layout (see COREZ Container Format v1.0):
  header  16 bytes : magic[5] flags[1] record_count[u16 LE] reserved[3]
                     version[1] base_value[i32 LE]
  body    variable : ``record_count`` records
  trailer 4 bytes  : u32 LE zlib.crc32 over header-after-magic + body
"""

import json
import sys
import zlib

MAGIC = b"\x54\x52\x41\x43\x45"
HEADER_SIZE = 16
TRAILER_SIZE = 4
SUPPORTED_VERSION = 4

# Selector bit layout.
MODE_BIT_LOW = 2         # contributes 1
MODE_BIT_HIGH = 5        # contributes 2
LONG_KEY_BIT = 1
WIDE_VALUE_BIT = 7
RESERVED_SELECTOR_BITS = (0, 3, 4, 6)

MODE_DELTA = 0
MODE_DICT = 1
MODE_RAW = 2

MODE_NAMES = {MODE_DELTA: "delta", MODE_DICT: "dict", MODE_RAW: "raw"}


class Malformed(Exception):
    """Body could not be parsed -> truncated_record."""


class Reader:
    __slots__ = ("data", "pos")

    def __init__(self, data):
        self.data = data
        self.pos = 0

    def byte(self):
        if self.pos >= len(self.data):
            raise Malformed("eof")
        b = self.data[self.pos]
        self.pos += 1
        return b

    def take(self, n):
        if n < 0 or self.pos + n > len(self.data):
            raise Malformed("eof")
        chunk = self.data[self.pos:self.pos + n]
        self.pos += n
        return chunk

    def uvarint(self):
        """Unsigned LEB128: 7 bits per byte, low group first, high bit = more."""
        result = 0
        shift = 0
        while True:
            b = self.byte()
            result |= (b & 0x7F) << shift
            if not (b & 0x80):
                return result
            shift += 7
            if shift > 63:
                raise Malformed("varint too long")


def zigzag_decode(n):
    """0 -> 0, 1 -> -1, 2 -> 1, 3 -> -2 ..."""
    if n & 1:
        return -((n + 1) >> 1)
    return n >> 1


def signed(value, bits):
    limit = 1 << bits
    value &= limit - 1
    if value >= limit >> 1:
        value -= limit
    return value


def decode_body(body, count, base_value):
    reader = Reader(body)
    running = base_value
    dictionary = []
    records = []

    for _ in range(count):
        selector = reader.byte()

        for bit in RESERVED_SELECTOR_BITS:
            if selector & (1 << bit):
                raise Malformed("reserved selector bit set")

        mode = 0
        if selector & (1 << MODE_BIT_LOW):
            mode += 1
        if selector & (1 << MODE_BIT_HIGH):
            mode += 2
        if mode not in MODE_NAMES:
            raise Malformed("unknown mode")

        long_key = bool(selector & (1 << LONG_KEY_BIT))
        wide_value = bool(selector & (1 << WIDE_VALUE_BIT))

        if long_key:
            length = reader.uvarint()
            raw_key = reader.take(length)
            try:
                key = raw_key.decode("utf-8")
            except UnicodeDecodeError:
                raise Malformed("bad utf-8 key")
        else:
            key = reader.byte()

        record = {
            "key": key,
            "mode": MODE_NAMES[mode],
            "wide_value": wide_value,
            "long_key": long_key,
        }

        if mode == MODE_RAW:
            width = 4 if wide_value else 2
            raw_value = signed(
                int.from_bytes(reader.take(width), "little"), width * 8
            )
            running = raw_value
            record["raw_value"] = raw_value
        elif mode == MODE_DELTA:
            delta_raw = zigzag_decode(reader.uvarint())
            running = running + delta_raw
            record["delta_raw"] = delta_raw
        else:  # dictionary
            dict_index = reader.byte()
            slot = (len(dictionary) - 1) - dict_index
            if slot < 0 or slot >= len(dictionary):
                raise Malformed("dictionary index out of range")
            running = dictionary[slot]
            record["dict_index"] = dict_index

        record["value"] = running
        dictionary.append(running)
        records.append(record)

    return records


def decode(data):
    if len(data) < len(MAGIC) or data[:len(MAGIC)] != MAGIC:
        return {"error": "bad_magic"}

    if len(data) >= 12:
        version = data[11]
        if version != SUPPORTED_VERSION:
            return {"error": "unsupported_version", "version": version}

    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}

    stored_crc = int.from_bytes(data[-TRAILER_SIZE:], "little")
    if zlib.crc32(data[len(MAGIC):-TRAILER_SIZE]) & 0xFFFFFFFF != stored_crc:
        return {"error": "trailer_crc_mismatch"}

    flags = data[5]
    record_count = int.from_bytes(data[6:8], "little")
    version = data[11]
    base_value = signed(int.from_bytes(data[12:16], "little"), 32)
    body = data[HEADER_SIZE:-TRAILER_SIZE]

    try:
        records = decode_body(body, record_count, base_value)
    except Malformed:
        return {"error": "truncated_record"}

    return {
        "version": version,
        "flags": {"reserved_bit_0": bool(flags & 0x01)},
        "record_count": record_count,
        "base_value": base_value,
        "records": records,
    }


def main(argv):
    if len(argv) != 2:
        sys.stderr.write("usage: decode.py <input.cor>\n")
        return 2
    try:
        with open(argv[1], "rb") as handle:
            data = handle.read()
    except OSError as exc:
        sys.stderr.write("cannot read input: %s\n" % exc)
        return 2
    sys.stdout.write(json.dumps(decode(data), sort_keys=True))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
