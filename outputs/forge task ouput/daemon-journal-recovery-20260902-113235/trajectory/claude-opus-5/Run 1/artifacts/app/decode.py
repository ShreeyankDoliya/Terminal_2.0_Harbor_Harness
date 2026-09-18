#!/usr/bin/env python3
"""LOGRC container decoder.

Reads a LOGRC ``.mtab`` capture and prints one JSON object on stdout.
Damaged captures are reported as a single JSON error object; the process
always exits 0.

Format summary (LOGRC Container Format v1.0):

  header  16 bytes: magic "LOGRC" (5) | flags u8 | base_value i32 LE |
                    reserved 3 bytes | version u8 (== 2) | record_count u16 LE
  body    record_count records back to back
  trailer u32 LE zlib.crc32 over the whole file prefix before the trailer

  record  selector u8 | key | payload
          selector bits: mode number in bits 5 (value 1) and 7 (value 2),
          WIDE_VALUE in bit 6, LONG_KEY in bit 3, bits 0,1,2,4 must be zero.
          modes: 0 = delta, 1 = dictionary, 2 = raw.
"""

import json
import sys
import zlib

MAGIC = b"LOGRC"
HEADER_SIZE = 16
TRAILER_SIZE = 4
SUPPORTED_VERSION = 2

MODE_BIT_LOW = 5          # contributes 1 to the mode number
MODE_BIT_HIGH = 7         # contributes 2 to the mode number
WIDE_VALUE_BIT = 6
LONG_KEY_BIT = 3
SELECTOR_MUST_BE_ZERO = (1 << 0) | (1 << 1) | (1 << 2) | (1 << 4)

MODE_DELTA = 0
MODE_DICT = 1
MODE_RAW = 2
# Generated mode identifiers (decoder appendix): delta = 0, dict = 1, raw = 2.
MODE_NAMES = {MODE_DELTA: "delta", MODE_DICT: "dict", MODE_RAW: "raw"}

MAX_VARINT_BYTES = 10


class Truncated(Exception):
    """Raised for any malformed or truncated body data."""


class Reader(object):
    """Cursor over the body bytes."""

    def __init__(self, buf, pos, end):
        self.buf = buf
        self.pos = pos
        self.end = end

    def take(self, n):
        if n < 0 or self.pos + n > self.end:
            raise Truncated()
        chunk = self.buf[self.pos:self.pos + n]
        self.pos += n
        return chunk

    def u8(self):
        return self.take(1)[0]

    def uvarint(self):
        """Unsigned LEB128: 7 bits per byte, low group first, high bit = more."""
        result = 0
        shift = 0
        count = 0
        while True:
            byte = self.u8()
            result |= (byte & 0x7F) << shift
            count += 1
            if not byte & 0x80:
                return result
            if count >= MAX_VARINT_BYTES:
                raise Truncated()
            shift += 7


def zigzag_decode(u):
    """0 -> 0, 1 -> -1, 2 -> 1, 3 -> -2 ..."""
    return (u >> 1) ^ -(u & 1)


def signed(value, bits):
    if value >= 1 << (bits - 1):
        value -= 1 << bits
    return value


def read_key(reader, long_key):
    if long_key:
        length = reader.uvarint()
        raw = reader.take(length)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            raise Truncated()
    return reader.u8()


def parse_body(data, record_count, base_value):
    reader = Reader(data, HEADER_SIZE, len(data) - TRAILER_SIZE)
    running = base_value
    dictionary = []
    records = []

    for _ in range(record_count):
        selector = reader.u8()
        if selector & SELECTOR_MUST_BE_ZERO:
            raise Truncated()
        mode = 0
        if selector & (1 << MODE_BIT_LOW):
            mode += 1
        if selector & (1 << MODE_BIT_HIGH):
            mode += 2
        if mode not in MODE_NAMES:
            raise Truncated()
        wide_value = bool(selector & (1 << WIDE_VALUE_BIT))
        long_key = bool(selector & (1 << LONG_KEY_BIT))

        key = read_key(reader, long_key)

        record = {
            "key": key,
            "mode": MODE_NAMES[mode],
            "wide_value": wide_value,
            "long_key": long_key,
        }

        if mode == MODE_RAW:
            width = 4 if wide_value else 2
            payload = int.from_bytes(reader.take(width), "little", signed=True)
            running = payload
            record["raw_value"] = payload
            stored = payload
        elif mode == MODE_DELTA:
            delta = zigzag_decode(reader.uvarint())
            running = running + delta
            record["delta_raw"] = delta
            stored = delta
        else:  # dictionary
            index = reader.u8()
            if index >= len(dictionary):
                raise Truncated()
            running = dictionary[index]
            record["dict_index"] = index
            stored = index

        record["value"] = running
        records.append(record)
        # The pre-resolution payload joins the dictionary after the record
        # resolves, so record N is read against exactly N entries.
        dictionary.append(stored)

    if reader.pos != reader.end:
        raise Truncated()

    return records


def decode(data):
    if len(data) < len(MAGIC) or data[:len(MAGIC)] != MAGIC:
        return {"error": "bad_magic"}

    if len(data) >= 14:
        version = data[13]
        if version != SUPPORTED_VERSION:
            return {"error": "unsupported_version", "version": version}

    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}

    stored_crc = int.from_bytes(data[-TRAILER_SIZE:], "little")
    if zlib.crc32(data[:-TRAILER_SIZE]) & 0xFFFFFFFF != stored_crc:
        return {"error": "trailer_crc_mismatch"}

    flags = data[5]
    base_value = int.from_bytes(data[6:10], "little", signed=True)
    record_count = int.from_bytes(data[14:16], "little")

    try:
        records = parse_body(data, record_count, base_value)
    except Truncated:
        return {"error": "truncated_record"}

    return {
        "version": data[13],
        "flags": {"reserved_bit_0": bool(flags & 0x01)},
        "record_count": record_count,
        "base_value": base_value,
        "records": records,
    }


def main(argv):
    if len(argv) != 2:
        sys.stdout.write(json.dumps({"error": "truncated_record"}) + "\n")
        return 0
    try:
        with open(argv[1], "rb") as handle:
            data = handle.read()
    except OSError:
        sys.stdout.write(json.dumps({"error": "truncated_record"}) + "\n")
        return 0

    try:
        document = decode(data)
    except Exception:
        document = {"error": "truncated_record"}

    sys.stdout.write(json.dumps(document, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
