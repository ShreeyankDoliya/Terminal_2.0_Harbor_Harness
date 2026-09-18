#!/usr/bin/env python3
"""Decoder for the NONCE ciphered record container (v1.0 spec, version byte 5).

Usage:  python3 decode.py <input.vlt>

Prints exactly one JSON object to stdout and exits 0, including for damaged
captures (which are reported as a single JSON error object).
"""

import json
import sys
import zlib

MAGIC = b"\x53\x45\x41\x4c\x42"
VERSION = 5
HEADER_SIZE = 16
TRAILER_SIZE = 4

# Selector byte layout (see spec 3).
MODE_BIT_LOW = 3          # contributes 1
MODE_BIT_HIGH = 5         # contributes 2
LONG_KEY_BIT = 1
WIDE_VALUE_BIT = 7
MODE_MASK = (1 << MODE_BIT_LOW) | (1 << MODE_BIT_HIGH)
FLAG_MASK = (1 << LONG_KEY_BIT) | (1 << WIDE_VALUE_BIT)
MUST_BE_ZERO_MASK = 0xFF & ~(MODE_MASK | FLAG_MASK)   # bits 0, 2, 4, 6

MODE_DELTA = 0
MODE_DICT = 1
MODE_RAW = 2
MODE_NAMES = {MODE_DELTA: "delta", MODE_DICT: "dict", MODE_RAW: "raw"}


class Malformed(Exception):
    """Body cannot be parsed -> truncated_record."""


class Cursor:
    """Byte reader over the record body."""

    __slots__ = ("buf", "pos", "end")

    def __init__(self, buf, pos, end):
        self.buf = buf
        self.pos = pos
        self.end = end

    def take(self, n):
        if n < 0 or self.pos + n > self.end:
            raise Malformed("out of body")
        chunk = self.buf[self.pos:self.pos + n]
        self.pos += n
        return chunk

    def u8(self):
        return self.take(1)[0]

    def uvarint(self):
        """Unsigned LEB128: seven payload bits per byte, high bit = continue."""
        result = 0
        shift = 0
        while True:
            byte = self.u8()
            result |= (byte & 0x7F) << shift
            if not (byte & 0x80):
                return result
            shift += 7
            if shift > 63:
                raise Malformed("uvarint too long")

    def sleb128(self):
        """Signed LEB128: sign-extended from the final byte."""
        result = 0
        shift = 0
        while True:
            byte = self.u8()
            result |= (byte & 0x7F) << shift
            shift += 7
            if not (byte & 0x80):
                if byte & 0x40:
                    result -= 1 << shift
                return result
            if shift > 70:
                raise Malformed("sleb128 too long")


def to_signed(value, bits):
    limit = 1 << bits
    value &= limit - 1
    return value - limit if value & (limit >> 1) else value


def read_key(cur, long_key):
    if not long_key:
        return cur.u8()
    length = cur.uvarint()
    raw = cur.take(length)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Malformed("key is not valid UTF-8")


def parse_records(data, record_count, base_value):
    cur = Cursor(data, HEADER_SIZE, len(data) - TRAILER_SIZE)
    running = base_value
    dictionary = []
    records = []

    for _ in range(record_count):
        selector = cur.u8()
        if selector & MUST_BE_ZERO_MASK:
            raise Malformed("reserved selector bit set")
        mode = 0
        if selector & (1 << MODE_BIT_LOW):
            mode += 1
        if selector & (1 << MODE_BIT_HIGH):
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
            if wide_value:
                payload = to_signed(int.from_bytes(cur.take(4), "little"), 32)
            else:
                payload = to_signed(int.from_bytes(cur.take(2), "little"), 16)
            running = payload
            record["raw_value"] = payload
        elif mode == MODE_DELTA:
            payload = cur.sleb128()
            running = running + payload
            record["delta_raw"] = payload
        else:  # dictionary
            payload = cur.u8()
            index = (len(dictionary) - 1) - payload
            if index < 0 or index >= len(dictionary):
                raise Malformed("dictionary index out of range")
            running = dictionary[index]
            record["dict_index"] = payload

        record["value"] = running
        # The pre-resolution payload joins the dictionary after resolution.
        dictionary.append(payload)
        records.append(record)

    if cur.pos != cur.end:
        raise Malformed("trailing bytes in body")
    return records


def decode(data):
    if len(data) < len(MAGIC) or data[:len(MAGIC)] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 7:
        return {"error": "trailer_crc_mismatch"}
    version = data[6]
    if version != VERSION:
        return {"error": "unsupported_version", "version": version}
    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}

    stored_crc = int.from_bytes(data[-TRAILER_SIZE:], "little")
    actual_crc = zlib.crc32(data[len(MAGIC):len(data) - TRAILER_SIZE]) & 0xFFFFFFFF
    if stored_crc != actual_crc:
        return {"error": "trailer_crc_mismatch"}

    flags = data[5]
    record_count = int.from_bytes(data[7:9], "little")
    base_value = to_signed(int.from_bytes(data[9:13], "little"), 32)

    try:
        records = parse_records(data, record_count, base_value)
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
        sys.stdout.write(json.dumps({"error": "bad_magic"}) + "\n")
        return 0
    try:
        with open(argv[1], "rb") as handle:
            data = handle.read()
    except OSError:
        sys.stdout.write(json.dumps({"error": "bad_magic"}) + "\n")
        return 0
    sys.stdout.write(json.dumps(decode(data)) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
