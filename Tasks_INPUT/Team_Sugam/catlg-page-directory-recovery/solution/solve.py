#!/usr/bin/env python3
"""Reference CATLG codec (decode + encode) used by the oracle solution.

Single file, standard library only. Dispatch is by argument count:

    python3 solve.py <input.ctl>            -> decode, print one JSON line
    python3 solve.py <doc.json> <out.ctl>   -> encode, write bytes

The same file is installed as both /app/decode.py and /app/encode.py.
"""

from __future__ import annotations

import json
import struct
import sys

_U64 = (1 << 64) - 1

MAGIC = b"CATLG"
VERSION = 1
HEADER_SIZE = 14
TRAILER_SIZE = 4

FLAG_SORTED = 0x01
FLAG_PACKED = 0x02
FLAG_HAS_LABEL = 0x04

KIND_PAGE = 0
KIND_SLOT = 1
KIND_REF = 2
KIND_NAMES = {KIND_PAGE: "page", KIND_SLOT: "slot", KIND_REF: "ref"}
NAME_KINDS = {v: k for k, v in KIND_NAMES.items()}

# --- custom reflected CRC-32 ------------------------------------------------ #
_CRC_POLY = 0x8C0F1E9B
_CRC_INIT = 0xA5A5A5A5
_CRC_TABLE: list[int] = []
for _byte in range(256):
    _c = _byte
    for _ in range(8):
        _c = (_c >> 1) ^ _CRC_POLY if _c & 1 else _c >> 1
    _CRC_TABLE.append(_c & 0xFFFFFFFF)


def catlg_crc(data: bytes) -> int:
    crc = _CRC_INIT & 0xFFFFFFFF
    for b in data:
        crc = (crc >> 8) ^ _CRC_TABLE[(crc ^ b) & 0xFF]
    return crc & 0xFFFFFFFF


# --- masked-key keystream (non-canonical xorshift64 triple 11,21,13) -------- #
def _keystream_state(seed: int) -> int:
    s = seed & _U64
    return s if s else 0xD1B54A32D192ED03


def _mask_key(key: bytes, seed: int) -> bytes:
    state = _keystream_state(seed)
    out = bytearray(len(key))
    for i in range(len(key)):
        x = state
        x ^= (x << 11) & _U64
        x ^= x >> 21
        x ^= (x << 13) & _U64
        state = x & _U64
        out[i] = key[i] ^ (state & 0xFF)
    return bytes(out)


_FNV_PRIME = 0x100000001B3
_GOLDEN32 = 0x9E3779B1


def _acc_seed(acc: int, key_len: int) -> int:
    return (acc ^ (key_len * _FNV_PRIME)) & _U64


def _u32(value: int) -> int:
    return value & 0xFFFFFFFF


def decode(data: bytes) -> dict:
    if len(data) < HEADER_SIZE + TRAILER_SIZE or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    version = data[5]
    if version != VERSION:
        return {"error": "unsupported_version", "version": version}
    blob = data[:-TRAILER_SIZE]
    (stored_crc,) = struct.unpack("<I", data[-TRAILER_SIZE:])
    if catlg_crc(blob) != stored_crc:
        return {"error": "trailer_crc_mismatch"}

    try:
        flags = data[6]
        stride = data[7] or 1
        (count,) = struct.unpack("<H", data[8:10])
        (epoch,) = struct.unpack("<I", data[10:14])
        packed = bool(flags & FLAG_PACKED)
        has_label = bool(flags & FLAG_HAS_LABEL)

        off = HEADER_SIZE
        entries = []
        acc = 0
        prev_value_u = 0
        for i in range(count):
            if not packed:
                (key_len,) = struct.unpack("<H", data[off : off + 2])
                off += 2
                key = data[off : off + key_len].decode("utf-8")
                off += key_len
                kind = data[off]
                off += 1
                (value,) = struct.unpack("<i", data[off : off + 4])
                off += 4
                label = None
                if kind == KIND_REF and has_label:
                    (label_len,) = struct.unpack("<H", data[off : off + 2])
                    off += 2
                    label = data[off : off + label_len].decode("utf-8")
                    off += label_len
            else:
                (value,) = struct.unpack("<i", data[off : off + 4])
                off += 4
                kind = data[off]
                off += 1
                (key_len,) = struct.unpack("<H", data[off : off + 2])
                off += 2
                masked = data[off : off + key_len]
                off += key_len
                if (i % stride) == 0:
                    acc = (epoch ^ (i * _GOLDEN32)) & _U64
                else:
                    acc = (acc + prev_value_u) & _U64
                seed = _acc_seed(acc, key_len)
                key = _mask_key(masked, seed).decode("utf-8")
                label = None
                if kind == KIND_REF and has_label:
                    (label_len,) = struct.unpack("<H", data[off : off + 2])
                    off += 2
                    label = data[off : off + label_len].decode("utf-8")
                    off += label_len

            entries.append(
                {"key": key, "kind": KIND_NAMES[kind], "value": value, "label": label}
            )
            prev_value_u = _u32(value)

        if off != len(data) - TRAILER_SIZE:
            return {"error": "trailer_crc_mismatch"}
    except (ValueError, IndexError, KeyError, struct.error, UnicodeDecodeError):
        return {"error": "trailer_crc_mismatch"}

    return {
        "version": version,
        "flags": {
            "sorted": bool(flags & FLAG_SORTED),
            "packed": packed,
            "has_label": has_label,
        },
        "entry_count": count,
        "epoch": epoch,
        "entries": entries,
    }


