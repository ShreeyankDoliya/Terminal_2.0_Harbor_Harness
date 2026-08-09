#!/usr/bin/env python3
"""Encoder for the QTM container format (DL-7 datalogger captures).

Reproduces the original capture byte-for-byte from a decoded-capture document
(the same shape decode.py emits). See decode.py for the recovered layout of the
redacted section 4.
"""
import sys
import json
import struct
import zlib

MAGIC = b"QTM\x01"


def zz_enc(n):
    return (n << 1) if n >= 0 else ((-n) << 1) - 1


def write_varint(n):
    """Base-128 varint, continuation in the low bit, 7 data bits above it."""
    out = bytearray()
    while True:
        byte = (n & 0x7F) << 1
        n >>= 7
        if n:
            byte |= 1
        out.append(byte)
        if not n:
            break
    return out


def encode(doc):
    flags = 0
    if doc["flags"]["packed"]:
        flags |= 0x01
    if doc["flags"]["variable_timebase"]:
        flags |= 0x02

    channel_count = doc["channel_count"]
    frame_count = doc["frame_count"]
    channels = doc["channels"]

    payload = bytearray()

    # Channel descriptor table.
    for ch in channels:
        name = ch["name"].encode("ascii")
        payload.append(ch["unit_code"] & 0xFF)
        payload += struct.pack("b", ch["scale_exp"])
        descriptor = ((ch["reserved"] & 0x03) << 6) | (len(name) & 0x3F)
        payload.append(descriptor)
        payload += name

    # Sample data.
    if flags & 0x01:
        # Packed: channel-major keyframe + first-order zigzag-varint deltas.
        for ch in channels:
            vals = ch["values"]
            if not vals:
                continue
            prev = vals[0]
            payload += write_varint(zz_enc(prev))
            for v in vals[1:]:
                payload += write_varint(zz_enc(v - prev))
                prev = v
    else:
        # Unpacked: frame-interleaved signed int32 little-endian.
        for f in range(frame_count):
            for ch in channels:
                payload += struct.pack("<i", ch["values"][f])

    # Timestamp stream (variable timebase only): plain varint deltas.
    if flags & 0x02:
        ts = doc["timestamps_us"]
        for i in range(1, frame_count):
            payload += write_varint(ts[i] - ts[i - 1])

    header = bytearray()
    header += MAGIC
    header.append(flags)
    header.append(channel_count & 0xFF)
    header += struct.pack("<H", frame_count)
    header += struct.pack("<I", doc["base_time"])
    header += struct.pack("<I", doc["interval_us"])
    header += struct.pack("<I", zlib.crc32(payload) & 0xFFFFFFFF)

    return bytes(header) + bytes(payload)


def main():
    with open(sys.argv[1], "r") as f:
        doc = json.load(f)
    out = encode(doc)
    with open(sys.argv[2], "wb") as f:
        f.write(out)


if __name__ == "__main__":
    main()
