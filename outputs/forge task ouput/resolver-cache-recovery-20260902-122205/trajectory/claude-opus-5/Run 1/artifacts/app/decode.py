#!/usr/bin/env python3
"""HEXBF container decoder.

Reads a HEXBF (`BYTEA`) envelope container and prints one JSON object on
stdout, always exiting 0 -- damaged captures are reported as a single JSON
error object using the precedence fixed by the specification:

    bad_magic > unsupported_version > trailer_crc_mismatch > truncated_record

File layout (all multi-byte integers little-endian):

    header  16 bytes   magic[5] base_value:i32 version:u8 reserved[3]
                       record_count:u16 flags:u8
    body    variable   `record_count` records back to back
    trailer 4 bytes    u32 LE zlib.crc32 over the whole prefix before it
"""

import json
import struct
import sys
import zlib

MAGIC = b"\x42\x59\x54\x45\x41"  # "BYTEA"
HEADER_SIZE = 16
TRAILER_SIZE = 4
SUPPORTED_VERSION = 1

# Selector byte layout: mode number is carried by bits 3 (value 1) and 7
# (value 2); bit 1 is WIDE_VALUE, bit 0 is LONG_KEY; bits 2, 4, 5, 6 must be 0.
MODE_BIT_LOW = 3
MODE_BIT_HIGH = 7
WIDE_BIT = 1
LONG_KEY_BIT = 0
SELECTOR_MUST_BE_ZERO = (1 << 2) | (1 << 4) | (1 << 5) | (1 << 6)

MODE_RAW = 0
MODE_DELTA = 1
MODE_DICT = 2
# Mode identifiers as given by the generated selector layout: raw/delta/dict.
MODE_NAMES = {MODE_RAW: "raw", MODE_DELTA: "delta", MODE_DICT: "dict"}


class TruncatedRecord(Exception):
    """Raised for any body-level parse failure (reported as truncated_record)."""


class _Reader:
    """Sequential cursor over the body bytes."""

    def __init__(self, buf):
        self.buf = buf
        self.pos = 0

    def take(self, n):
        end = self.pos + n
        if n < 0 or end > len(self.buf):
            raise TruncatedRecord()
        chunk = self.buf[self.pos:end]
        self.pos = end
        return chunk

    def u8(self):
        return self.take(1)[0]


def read_uvarint(reader):
    """Unsigned LEB128: seven payload bits per byte, high bit = continuation."""
    result = 0
    shift = 0
    while True:
        byte = reader.u8()
        result |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return result
        if shift > 63:
            raise TruncatedRecord()


def read_sleb128(reader):
    """Signed LEB128: sign-extended from the sign bit of the final byte."""
    result = 0
    shift = 0
    while True:
        byte = reader.u8()
        result |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            if byte & 0x40:
                result -= 1 << shift
            return result
        if shift > 70:
            raise TruncatedRecord()


def read_key(reader, long_key):
    if long_key:
        length = read_uvarint(reader)
        raw = reader.take(length)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            raise TruncatedRecord()
    return reader.u8()


def parse_records(body, record_count, base_value):
    """Resolve the body left to right against the running value + dictionary."""
    reader = _Reader(body)
    running = base_value
    dictionary = []
    records = []

    for _ in range(record_count):
        selector = reader.u8()
        if selector & SELECTOR_MUST_BE_ZERO:
            raise TruncatedRecord()
        mode = ((selector >> MODE_BIT_LOW) & 1) | (((selector >> MODE_BIT_HIGH) & 1) << 1)
        wide_value = bool((selector >> WIDE_BIT) & 1)
        long_key = bool((selector >> LONG_KEY_BIT) & 1)
        if mode not in MODE_NAMES:
            raise TruncatedRecord()

        key = read_key(reader, long_key)

        record = {
            "key": key,
            "mode": MODE_NAMES[mode],
            "wide_value": wide_value,
            "long_key": long_key,
        }

        if mode == MODE_RAW:
            if wide_value:
                raw_value = struct.unpack("<i", reader.take(4))[0]
            else:
                raw_value = struct.unpack("<h", reader.take(2))[0]
            record["raw_value"] = raw_value
            value = raw_value
        elif mode == MODE_DELTA:
            delta_raw = read_sleb128(reader)
            record["delta_raw"] = delta_raw
            value = running + delta_raw
        else:  # MODE_DICT
            dict_index = reader.u8()
            record["dict_index"] = dict_index
            if dict_index >= len(dictionary):
                raise TruncatedRecord()
            value = dictionary[dict_index]

        record["value"] = value
        records.append(record)

        # State update: the resolved value becomes the running value and is
        # appended to the dictionary, so record N sees exactly N entries.
        running = value
        dictionary.append(value)

    # The body holds exactly `record_count` records back to back; anything left
    # over means the body does not parse as the header describes it.
    if reader.pos != len(body):
        raise TruncatedRecord()

    return records


def decode(data):
    if len(data) < len(MAGIC) or data[:len(MAGIC)] != MAGIC:
        return {"error": "bad_magic"}

    if len(data) > 9:
        version = data[9]
        if version != SUPPORTED_VERSION:
            return {"error": "unsupported_version", "version": version}

    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}

    covered = data[:-TRAILER_SIZE]
    stored_crc = int.from_bytes(data[-TRAILER_SIZE:], "little")
    if zlib.crc32(covered) != stored_crc:
        return {"error": "trailer_crc_mismatch"}

    base_value = struct.unpack("<i", data[5:9])[0]
    version = data[9]
    record_count = int.from_bytes(data[13:15], "little")
    flags = data[15]
    body = data[HEADER_SIZE:-TRAILER_SIZE]

    try:
        records = parse_records(body, record_count, base_value)
    except TruncatedRecord:
        return {"error": "truncated_record"}

    return {
        "version": version,
        "flags": {"reserved_bit_0": bool(flags & 1)},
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
        result = decode(data)
    except Exception:
        result = {"error": "truncated_record"}
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
