#!/usr/bin/env python3
"""BTRE1 container decoder.

Reads an Indexwright BTRE1 ".idx" container and prints one JSON document on
stdout, exiting 0 even for damaged captures.

Layout (all little-endian):

    header  16 bytes   magic[5] flags[1] record_count[2] version[1]
                       reserved[3] base_value[4]
    body    variable   record_count records back to back
    trailer 4 bytes    zlib.crc32 over the whole file prefix before it

Each record is a 1-byte selector (mode in bits 4,5; WIDE_VALUE bit 1;
LONG_KEY bit 0; bits 2,3,6,7 zero), a key (u8, or uvarint length + UTF-8),
and a mode-specific payload.
"""

import json
import sys
import zlib

MAGIC = b"\x49\x44\x58\x51\x52"
HEADER_SIZE = 16
TRAILER_SIZE = 4
SUPPORTED_VERSION = 5

MODE_DELTA = 0
MODE_RAW = 1
MODE_DICT = 2
MODE_NAMES = {MODE_DELTA: "delta", MODE_RAW: "raw", MODE_DICT: "dict"}

SELECTOR_RESERVED_MASK = 0b11001100  # bits 2, 3, 6, 7 must be zero
MAX_VARINT_BYTES = 10


class Malformed(Exception):
    """The header and trailer are fine but the body cannot be parsed."""


class Reader:
    def __init__(self, buf):
        self.buf = buf
        self.pos = 0

    def take(self, n):
        end = self.pos + n
        if end > len(self.buf):
            raise Malformed("truncated field")
        chunk = self.buf[self.pos:end]
        self.pos = end
        return chunk

    def u8(self):
        return self.take(1)[0]

    def uvarint(self):
        value = 0
        shift = 0
        count = 0
        while True:
            byte = self.u8()
            value |= (byte & 0x7F) << shift
            count += 1
            if not byte & 0x80:
                return value
            if count >= MAX_VARINT_BYTES:
                raise Malformed("varint too long")
            shift += 7

    def at_end(self):
        return self.pos >= len(self.buf)


def zigzag_decode(n):
    """0 -> 0, 1 -> -1, 2 -> 1, 3 -> -2 ..."""
    return (n >> 1) ^ -(n & 1)


def signed(raw, width):
    limit = 1 << (width * 8)
    return raw - limit if raw >= limit >> 1 else raw


def read_key(reader, long_key):
    if not long_key:
        return reader.u8()
    length = reader.uvarint()
    raw = reader.take(length)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Malformed("key is not valid UTF-8")


def decode_body(body, record_count, base_value):
    reader = Reader(body)
    running = base_value
    dictionary = []
    records = []

    for _ in range(record_count):
        selector = reader.u8()
        if selector & SELECTOR_RESERVED_MASK:
            raise Malformed("reserved selector bits set")
        mode = (selector >> 4) & 0b11
        if mode not in MODE_NAMES:
            raise Malformed("unknown mode selector")
        wide_value = bool(selector & 0b10)
        long_key = bool(selector & 0b1)

        key = read_key(reader, long_key)

        record = {
            "key": key,
            "mode": MODE_NAMES[mode],
            "wide_value": wide_value,
            "long_key": long_key,
        }

        if mode == MODE_RAW:
            width = 4 if wide_value else 2
            raw_value = signed(int.from_bytes(reader.take(width), "little"), width)
            payload = raw_value
            running = raw_value
            record["raw_value"] = raw_value
        elif mode == MODE_DELTA:
            delta_raw = zigzag_decode(reader.uvarint())
            payload = delta_raw
            running = running + delta_raw
            record["delta_raw"] = delta_raw
        else:
            dict_index = reader.u8()
            payload = dict_index
            if dict_index >= len(dictionary):
                raise Malformed("dictionary index out of range")
            running = dictionary[dict_index]
            record["dict_index"] = dict_index

        record["value"] = running
        records.append(record)
        dictionary.append(payload)

    if not reader.at_end():
        raise Malformed("trailing bytes after the last record")

    return records


def decode(data):
    if len(data) < len(MAGIC) or data[:len(MAGIC)] != MAGIC:
        return {"error": "bad_magic"}

    if len(data) >= 9:
        version = data[8]
        if version != SUPPORTED_VERSION:
            return {"error": "unsupported_version", "version": version}

    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}

    covered = data[:-TRAILER_SIZE]
    stored_crc = int.from_bytes(data[-TRAILER_SIZE:], "little")
    if zlib.crc32(covered) != stored_crc:
        return {"error": "trailer_crc_mismatch"}

    flags = data[5]
    record_count = int.from_bytes(data[6:8], "little")
    base_value = signed(int.from_bytes(data[12:16], "little"), 4)
    body = data[HEADER_SIZE:len(data) - TRAILER_SIZE]

    try:
        records = decode_body(body, record_count, base_value)
    except Malformed:
        return {"error": "truncated_record"}

    return {
        "version": data[8],
        "flags": {"reserved_bit_0": bool(flags & 0b1)},
        "record_count": record_count,
        "base_value": base_value,
        "records": records,
    }


def main(argv):
    if len(argv) != 2:
        sys.stderr.write("usage: decode.py <input.idx>\n")
        return 2
    with open(argv[1], "rb") as handle:
        data = handle.read()
    sys.stdout.write(json.dumps(decode(data)) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
