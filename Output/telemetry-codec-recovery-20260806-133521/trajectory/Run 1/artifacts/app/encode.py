#!/usr/bin/env python3
"""QTM container encoder.

Reads a decoded document (the exact object decode.py prints) and writes the
capture it came from, reproducing the original file byte for byte.

See decode.py for the layout description; this is its strict inverse.
"""

import sys
import json
import zlib
import struct

MAGIC = b"QTM"
KEYFRAME_INTERVAL = 64


def zigzag_encode(n):
    return (n << 1) if n >= 0 else (((-n) << 1) - 1)


def encode_varint(v):
    """Low-bit-continuation varint (little-endian 7-bit groups)."""
    out = bytearray()
    while True:
        chunk = v & 0x7F
        v >>= 7
        if v:
            out.append((chunk << 1) | 1)
        else:
            out.append(chunk << 1)
            break
    return bytes(out)


def encode_packed_channel(values, reserved):
    parts = []
    if reserved & 0x02:
        # Direct / absolute mode.
        for v in values:
            parts.append(encode_varint(zigzag_encode(v)))
    else:
        # Predictive (delta) with absolute keyframe every KEYFRAME_INTERVAL.
        prev = 0
        for i, v in enumerate(values):
            if i % KEYFRAME_INTERVAL == 0:
                d = v
            else:
                d = v - prev
            parts.append(encode_varint(zigzag_encode(d)))
            prev = v
    return b"".join(parts)


def encode(doc):
    version = doc.get("version", 1)
    flags_obj = doc["flags"]
    packed = bool(flags_obj["packed"])
    variable_timebase = bool(flags_obj["variable_timebase"])
    channel_count = doc["channel_count"]
    frame_count = doc["frame_count"]
    base_time = doc["base_time"]
    interval_us = doc["interval_us"]
    channels = doc["channels"]

    flags = (0x01 if packed else 0) | (0x02 if variable_timebase else 0)

    # ---- payload ----
    payload = bytearray()

    # channel descriptors
    for ch in channels:
        name = ch["name"].encode("latin-1")
        reserved = ch["reserved"] & 0x03
        desc = (reserved << 6) | (len(name) & 0x3F)
        payload.append(ch["unit_code"] & 0xFF)
        payload += struct.pack("b", ch["scale_exp"])
        payload.append(desc)
        payload += name

    # sample data
    if packed:
        for ch in channels:
            payload += encode_packed_channel(ch["values"], ch["reserved"])
    else:
        for f in range(frame_count):
            for ch in channels:
                payload += struct.pack("<i", ch["values"][f])

    # timestamps
    if variable_timebase:
        ts = doc["timestamps_us"]
        for i in range(1, frame_count):
            payload += encode_varint(ts[i] - ts[i - 1])

    payload = bytes(payload)
    crc = zlib.crc32(payload) & 0xFFFFFFFF

    header = bytearray()
    header += MAGIC
    header.append(version & 0xFF)
    header.append(flags & 0xFF)
    header.append(channel_count & 0xFF)
    header += struct.pack("<H", frame_count)
    header += struct.pack("<I", base_time)
    header += struct.pack("<I", interval_us)
    header += struct.pack("<I", crc)

    return bytes(header) + payload


def main():
    if len(sys.argv) != 3:
        sys.stderr.write("usage: encode.py <document.json> <output.qtm>\n")
        return 2
    with open(sys.argv[1], "r") as f:
        doc = json.load(f)
    data = encode(doc)
    with open(sys.argv[2], "wb") as f:
        f.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
