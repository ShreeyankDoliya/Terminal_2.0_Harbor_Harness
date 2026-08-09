#!/usr/bin/env python3
"""Encoder for the QTM container format (see ICD-QTM-0041).

Reads a decoded document (the same object decode.py emits) and writes the
capture it came from, byte for byte.
"""
import sys
import json
import struct
import zlib

MAGIC = b"QTM\x01"


def write_varint(n):
    """Minimal little-endian base-128 varint; continuation is the LOW bit,
    payload the high 7 bits of each byte."""
    out = bytearray()
    while True:
        low = n & 0x7F
        n >>= 7
        if n:
            out.append((low << 1) | 1)
        else:
            out.append(low << 1)
            break
    return bytes(out)


def zigzag(n):
    """Map a signed integer to an unsigned one (width independent)."""
    return (n << 1) if n >= 0 else ((-n << 1) - 1)


def encode(doc):
    flags = doc["flags"]
    packed = bool(flags["packed"])
    variable_timebase = bool(flags["variable_timebase"])
    channel_count = doc["channel_count"]
    frame_count = doc["frame_count"]
    channels = doc["channels"]

    flag_byte = (0x01 if packed else 0) | (0x02 if variable_timebase else 0)

    payload = bytearray()

    # --- channel descriptor table ---
    for ch in channels:
        name = ch["name"].encode("latin1")
        scale = ch["scale_exp"] & 0xFF
        db = ((ch["reserved"] & 0x03) << 6) | (len(name) & 0x3F)
        payload.append(ch["unit_code"] & 0xFF)
        payload.append(scale)
        payload.append(db)
        payload += name

    # --- sample data ---
    if packed:
        for ch in channels:
            vals = ch["values"]
            if frame_count:
                payload += write_varint(zigzag(vals[0]))
                prev = vals[0]
                for v in vals[1:]:
                    payload += write_varint(zigzag(v - prev))
                    prev = v
    else:
        for f in range(frame_count):
            for ci in range(channel_count):
                payload += struct.pack("<i", channels[ci]["values"][f])

    # --- timestamps ---
    if variable_timebase:
        ts = doc["timestamps_us"]
        for i in range(1, frame_count):
            payload += write_varint(ts[i] - ts[i - 1])

    # --- header ---
    header = bytearray()
    header += MAGIC
    header.append(flag_byte)
    header.append(channel_count & 0xFF)
    header += struct.pack("<H", frame_count)
    header += struct.pack("<I", doc["base_time"])
    header += struct.pack("<I", doc["interval_us"])
    header += struct.pack("<I", zlib.crc32(bytes(payload)))

    return bytes(header) + bytes(payload)


def main():
    in_path = sys.argv[1]
    out_path = sys.argv[2]
    with open(in_path) as f:
        doc = json.load(f)
    data = encode(doc)
    with open(out_path, "wb") as f:
        f.write(data)


if __name__ == "__main__":
    main()
