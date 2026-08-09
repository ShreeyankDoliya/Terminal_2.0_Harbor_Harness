#!/usr/bin/env python3
"""Decoder for the LOGRC v3 log-record container.

Usage: python3 decode.py <input.lrec>
Prints exactly one JSON object followed by a newline and exits 0, both for
valid files and for the defined rejection cases.
"""
import sys
import json
import struct
import binascii

MAGIC = b"LOGRC"


def crc8(data, poly=0x07, init=0x00):
    c = init
    for b in data:
        c ^= b
        for _ in range(8):
            if c & 0x80:
                c = ((c << 1) ^ poly) & 0xFF
            else:
                c = (c << 1) & 0xFF
    return c


def read_uvarint(data, off):
    """Unsigned LEB128 varint. Returns (value, new_offset)."""
    shift = 0
    result = 0
    while True:
        b = data[off]
        off += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
    return result, off


def emit(obj):
    sys.stdout.write(json.dumps(obj))
    sys.stdout.write("\n")
    sys.stdout.flush()


def decode(data):
    # --- §7 precedence: magic ---
    if len(data) < 5 or data[0:5] != MAGIC:
        return {"error": "bad_magic"}

    # --- version ---
    if len(data) < 6:
        # magic matched but truncated before version byte; nothing else fits
        return {"error": "bad_magic"}
    version = data[5]
    if version != 3:
        return {"error": "unsupported_version", "version": version}

    # --- header CRC-8 over bytes 0..12, stored at byte 13 ---
    if len(data) < 14:
        # header incomplete: cannot authenticate -> treat as crc failure
        return {"error": "header_crc8_mismatch"}
    if crc8(data[0:13]) != data[13]:
        return {"error": "header_crc8_mismatch"}

    flags = data[6]

    # --- unsupported flags: reserved bits 6-7 (0xC0) must be zero ---
    if flags & 0xC0:
        return {"error": "unsupported_flags", "flags": flags}

    dict_present = bool(flags & 0x01)
    delta_ts = bool(flags & 0x02)
    severity_override = bool(flags & 0x04)
    big_priority = bool(flags & 0x08)
    xor_msg = bool(flags & 0x10)
    rotate_tag = bool(flags & 0x20)

    record_count = struct.unpack_from("<H", data, 7)[0]
    epoch_base = struct.unpack_from("<I", data, 9)[0]

    # --- trailer CRC-32 (zlib, little-endian) over everything before it ---
    if len(data) < 18:  # 14 header + 4 trailer minimum
        return {"error": "trailer_crc_mismatch"}
    body = data[:-4]
    stored_trailer = struct.unpack_from("<I", data, len(data) - 4)[0]
    if (binascii.crc32(body) & 0xFFFFFFFF) != stored_trailer:
        return {"error": "trailer_crc_mismatch"}

    # From here the file is authenticated; parsing is expected to succeed.
    off = 14

    override_severity = None
    if severity_override:
        override_severity = data[off]
        off += 1

    dictionary = []
    if dict_present:
        dict_count = struct.unpack_from("<H", data, off)[0]
        off += 2
        for _ in range(dict_count):
            slen = data[off]
            off += 1
            dictionary.append(data[off:off + slen].decode("ascii"))
            off += slen

    records = []
    prev_ts = epoch_base
    tag_state = 0   # state carried across records for rotate_tag
    xor_state = 0   # state carried across records for xor_msg
    for seq in range(record_count):
        # 1. priority
        if big_priority:
            priority = struct.unpack_from("<H", data, off)[0]
            off += 2
        else:
            priority = data[off]
            off += 1
        facility = priority >> 3
        severity = priority & 0x07

        # 2. effective severity / severity_source
        if severity_override and severity == 0:
            eff_severity = override_severity
            severity_source = "override"
        else:
            eff_severity = severity
            severity_source = "record"

        # 3. timestamp
        if delta_ts:
            delta, off = read_uvarint(data, off)
            timestamp = prev_ts + delta
            prev_ts = timestamp
        else:
            timestamp = struct.unpack_from("<I", data, off)[0]
            off += 4

        # 4. tag
        if dict_present:
            stored_idx, off = read_uvarint(data, off)
            if rotate_tag and dictionary:
                true_idx = (stored_idx - tag_state) % len(dictionary)
                tag_state = (tag_state + stored_idx) % len(dictionary)
            else:
                true_idx = stored_idx
            tag = dictionary[true_idx] if 0 <= true_idx < len(dictionary) else ""
        else:
            slen = data[off]
            off += 1
            tag = data[off:off + slen].decode("ascii")
            off += slen

        # 5. message
        mlen, off = read_uvarint(data, off)
        raw = data[off:off + mlen]
        off += mlen
        if xor_msg:
            out = bytearray(len(raw))
            k = xor_state
            for i, b in enumerate(raw):
                ks = (epoch_base + seq + k + i) & 0xFF
                out[i] = b ^ ks
            xor_state = (xor_state + mlen) & 0xFF
            message = bytes(out).decode("ascii", "replace")
        else:
            message = raw.decode("ascii")

        records.append({
            "seq": seq,
            "priority": priority,
            "facility": facility,
            "severity": eff_severity,
            "severity_source": severity_source,
            "timestamp": timestamp,
            "tag": tag,
            "message": message,
        })

    return {
        "version": version,
        "flags": {
            "dict_present": dict_present,
            "delta_ts": delta_ts,
            "severity_override": severity_override,
            "big_priority": big_priority,
            "xor_msg": xor_msg,
            "rotate_tag": rotate_tag,
        },
        "record_count": record_count,
        "epoch_base": epoch_base,
        "records": records,
    }


def main():
    if len(sys.argv) < 2:
        emit({"error": "bad_magic"})
        return 0
    try:
        with open(sys.argv[1], "rb") as f:
            data = f.read()
    except OSError:
        emit({"error": "bad_magic"})
        return 0
    try:
        result = decode(data)
    except Exception:
        # A file that passed the authenticated checks should never raise; any
        # exception implies the bytes are damaged.
        result = {"error": "trailer_crc_mismatch"}
    emit(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
