#!/usr/bin/env python3
"""RMNDR container decoder.

Reads a RMNDR (.tdo) container and prints one JSON object on stdout, always
exiting 0 -- damaged captures are reported as a single JSON error object.

Format (see RMNDR Container Format v1.0):

    header (16 bytes) | body (variable) | trailer (4 bytes)

    0..4    magic       ASCII "RMNDR" (52 4d 4e 44 52)
    5..8    base_value  i32 LE, initial running value
    9       version     u8, must be 2
    10..11  record_count u16 LE
    12..14  reserved    3 bytes, 0x00
    15      flags       u8, bit 0 meaningful

Each record is a 1-byte selector, a key and a payload.  The selector packs
mode in bits 3 (value 1) and 5 (value 2), WIDE_VALUE in bit 6 and LONG_KEY
in bit 1; bits 0, 2, 4 and 7 must be zero.

The trailer is zlib.crc32 over the header bytes after the magic followed by
the body, stored little-endian.
"""

import json
import sys
import zlib

MAGIC = b"\x52\x4d\x4e\x44\x52"
SUPPORTED_VERSION = 2
HEADER_SIZE = 16
TRAILER_SIZE = 4

MODE_RAW = 2
MODE_DELTA = 1
MODE_DICT = 0

MODE_NAMES = {MODE_RAW: "raw", MODE_DELTA: "delta", MODE_DICT: "dict"}

# Selector bit positions.
LONG_KEY_BIT = 1
MODE_LOW_BIT = 3   # contributes 1
MODE_HIGH_BIT = 5  # contributes 2
WIDE_VALUE_BIT = 6
RESERVED_SELECTOR_BITS = (1 << 0) | (1 << 2) | (1 << 4) | (1 << 7)


class Malformed(Exception):
    """The header and trailer were accepted but the body does not parse."""


class Cursor(object):
    """A bounded read cursor over the body region."""

    def __init__(self, data, start, end):
        self.data = data
        self.pos = start
        self.end = end

    def take(self, count):
        stop = self.pos + count
        if stop > self.end:
            raise Malformed("truncated field")
        chunk = self.data[self.pos:stop]
        self.pos = stop
        return chunk

    def byte(self):
        return self.take(1)[0]

    def remaining(self):
        return self.end - self.pos


def read_uvarint(cur):
    """Unsigned LEB128: seven payload bits per byte, high bit means continue."""
    result = 0
    shift = 0
    while True:
        byte = cur.byte()
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result
        shift += 7
        if shift > 63:
            raise Malformed("uvarint too long")


def read_sleb128(cur):
    """Signed LEB128: the final byte's sign bit extends the value."""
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
            raise Malformed("sleb128 too long")


def to_signed(value, bits):
    if value >= 1 << (bits - 1):
        value -= 1 << bits
    return value


def read_key(cur, long_key):
    if not long_key:
        return cur.byte()
    length = read_uvarint(cur)
    raw = cur.take(length)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Malformed("key is not valid UTF-8")


def read_record(cur, running, dictionary):
    """Parse one record, returning (json_object, new_running_value)."""
    selector = cur.byte()
    if selector & RESERVED_SELECTOR_BITS:
        raise Malformed("reserved selector bit set")

    mode = 0
    if selector & (1 << MODE_LOW_BIT):
        mode += 1
    if selector & (1 << MODE_HIGH_BIT):
        mode += 2
    if mode not in MODE_NAMES:
        raise Malformed("unknown mode selector")

    wide_value = bool(selector & (1 << WIDE_VALUE_BIT))
    long_key = bool(selector & (1 << LONG_KEY_BIT))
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
        value = payload
    elif mode == MODE_DELTA:
        delta = read_sleb128(cur)
        record["delta_raw"] = delta
        value = running + delta
    else:
        index = cur.byte()
        record["dict_index"] = index
        if index < 0 or index >= len(dictionary):
            raise Malformed("dictionary index out of range")
        value = dictionary[index]

    record["value"] = value
    return record, value


def decode(data):
    if data[:5] != MAGIC:
        return {"error": "bad_magic"}

    if len(data) < 10:
        return {"error": "trailer_crc_mismatch"}

    version = data[9]
    if version != SUPPORTED_VERSION:
        return {"error": "unsupported_version", "version": version}

    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}

    body_end = len(data) - TRAILER_SIZE
    stored_crc = int.from_bytes(data[body_end:], "little")
    if zlib.crc32(data[5:body_end]) & 0xFFFFFFFF != stored_crc:
        return {"error": "trailer_crc_mismatch"}

    base_value = int.from_bytes(data[5:9], "little", signed=True)
    record_count = int.from_bytes(data[10:12], "little")
    flags = data[15]

    document = {
        "version": version,
        "flags": {"reserved_bit_0": bool(flags & 0x01)},
        "record_count": record_count,
        "base_value": base_value,
        "records": [],
    }

    cur = Cursor(data, HEADER_SIZE, body_end)
    running = base_value
    dictionary = []

    try:
        for _ in range(record_count):
            record, running = read_record(cur, running, dictionary)
            # The dictionary grows by one resolved value per record, so the
            # Nth record is read against a dictionary holding N entries.
            dictionary.append(running)
            document["records"].append(record)
        if cur.remaining():
            raise Malformed("trailing bytes after final record")
    except Malformed:
        return {"error": "truncated_record"}

    return document


def main(argv):
    if len(argv) != 2:
        sys.stdout.write(json.dumps({"error": "bad_magic"}) + "\n")
        return 0
    try:
        with open(argv[1], "rb") as handle:
            data = handle.read()
    except OSError:
        sys.stdout.write(json.dumps({"error": "bad_magic"}) + "\n")
        return 0

    try:
        result = decode(data)
    except Exception:
        result = {"error": "truncated_record"}

    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
