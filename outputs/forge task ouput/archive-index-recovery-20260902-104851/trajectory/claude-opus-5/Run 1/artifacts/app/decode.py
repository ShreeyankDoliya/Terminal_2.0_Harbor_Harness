#!/usr/bin/env python3
"""FIDX1 container decoder.

Reads a FIDX1 (`CATLG`) capture and prints a single JSON document on stdout.

Layout (all multi-byte integers little-endian):

    header (16 bytes) | body (record_count records) | trailer (u32 LE crc32)

Header:
    0..4   magic         ASCII 43 41 54 4c 47
    5..8   base_value    i32 LE
    9      flags         bit 0 meaningful, bits 1..7 reserved
    10     version       must be 5
    11..13 reserved      three zero bytes
    14..15 record_count  u16 LE

Record selector byte:
    bits 2 and 6  mode number (bit 2 -> 1, bit 6 -> 2): 0 raw, 1 delta, 2 dict
    bit 7         WIDE_VALUE (raw payload is i32 when set, i16 when clear)
    bit 3         LONG_KEY (uvarint-length UTF-8 key when set, one u8 when clear)
    bits 0,1,4,5  must be zero

The trailer is zlib.crc32 over the whole file prefix that precedes it.
"""

import json
import sys
import zlib

MAGIC = b"\x43\x41\x54\x4c\x47"
SUPPORTED_VERSION = 5
HEADER_SIZE = 16
TRAILER_SIZE = 4

MODE_BIT_LOW = 2      # contributes 1
MODE_BIT_HIGH = 6     # contributes 2
WIDE_BIT = 7
LONG_KEY_BIT = 3
SELECTOR_RESERVED_MASK = (1 << 0) | (1 << 1) | (1 << 4) | (1 << 5)

MODE_RAW = 0
MODE_DELTA = 1
MODE_DICT = 2
MODE_NAMES = {MODE_RAW: "raw", MODE_DELTA: "delta", MODE_DICT: "dict"}


class Damaged(Exception):
    """Body cannot be parsed after an accepted header and trailer."""

    def __init__(self, name="truncated_record"):
        super().__init__(name)
        self.name = name


class Cursor:
    """Bounded reader over the body region."""

    __slots__ = ("data", "pos", "end")

    def __init__(self, data, pos, end):
        self.data = data
        self.pos = pos
        self.end = end

    def remaining(self):
        return self.end - self.pos

    def byte(self):
        if self.pos >= self.end:
            raise Damaged()
        value = self.data[self.pos]
        self.pos += 1
        return value

    def take(self, count):
        if count < 0 or self.end - self.pos < count:
            raise Damaged()
        chunk = self.data[self.pos:self.pos + count]
        self.pos += count
        return chunk


def read_uvarint(cur):
    """Unsigned LEB128: seven payload bits per byte, high bit continues."""
    result = 0
    shift = 0
    while True:
        byte = cur.byte()
        result |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return result
        if shift > 70:
            raise Damaged()


def read_sleb128(cur):
    """Signed LEB128: sign-extended from the sign bit of the final byte."""
    result = 0
    shift = 0
    while True:
        byte = cur.byte()
        result |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            if byte & 0x40:
                result -= 1 << shift
            return result
        if shift > 70:
            raise Damaged()


def signed(value, bits):
    limit = 1 << (bits - 1)
    return value - (1 << bits) if value >= limit else value


def read_key(cur, long_key):
    if not long_key:
        return cur.byte()
    length = read_uvarint(cur)
    raw = cur.take(length)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Damaged()


def parse_records(cur, count, base_value):
    """Resolve records left to right against the running value and dictionary."""
    records = []
    running = base_value
    dictionary = []

    for _ in range(count):
        selector = cur.byte()
        if selector & SELECTOR_RESERVED_MASK:
            raise Damaged()
        mode = ((selector >> MODE_BIT_LOW) & 1) | (((selector >> MODE_BIT_HIGH) & 1) << 1)
        if mode not in MODE_NAMES:
            raise Damaged()
        wide_value = bool((selector >> WIDE_BIT) & 1)
        long_key = bool((selector >> LONG_KEY_BIT) & 1)

        key = read_key(cur, long_key)

        record = {
            "key": key,
            "mode": MODE_NAMES[mode],
            "wide_value": wide_value,
            "long_key": long_key,
        }

        if mode == MODE_RAW:
            width = 4 if wide_value else 2
            payload = int.from_bytes(cur.take(width), "little", signed=True)
            record["raw_value"] = payload
            running = payload
        elif mode == MODE_DELTA:
            payload = read_sleb128(cur)
            record["delta_raw"] = payload
            running = running + payload
        else:
            payload = cur.byte()
            record["dict_index"] = payload
            if payload >= len(dictionary):
                raise Damaged()
            running = dictionary[payload]

        record["value"] = running
        records.append(record)
        dictionary.append(payload)

    if cur.remaining():
        raise Damaged()
    return records


def decode(data):
    if len(data) < len(MAGIC) or data[:len(MAGIC)] != MAGIC:
        return {"error": "bad_magic"}

    if len(data) > 10:
        version = data[10]
        if version != SUPPORTED_VERSION:
            return {"error": "unsupported_version", "version": version}
    else:
        return {"error": "trailer_crc_mismatch"}

    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}

    stored = int.from_bytes(data[-TRAILER_SIZE:], "little")
    if zlib.crc32(data[:-TRAILER_SIZE]) & 0xFFFFFFFF != stored:
        return {"error": "trailer_crc_mismatch"}

    base_value = int.from_bytes(data[5:9], "little", signed=True)
    flags = data[9]
    record_count = int.from_bytes(data[14:16], "little")

    cur = Cursor(data, HEADER_SIZE, len(data) - TRAILER_SIZE)
    try:
        records = parse_records(cur, record_count, base_value)
    except Damaged as exc:
        return {"error": exc.name}

    return {
        "version": SUPPORTED_VERSION,
        "flags": {"reserved_bit_0": bool(flags & 1)},
        "record_count": record_count,
        "base_value": base_value,
        "records": records,
    }


def main(argv):
    if len(argv) != 2:
        sys.stderr.write("usage: decode.py <input.mft>\n")
        return 2
    try:
        with open(argv[1], "rb") as handle:
            data = handle.read()
    except OSError as exc:
        sys.stderr.write("cannot read %s: %s\n" % (argv[1], exc))
        return 2
    sys.stdout.write(json.dumps(decode(data), sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
