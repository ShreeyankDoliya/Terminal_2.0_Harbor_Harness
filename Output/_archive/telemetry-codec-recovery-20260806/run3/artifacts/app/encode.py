#!/usr/bin/env python3
"""QTM container encoder for the DL-7 datalogger.

Usage: python3 encode.py <document.json> <output.qtm>
Reads a decoded document (the shape produced by decode.py) and writes the
capture it came from, reproducing the original file byte for byte.
"""
import sys
import json
import struct
import zlib


def uvarint(v):
    """Encode an unsigned integer as a varint: continuation in the low bit,
    7 value bits per byte, least-significant group first."""
    out = bytearray()
    while True:
        byte = (v & 0x7F) << 1
        v >>= 7
        if v:
            out.append(byte | 1)
        else:
            out.append(byte)
            break
    return bytes(out)


def zz_encode(n):
    """ZigZag: map signed to unsigned so small magnitudes stay small."""
    return (n << 1) if n >= 0 else ((-n) << 1) - 1


def encode(doc):
    flags = (0x01 if doc["flags"]["packed"] else 0) | \
            (0x02 if doc["flags"]["variable_timebase"] else 0)
    cc = doc["channel_count"]
    fc = doc["frame_count"]
    interval_us = doc["interval_us"]

    header = bytearray()
    header += b"QTM"
    header.append(doc["version"] & 0xFF)
    header.append(flags & 0xFF)
    header.append(cc & 0xFF)
    header += struct.pack("<H", fc)
    header += struct.pack("<I", doc["base_time"])
    header += struct.pack("<I", interval_us)

    payload = bytearray()
    # Channel descriptor table (section 3).
    for c in doc["channels"]:
        name = c["name"].encode("latin-1")
        payload.append(c["unit_code"] & 0xFF)
        payload.append(c["scale_exp"] & 0xFF)
        payload.append(((c["reserved"] & 0x03) << 6) | (len(name) & 0x3F))
        payload += name

    if flags & 0x01:
        # Packed: channel-major, predictive coding, ZigZag varints.
        for c in doc["channels"]:
            prev = 0
            for v in c["values"]:
                payload += uvarint(zz_encode(v - prev))
                prev = v
    else:
        # Uncompressed: frame-major signed int32.
        channels = doc["channels"]
        for k in range(fc):
            for c in channels:
                payload += struct.pack("<i", c["values"][k])

    if flags & 0x02:
        # Timestamp stream (section 4.6): per-frame interval deviation.
        ts = doc["timestamps_us"]
        for k in range(1, fc):
            payload += uvarint(zz_encode(ts[k] - ts[k - 1] - interval_us))

    crc = zlib.crc32(bytes(payload)) & 0xFFFFFFFF
    header += struct.pack("<I", crc)
    return bytes(header) + bytes(payload)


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
