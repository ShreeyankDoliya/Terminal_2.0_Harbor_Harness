"""Reference decoder for the LOGRC v3 log-record vault format.

This file is copied verbatim to /app/decode.py by solution/solve.sh and is the
sole delivered artifact. It uses only the Python standard library, never reads
/app/data at runtime, and prints exactly one JSON object followed by a newline.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import struct
import sys
import zlib

MAGIC = b"LOGRC"
VERSION = 3

FLAG_DICT_PRESENT = 0x01
FLAG_DELTA_TS = 0x02
FLAG_SEVERITY_OVERRIDE = 0x04
FLAG_BIG_PRIORITY = 0x08
FLAG_XOR_MSG = 0x10
FLAG_ROTATE_TAG = 0x20
FLAG_RESERVED_MASK = 0xC0

_CRC8_POLY = 0x07

# XOR_MSG and ROTATE_TAG both derive their per-record secret from an
# HMAC-SHA256 keystream keyed on epoch_base, and both chain on the PREVIOUS
# record's recovered plaintext state. A single capture reveals neither key.
_XOR_MSG_LABEL = b"LOGRC-msg-v3"
_ROTATE_TAG_LABEL = b"LOGRC-tag-v3"


def _msg_keystream(epoch_base: int, seq: int, abs_ts: int, chain: int, length: int) -> bytes:
    # HMAC(epoch_base) over (label||seq||abs_ts||chain), extended by a counter
    # so the stream is as long as the message. chain folds the previous
    # record's plaintext message, so record N depends on record N-1.
    key = struct.pack("<I", epoch_base & 0xFFFFFFFF)
    out = bytearray()
    block = 0
    while len(out) < length:
        msg = _XOR_MSG_LABEL + struct.pack(
            "<QQQI", seq & 0xFFFFFFFFFFFFFFFF, abs_ts & 0xFFFFFFFFFFFFFFFF,
            chain & 0xFFFFFFFFFFFFFFFF, block & 0xFFFFFFFF,
        )
        out.extend(hmac.new(key, msg, hashlib.sha256).digest())
        block += 1
    return bytes(out[:length])


def _msg_chain(prev_chain: int, plain: bytes) -> int:
    # Rolling FNV-1a-style fold of the record's plaintext message into a
    # 64-bit chain word that seeds the next record's keystream.
    h = prev_chain & 0xFFFFFFFFFFFFFFFF
    for b in plain:
        h = ((h ^ b) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def _xor_msg(raw: bytes, epoch_base: int, seq: int, abs_ts: int, chain: int) -> bytes:
    ks = _msg_keystream(epoch_base, seq, abs_ts, chain, len(raw))
    return bytes((b ^ ks[j]) & 0xFF for j, b in enumerate(raw))


def _tag_rot(epoch_base: int, seq: int, prev_index: int, dict_len: int) -> int:
    # Per-record dictionary rotation offset: HMAC keyed on epoch_base over
    # (label||seq||prev_index), reduced mod dict_len. prev_index is the
    # previous record's TRUE resolved index, so the rotation chains per record.
    key = struct.pack("<I", epoch_base & 0xFFFFFFFF)
    msg = _ROTATE_TAG_LABEL + struct.pack(
        "<QQ", seq & 0xFFFFFFFFFFFFFFFF, prev_index & 0xFFFFFFFFFFFFFFFF
    )
    word = struct.unpack("<Q", hmac.new(key, msg, hashlib.sha256).digest()[:8])[0]
    return word % dict_len


def crc8(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ _CRC8_POLY) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def _uvarint(data: bytes, off: int) -> tuple[int, int]:
    result = 0
    shift = 0
    count = 0
    while True:
        if off >= len(data):
            raise ValueError("truncated uvarint")
        byte = data[off]
        off += 1
        count += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, off
        shift += 7
        if count > 10:
            raise ValueError("uvarint too long")


def decode(data: bytes) -> dict:
    if len(data) < 5 or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != VERSION:
        return {"error": "unsupported_version", "version": (data[5] if len(data) >= 6 else 0)}
    if len(data) < 14:
        return {"error": "header_crc8_mismatch"}
    if crc8(data[:13]) != data[13]:
        return {"error": "header_crc8_mismatch"}
    flags = data[6]
    if flags & FLAG_RESERVED_MASK:
        return {"error": "unsupported_flags", "flags": flags}
    if len(data) < 14 + 4:
        return {"error": "trailer_crc_mismatch"}
    body_region = data[:-4]
    (given_crc,) = struct.unpack("<I", data[-4:])
    if zlib.crc32(body_region) & 0xFFFFFFFF != given_crc:
        return {"error": "trailer_crc_mismatch"}

    (record_count,) = struct.unpack("<H", data[7:9])
    (epoch_base,) = struct.unpack("<I", data[9:13])

    off = 14
    override_severity = None
    if flags & FLAG_SEVERITY_OVERRIDE:
        override_severity = data[off]
        off += 1

    dictionary = None
    if flags & FLAG_DICT_PRESENT:
        (dict_count,) = struct.unpack("<H", data[off : off + 2])
        off += 2
        dictionary = []
        for _ in range(dict_count):
            nlen = data[off]
            off += 1
            dictionary.append(data[off : off + nlen].decode("ascii"))
            off += nlen

    records = []
    prev_abs_ts = epoch_base
    msg_chain = 0
    prev_tag_index = 0
    for seq in range(record_count):
        if flags & FLAG_BIG_PRIORITY:
            (priority,) = struct.unpack("<H", data[off : off + 2])
            off += 2
        else:
            priority = data[off]
            off += 1
        facility = priority >> 3
        local_severity = priority & 0x07
        if override_severity is not None and local_severity == 0:
            severity = override_severity
            severity_source = "override"
        else:
            severity = local_severity
            severity_source = "record"

        if flags & FLAG_DELTA_TS:
            delta, off = _uvarint(data, off)
            abs_ts = prev_abs_ts + delta
        else:
            (abs_ts,) = struct.unpack("<I", data[off : off + 4])
            off += 4
        prev_abs_ts = abs_ts

        if flags & FLAG_DICT_PRESENT:
            stored_index, off = _uvarint(data, off)
            if flags & FLAG_ROTATE_TAG:
                rot = _tag_rot(epoch_base, seq, prev_tag_index, len(dictionary))
                tag_index = (stored_index - rot) % len(dictionary)
            else:
                tag_index = stored_index
            tag = dictionary[tag_index]
            prev_tag_index = tag_index
        else:
            tlen = data[off]
            off += 1
            tag = data[off : off + tlen].decode("ascii")
            off += tlen

        msg_len, off = _uvarint(data, off)
        raw_msg = data[off : off + msg_len]
        off += msg_len
        if flags & FLAG_XOR_MSG:
            raw_msg = _xor_msg(raw_msg, epoch_base, seq, abs_ts, msg_chain)
        message = raw_msg.decode("ascii")
        if flags & FLAG_XOR_MSG:
            msg_chain = _msg_chain(msg_chain, raw_msg)

        records.append(
            {
                "seq": seq,
                "priority": priority,
                "facility": facility,
                "severity": severity,
                "severity_source": severity_source,
                "timestamp": abs_ts,
                "tag": tag,
                "message": message,
            }
        )

    return {
        "version": VERSION,
        "flags": {
            "dict_present": bool(flags & FLAG_DICT_PRESENT),
            "delta_ts": bool(flags & FLAG_DELTA_TS),
            "severity_override": bool(flags & FLAG_SEVERITY_OVERRIDE),
            "big_priority": bool(flags & FLAG_BIG_PRIORITY),
            "xor_msg": bool(flags & FLAG_XOR_MSG),
            "rotate_tag": bool(flags & FLAG_ROTATE_TAG),
        },
        "record_count": record_count,
        "epoch_base": epoch_base,
        "records": records,
    }


def main() -> int:
    with open(sys.argv[1], "rb") as fh:
        result = decode(fh.read())
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