def encode(doc: dict) -> bytes:
    flags_in = doc["flags"]
    sorted_flag = bool(flags_in["sorted"])
    packed = bool(flags_in["packed"])
    has_label = bool(flags_in["has_label"])
    epoch = doc["epoch"] & 0xFFFFFFFF
    entries = [
        {
            "key": r["key"],
            "kind": r["kind"],
            "value": r["value"],
            "label": r.get("label"),
        }
        for r in doc["entries"]
    ]
    count = len(entries)
    if sorted_flag:
        entries = sorted(entries, key=lambda r: r["key"])

    flags = 0
    if sorted_flag:
        flags |= FLAG_SORTED
    if packed:
        flags |= FLAG_PACKED
    if has_label:
        flags |= FLAG_HAS_LABEL

    stride = doc.get("stride")
    if stride is None:
        stride = 1 if not packed else max(1, (count % 7) + 1)
    stride &= 0xFF
    stride = stride or 1

    header = bytearray()
    header += MAGIC
    header.append(VERSION)
    header.append(flags)
    header.append(stride)
    header += struct.pack("<H", count)
    header += struct.pack("<I", epoch)

    body = bytearray()
    acc = 0
    prev_value_u = 0
    for i, rec in enumerate(entries):
        key = rec["key"].encode("utf-8")
        kind = NAME_KINDS[rec["kind"]] if isinstance(rec["kind"], str) else rec["kind"]
        value = int(rec["value"])
        emit_label = kind == KIND_REF and has_label and rec.get("label") is not None
        label_bytes = rec["label"].encode("utf-8") if emit_label else b""

        if not packed:
            body += struct.pack("<H", len(key))
            body += key
            body.append(kind)
            body += struct.pack("<i", value)
            if emit_label:
                body += struct.pack("<H", len(label_bytes))
                body += label_bytes
        else:
            if (i % stride) == 0:
                acc = (epoch ^ (i * _GOLDEN32)) & _U64
            else:
                acc = (acc + prev_value_u) & _U64
            seed = _acc_seed(acc, len(key))
            masked = _mask_key(key, seed)
            body += struct.pack("<i", value)
            body.append(kind)
            body += struct.pack("<H", len(masked))
            body += masked
            if emit_label:
                body += struct.pack("<H", len(label_bytes))
                body += label_bytes
        prev_value_u = _u32(value)

    blob = bytes(header) + bytes(body)
    return blob + struct.pack("<I", catlg_crc(blob))


def main(argv) -> int:
    if len(argv) == 2:
        data = open(argv[1], "rb").read()
        sys.stdout.write(json.dumps(decode(data)) + "\n")
        return 0
    if len(argv) == 3:
        doc = json.loads(open(argv[1], "r", encoding="utf-8").read())
        open(argv[2], "wb").write(encode(doc))
        return 0
    sys.stderr.write("usage: solve.py <input.ctl> | solve.py <doc.json> <out.ctl>\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
