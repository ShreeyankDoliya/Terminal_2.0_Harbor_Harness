#!/usr/bin/env python3
"""Reference decoder and encoder for the generated COREZ grammar."""

from __future__ import annotations

import json
import hashlib
import struct
import sys
import zlib
from dataclasses import dataclass
from typing import Any

MAGIC = b"TRACE"
VERSION = 4
TRAILER_SIZE = 4


@dataclass(frozen=True)
class Grammar:
    selector: dict[str, Any]
    header_order: list[str]
    delta_encoding: str
    dict_source: str
    dict_direction: str
    crc_coverage: str


GRAMMAR = Grammar(**{'selector': {'mode_bits': [2, 5], 'wide_bit': 7, 'long_key_bit': 1, 'mode_ids': {'raw': 2, 'delta': 0, 'dict': 1}}, 'header_order': ['flags', 'record_count', 'reserved', 'version', 'base_value'], 'delta_encoding': 'zigzag_uvarint', 'dict_source': 'resolved_values', 'dict_direction': 'backward', 'crc_coverage': 'header_records'})
MODE_RAW = GRAMMAR.selector["mode_ids"]["raw"]
MODE_DELTA = GRAMMAR.selector["mode_ids"]["delta"]
MODE_DICT = GRAMMAR.selector["mode_ids"]["dict"]
MODE_NAMES = {MODE_RAW: "raw", MODE_DELTA: "delta", MODE_DICT: "dict"}
MODE_IDS = {name: ident for ident, name in MODE_NAMES.items()}


