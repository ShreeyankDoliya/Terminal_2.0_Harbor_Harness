#!/usr/bin/env python3
"""Reference decoder + encoder for {{FORMAT_TAG}} bundles.

Installed into /app/decode.py and /app/encode.py by solve.sh.

Dual-mode CLI dispatch:
    python3 /app/decode.py <cap>            -> writes JSON doc to stdout
    python3 /app/encode.py <doc.json> <out> -> writes bytes to <out>

Deployment invariant: stdlib-only, Python 3.12. Any dependency import here
breaks the oracle contract because the agent's environment is minimum-slim.

FORMAT INVARIANTS (this reference is the only source of truth; the
spec doc under /app/data ships with sections 4-6 REDACTED).

Header: 16 bytes little-endian
    [0:5]   magic  {{MAGIC_ASCII}}
    [5]     version {{VERSION_NUM}}
    [6]     flags: bit 0 = reserved (should be 0)
    [7:9]   record_count (u16 LE)
    [9:13]  base_value (i32 LE, signed) -- initial cumulator for delta mode
    [13:16] reserved 3 bytes (silently accepted; CRC binds them)

Records: N records, each has:
    byte 0: selector
        bits[0:2] = mode (0=raw, 1=delta, 2=dict)
        bit 2     = wide_value (1=i32, 0=i16)     -- only for raw mode
        bit 3     = long_key   (1=uvarint utf8, 0=1-byte u8)
    Key: if long_key: uvarint length + utf8 bytes; else: 1 byte (0-255)
    Payload:
        mode 0 (raw): i32 LE (or i16 LE if wide_value=0). Signed.
                      Assigns cumulator := value.
        mode 1 (delta): zigzag-varint (LSB=sign, rest=magnitude).
                        Delta added to running cumulator.
        mode 2 (dict): u8 index into dictionary of PRIOR record values
                       (indexed 0..N-1 by their appearance order).
                       Assigns cumulator := dictionary[index].

Trailer: u32 LE zlib.crc32 over all preceding bytes.

Errors (in strict precedence): bad_magic, unsupported_version,
trailer_crc_mismatch, truncated_record.
"""

# Round-trip carriage: encoder consumes 'raw_value' + 'mode' + 'wide_value'
# + 'long_key' + optional 'delta_raw' or 'dict_index' - all fields that
# decode() emits alongside the dequantized 'value'. Do NOT strip these
# "unused" fields; they are load-bearing for byte-identical round-trip.

from __future__ import annotations

import json
import struct
import sys
import zlib
from typing import Any

MAGIC = {{MAGIC_ASCII}}
VERSION = {{VERSION_NUM}}
HEADER_SIZE = 16
TRAILER_SIZE = 4

# Selector byte layout
MODE_MASK = 0x03
MODE_RAW = 0
MODE_DELTA = 1
MODE_DICT = 2
FLAG_WIDE = 0x04       # bit 2: 1 = i32, 0 = i16 (raw mode only)
FLAG_LONG_KEY = 0x08   # bit 3: 1 = uvarint+utf8, 0 = 1-byte u8

_MODE_NAMES = {MODE_RAW: "raw", MODE_DELTA: "delta", MODE_DICT: "dict"}
_MODE_IDS = {v: k for k, v in _MODE_NAMES.items()}


def _read_uvarint(buf: bytes, pos: int) -> tuple[int, int]:
    """Read unsigned varint. Returns (value, new_pos). Raises on overflow/EOF."""
    result = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise ValueError("truncated uvarint")
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if (byte & 0x80) == 0:
            return result, pos
        shift += 7
        if shift >= 70:
            raise ValueError("uvarint too large")


def _write_uvarint(value: int) -> bytes:
    """Write unsigned varint. Raises on negative input."""
    if value < 0:
        raise ValueError("uvarint cannot encode negative")
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value == 0:
            out.append(b)
            return bytes(out)
        out.append(b | 0x80)


def _zigzag_encode(v: int) -> int:
    """Zigzag: signed int -> unsigned. LSB=sign, rest=magnitude."""
    return (v << 1) ^ (v >> 63)


def _zigzag_decode(u: int) -> int:
    """Zigzag: unsigned int -> signed. Inverse of _zigzag_encode."""
    return (u >> 1) ^ -(u & 1)