def _read_uvarint(buf: bytes, pos: int) -> tuple[int, int]:
    value = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise ValueError("truncated uvarint")
        byte = buf[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if byte & 0x80 == 0:
            return value, pos
        shift += 7
        if shift > 70:
            raise ValueError("uvarint too long")


def _write_uvarint(value: int) -> bytes:
    if value < 0:
        raise ValueError("uvarint requires a non-negative integer")
    out = bytearray()
    while value >= 0x80:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _read_sleb128(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise ValueError("truncated sleb128")
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        shift += 7
        if byte & 0x80 == 0:
            if byte & 0x40:
                result |= -(1 << shift)
            return result, pos
        if shift > 70:
            raise ValueError("sleb128 too long")


def _write_sleb128(value: int) -> bytes:
    out = bytearray()
    more = True
    while more:
        byte = value & 0x7F
        value >>= 7
        sign_set = bool(byte & 0x40)
        if (value == 0 and not sign_set) or (value == -1 and sign_set):
            more = False
        else:
            byte |= 0x80
        out.append(byte & 0xFF)
    return bytes(out)


def _zigzag_encode(value: int) -> int:
    return (value << 1) ^ (value >> 63) if value >= 0 else ((-value) << 1) - 1


def _zigzag_decode(value: int) -> int:
    return (value >> 1) ^ -(value & 1)


def _read_delta(buf: bytes, pos: int) -> tuple[int, int]:
    if GRAMMAR.delta_encoding == "zigzag_uvarint":
        value, pos = _read_uvarint(buf, pos)
        return _zigzag_decode(value), pos
    if GRAMMAR.delta_encoding == "signed_leb128":
        return _read_sleb128(buf, pos)
    raise ValueError("unknown delta encoding")


def _write_delta(value: int) -> bytes:
    if GRAMMAR.delta_encoding == "zigzag_uvarint":
        return _write_uvarint(_zigzag_encode(value))
    if GRAMMAR.delta_encoding == "signed_leb128":
        return _write_sleb128(value)
    raise ValueError("unknown delta encoding")


def _selector_to_mode(selector: int) -> int:
    low, high = GRAMMAR.selector["mode_bits"]
    return ((selector >> low) & 1) | (((selector >> high) & 1) << 1)


def _mode_to_selector(mode: int) -> int:
    low, high = GRAMMAR.selector["mode_bits"]
    return ((mode & 1) << low) | (((mode >> 1) & 1) << high)


def _flag(name: str) -> int:
    return 1 << int(GRAMMAR.selector[name])


def _header_offsets() -> dict[str, int]:
    widths = {"version": 1, "flags": 1, "record_count": 2, "base_value": 4, "reserved": 3}
    pos = len(MAGIC)
    offsets: dict[str, int] = {}
    for field in GRAMMAR.header_order:
        offsets[field] = pos
        pos += widths[field]
    return offsets


HEADER_OFFSETS = _header_offsets()
HEADER_SIZE = len(MAGIC) + 11


def _build_header(version: int, flags: int, count: int, base: int) -> bytes:
    parts = {
        "version": struct.pack("<B", version),
        "flags": struct.pack("<B", flags),
        "record_count": struct.pack("<H", count),
        "base_value": struct.pack("<i", base),
        "reserved": b"\x00\x00\x00",
    }
    return MAGIC + b"".join(parts[field] for field in GRAMMAR.header_order)


def _crc_payload(prefix: bytes) -> bytes:
    if GRAMMAR.crc_coverage == "prefix":
        return prefix
    if GRAMMAR.crc_coverage == "header_records":
        return prefix[len(MAGIC):]
    raise ValueError("unknown crc coverage")


def _actual_dict_index(payload_index: int, length: int) -> int:
    if GRAMMAR.dict_direction == "forward":
        return payload_index
    if GRAMMAR.dict_direction == "backward":
        return length - 1 - payload_index
    raise ValueError("unknown dictionary direction")


def _source_value(record: dict[str, Any], resolved: int) -> int:
    if GRAMMAR.dict_source == "resolved_values":
        return resolved
    if GRAMMAR.dict_source == "payload_values":
        if record["mode"] == "raw":
            return int(record["raw_value"])
        if record["mode"] == "delta":
            return int(record["delta_raw"])
        return int(record["dict_index"])
    raise ValueError("unknown dictionary source")


def decode(data: bytes) -> dict[str, Any]:
    if len(data) < len(MAGIC) or data[:len(MAGIC)] != MAGIC:
        return {"error": "bad_magic"}
    version = data[HEADER_OFFSETS["version"]] if len(data) > HEADER_OFFSETS["version"] else -1
    if version != VERSION:
        return {"error": "unsupported_version", "version": version}
    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}
    expected_crc = struct.unpack("<I", data[-TRAILER_SIZE:])[0]
    if zlib.crc32(_crc_payload(data[:-TRAILER_SIZE])) & 0xFFFFFFFF != expected_crc:
        return {"error": "trailer_crc_mismatch"}

    try:
        flags = data[HEADER_OFFSETS["flags"]]
        count = struct.unpack_from("<H", data, HEADER_OFFSETS["record_count"])[0]
        base = struct.unpack_from("<i", data, HEADER_OFFSETS["base_value"])[0]
        pos = HEADER_SIZE
        end = len(data) - TRAILER_SIZE
        records: list[dict[str, Any]] = []
        dictionary: list[int] = []
        running = base
        for _ in range(count):
            if pos >= end:
                raise ValueError("truncated record")
            selector = data[pos]
            pos += 1
            mode_id = _selector_to_mode(selector)
            if mode_id not in MODE_NAMES:
                raise ValueError("unknown mode")
            mode = MODE_NAMES[mode_id]
            wide = bool(selector & _flag("wide_bit"))
            long_key = bool(selector & _flag("long_key_bit"))
            if long_key:
                key_size, pos = _read_uvarint(data, pos)
                if pos + key_size > end:
                    raise ValueError("truncated key")
                key: Any = data[pos:pos + key_size].decode("utf-8")
                pos += key_size
            else:
                if pos >= end:
                    raise ValueError("truncated key")
                key = data[pos]
                pos += 1
            record: dict[str, Any] = {"key": key, "mode": mode, "long_key": long_key}
            if mode == "raw":
                width = 4 if wide else 2
                if pos + width > end:
                    raise ValueError("truncated raw value")
                running = struct.unpack_from("<i" if wide else "<h", data, pos)[0]
                pos += width
                record.update(wide_value=wide, raw_value=running, value=running)
            elif mode == "delta":
                delta, pos = _read_delta(data, pos)
                running += delta
                record.update(delta_raw=delta, value=running)
            else:
                if pos >= end:
                    raise ValueError("truncated dictionary index")
                payload_index = data[pos]
                pos += 1
                actual_index = _actual_dict_index(payload_index, len(dictionary))
                if actual_index < 0 or actual_index >= len(dictionary):
                    raise ValueError("dictionary index out of range")
                running = dictionary[actual_index]
                record.update(dict_index=payload_index, value=running)
            dictionary.append(_source_value(record, running))
            records.append(record)
        if pos != end:
            raise ValueError("trailing record bytes")
    except (UnicodeDecodeError, ValueError, struct.error):
        return {"error": "truncated_record"}

    return {
        "version": version,
        "flags": {"reserved_bit_0": bool(flags & 1)},
        "record_count": count,
        "base_value": base,
        "records": records,
    }


def encode(doc: dict[str, Any]) -> bytes:
    records = doc["records"]
    if doc["record_count"] != len(records):
        raise ValueError("record_count mismatch")
    flags = 1 if doc.get("flags", {}).get("reserved_bit_0") else 0
    out = bytearray(_build_header(doc["version"], flags, len(records), doc["base_value"]))
    for record in records:
        mode = MODE_IDS[record["mode"]]
        selector = _mode_to_selector(mode)
        if record["mode"] == "raw" and record.get("wide_value"):
            selector |= _flag("wide_bit")
        if record.get("long_key"):
            selector |= _flag("long_key_bit")
        out.append(selector)
        if record.get("long_key"):
            encoded_key = record["key"].encode("utf-8")
            out += _write_uvarint(len(encoded_key)) + encoded_key
        else:
            out.append(record["key"])
        if record["mode"] == "raw":
            out += struct.pack("<i" if record.get("wide_value") else "<h", record["raw_value"])
        elif record["mode"] == "delta":
            out += _write_delta(record["delta_raw"])
        else:
            out.append(record["dict_index"])
    prefix = bytes(out)
    out += struct.pack("<I", zlib.crc32(_crc_payload(prefix)) & 0xFFFFFFFF)
    return bytes(out)


def _visible_payload_index(actual_index: int, length: int) -> int:
    if GRAMMAR.dict_direction == "forward":
        return actual_index
    if GRAMMAR.dict_direction == "backward":
        return length - 1 - actual_index
    raise ValueError("unknown dictionary direction")


def visible_examples() -> list[dict[str, Any]]:
    """Small illustrative examples used only for /app/out report artifacts."""
    dict_payload = _visible_payload_index(0, 2)
    return [
        {
            "name": "raw_pair",
            "document": {
                "version": VERSION,
                "flags": {"reserved_bit_0": False},
                "record_count": 2,
                "base_value": 0,
                "records": [
                    {"key": 1, "mode": "raw", "wide_value": True, "long_key": False, "raw_value": 42, "value": 42},
                    {"key": 2, "mode": "raw", "wide_value": False, "long_key": False, "raw_value": -3, "value": -3},
                ],
            },
        },
        {
            "name": "delta_walk",
            "document": {
                "version": VERSION,
                "flags": {"reserved_bit_0": False},
                "record_count": 3,
                "base_value": 100,
                "records": [
                    {"key": "sensor.temp.00", "mode": "raw", "wide_value": True, "long_key": True, "raw_value": 95, "value": 95},
                    {"key": 7, "mode": "delta", "long_key": False, "delta_raw": -7, "value": 88},
                    {"key": 8, "mode": "delta", "long_key": False, "delta_raw": 130, "value": 218},
                ],
            },
        },
        {
            "name": "dictionary_lookup",
            "document": {
                "version": VERSION,
                "flags": {"reserved_bit_0": False},
                "record_count": 3,
                "base_value": 0,
                "records": [
                    {"key": 10, "mode": "raw", "wide_value": False, "long_key": False, "raw_value": 11, "value": 11},
                    {"key": 11, "mode": "raw", "wide_value": False, "long_key": False, "raw_value": 22, "value": 22},
                    {"key": "state.mode.02", "mode": "dict", "long_key": True, "dict_index": dict_payload, "value": 11},
                ],
            },
        },
    ]


def report_artifacts() -> dict[str, Any]:
    examples = []
    mode_counts = {"raw": 0, "delta": 0, "dict": 0}
    roundtrips = []
    for item in visible_examples():
        payload = encode(item["document"])
        decoded = decode(payload)
        for record in decoded.get("records", []):
            mode = record.get("mode")
            if mode in mode_counts:
                mode_counts[mode] += 1
        examples.append({
            "name": item["name"],
            "hex": payload.hex(),
            "decoded": decoded,
        })
        rebuilt = encode(decoded)
        roundtrips.append({
            "name": item["name"],
            "input_sha256": hashlib.sha256(payload).hexdigest(),
            "rebuilt_sha256": hashlib.sha256(rebuilt).hexdigest(),
            "byte_length": len(payload),
            "roundtrip_equal": rebuilt == payload,
        })

    clean = encode(visible_examples()[0]["document"])
    bad_magic = bytearray(clean)
    bad_magic[0] ^= 0xFF
    bad_version = bytearray(clean)
    bad_version[HEADER_OFFSETS["version"]] = 9
    bad_crc = bytearray(clean)
    bad_crc[-1] ^= 0xFF
    triple = bytearray(clean)
    triple[0] ^= 0xFF
    triple[HEADER_OFFSETS["version"]] = 9
    triple[-1] ^= 0xFF

    return {
        "decoded_examples": examples,
        "format_report": {
            "format_tag": "COREZ",
            "magic_hex": MAGIC.hex(),
            "version": VERSION,
            "header_size": HEADER_SIZE,
            "trailer_size": TRAILER_SIZE,
            "header_order": GRAMMAR.header_order,
            "selector": GRAMMAR.selector,
            "delta_encoding": GRAMMAR.delta_encoding,
            "dict_source": GRAMMAR.dict_source,
            "dict_direction": GRAMMAR.dict_direction,
            "crc_coverage": GRAMMAR.crc_coverage,
            "visible_example_count": len(examples),
            "visible_record_counts": [len(e["decoded"]["records"]) for e in examples],
            "visible_mode_counts": mode_counts,
        },
        "roundtrip_report": {
            "all_roundtrips_equal": all(r["roundtrip_equal"] for r in roundtrips),
            "examples": roundtrips,
        },
        "error_analysis": {
            "precedence": ["bad_magic", "unsupported_version", "trailer_crc_mismatch"],
            "cases": {
                "bad_magic": decode(bytes(bad_magic)),
                "unsupported_version": decode(bytes(bad_version)),
                "trailer_crc_mismatch": decode(bytes(bad_crc)),
                "all_three_broken": decode(bytes(triple)),
            },
        },
    }


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[1] == "--reports-json":
        sys.stdout.write(json.dumps(report_artifacts(), sort_keys=True, separators=(",", ":")) + "\n")
        return 0
    if len(argv) == 2:
        with open(argv[1], "rb") as handle:
            result = decode(handle.read())
        sys.stdout.write(json.dumps(result) + "\n")
        return 0
    if len(argv) == 3:
        with open(argv[1], encoding="utf-8") as handle:
            document = json.load(handle)
        with open(argv[2], "wb") as handle:
            handle.write(encode(document))
        return 0
    sys.stderr.write(f"usage: {argv[0]} <capture> OR {argv[0]} <document.json> <output> OR {argv[0]} --reports-json\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