def decode(data: bytes) -> dict[str, Any]:
    """Decode {{FORMAT_TAG}} bytes to a JSON-serializable dict.

    Returns {'error': '<key>'} on damaged input, in strict precedence:
    bad_magic -> unsupported_version -> trailer_crc_mismatch -> truncated_record.
    """
    if len(data) < 5 or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != VERSION:
        return {"error": "unsupported_version"}
    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}
    expected_crc = struct.unpack("<I", data[-TRAILER_SIZE:])[0]
    actual_crc = zlib.crc32(data[:-TRAILER_SIZE]) & 0xFFFFFFFF
    if actual_crc != expected_crc:
        return {"error": "trailer_crc_mismatch"}
    # Header parse
    flags_byte = data[6]
    record_count = struct.unpack("<H", data[7:9])[0]
    base_value = struct.unpack("<i", data[9:13])[0]  # signed i32
    # reserved[13:16] silently accepted; CRC binds them
    pos = HEADER_SIZE
    end = len(data) - TRAILER_SIZE
    records: list[dict[str, Any]] = []
    cumulator = base_value
    dictionary: list[int] = []  # record values in appearance order
    try:
        for _ in range(record_count):
            if pos >= end:
                return {"error": "truncated_record"}
            selector = data[pos]
            pos += 1
            mode = selector & MODE_MASK
            wide_value = bool(selector & FLAG_WIDE)
            long_key = bool(selector & FLAG_LONG_KEY)
            if mode not in _MODE_NAMES:
                return {"error": "truncated_record"}
            # Key
            if long_key:
                keylen, pos = _read_uvarint(data, pos)
                if pos + keylen > end:
                    return {"error": "truncated_record"}
                key: Any = data[pos:pos + keylen].decode("utf-8")
                pos += keylen
            else:
                if pos >= end:
                    return {"error": "truncated_record"}
                key = data[pos]  # int (0-255)
                pos += 1
            record: dict[str, Any] = {"key": key, "mode": _MODE_NAMES[mode], "long_key": long_key}
            # Payload
            if mode == MODE_RAW:
                width = 4 if wide_value else 2
                if pos + width > end:
                    return {"error": "truncated_record"}
                if wide_value:
                    value = struct.unpack("<i", data[pos:pos + 4])[0]
                else:
                    value = struct.unpack("<h", data[pos:pos + 2])[0]
                pos += width
                cumulator = value
                record["wide_value"] = wide_value
                record["raw_value"] = value
                record["value"] = value
            elif mode == MODE_DELTA:
                uval, pos = _read_uvarint(data, pos)
                delta = _zigzag_decode(uval)
                cumulator = cumulator + delta
                record["delta_raw"] = delta
                record["value"] = cumulator
            elif mode == MODE_DICT:
                if pos >= end:
                    return {"error": "truncated_record"}
                idx = data[pos]
                pos += 1
                if idx >= len(dictionary):
                    return {"error": "truncated_record"}
                cumulator = dictionary[idx]
                record["dict_index"] = idx
                record["value"] = cumulator
            dictionary.append(cumulator)
            records.append(record)
    except ValueError:
        return {"error": "truncated_record"}
    if pos != end:
        return {"error": "truncated_record"}
    return {
        "version": version_int(data[5]),
        "flags": {"reserved_bit_0": bool(flags_byte & 0x01)},
        "record_count": record_count,
        "base_value": base_value,
        "records": records,
    }


def version_int(b: int) -> int:
    """Return version byte as plain int (documented for JSON stability)."""
    return int(b)


def encode(doc: dict[str, Any]) -> bytes:
    """Encode a decoded doc back to {{FORMAT_TAG}} bytes. Byte-perfect inverse."""
    version = doc["version"]
    flags = doc.get("flags", {})
    flags_byte = 0
    if flags.get("reserved_bit_0"):
        flags_byte |= 0x01
    record_count = doc["record_count"]
    base_value = doc["base_value"]
    out = bytearray()
    out += MAGIC
    out.append(version)
    out.append(flags_byte)
    out += struct.pack("<H", record_count)
    out += struct.pack("<i", base_value)
    out += b"\x00\x00\x00"  # reserved
    for rec in doc["records"]:
        mode_name = rec["mode"]
        mode = _MODE_IDS[mode_name]
        wide_value = bool(rec.get("wide_value", False)) if mode == MODE_RAW else False
        long_key = bool(rec.get("long_key", False))
        selector = mode
        if wide_value:
            selector |= FLAG_WIDE
        if long_key:
            selector |= FLAG_LONG_KEY
        out.append(selector)
        # Key
        key = rec["key"]
        if long_key:
            if not isinstance(key, str):
                raise ValueError(f"long_key requires str key, got {type(key)}")
            kbytes = key.encode("utf-8")
            out += _write_uvarint(len(kbytes))
            out += kbytes
        else:
            if not isinstance(key, int):
                raise ValueError(f"short key requires int key, got {type(key)}")
            out.append(key)
        # Payload
        if mode == MODE_RAW:
            value = rec.get("raw_value", rec["value"])
            if wide_value:
                out += struct.pack("<i", value)
            else:
                out += struct.pack("<h", value)
        elif mode == MODE_DELTA:
            delta = rec["delta_raw"]
            out += _write_uvarint(_zigzag_encode(delta))
        elif mode == MODE_DICT:
            out.append(rec["dict_index"])
        else:
            raise ValueError(f"unknown mode: {mode_name}")
    crc = zlib.crc32(bytes(out)) & 0xFFFFFFFF
    out += struct.pack("<I", crc)
    return bytes(out)


def main(argv: list[str]) -> int:
    """Dual-mode dispatch: 2 args = decode, 3 args = encode, else usage."""
    if len(argv) == 2:
        with open(argv[1], "rb") as f:
            data = f.read()
        doc = decode(data)
        sys.stdout.write(json.dumps(doc) + "\n")
        return 0
    if len(argv) == 3:
        with open(argv[1], "r", encoding="utf-8") as f:
            doc = json.load(f)
        out_bytes = encode(doc)
        with open(argv[2], "wb") as f:
            f.write(out_bytes)
        return 0
    sys.stderr.write(f"usage: {argv[0]} <cap>  or  {argv[0]} <doc.json> <out>\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
