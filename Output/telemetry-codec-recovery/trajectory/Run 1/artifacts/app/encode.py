#!/usr/bin/env python3
"""Encode a QTM JSON document back into the original .qtm capture, byte for byte."""
import sys
import json
import struct
import zlib

MAGIC = b"QTM\x01"
KEYFRAME_INTERVAL = 64


def zz_enc(n):
    return (n << 1) if n >= 0 else (((-n) << 1) - 1)


def write_varint(n):
    """LSB-continuation varint: continuation = byte & 1, payload = byte >> 1."""
    out = bytearray()
    while True:
        g = n & 0x7F
        n >>= 7
        if n:
            out.append((g << 1) | 1)
        else:
            out.append(g << 1)
            break
    return bytes(out)


def encode(doc):
    flags = doc["flags"]
    packed = bool(flags["packed"])
    variable_timebase = bool(flags["variable_timebase"])
    channel_count = doc["channel_count"]
    frame_count = doc["frame_count"]
    interval_us = doc["interval_us"]
    channels = doc["channels"]

    payload = bytearray()

    # ---- Channel descriptors ----
    for ch in channels:
        name = ch["name"].encode("latin1")
        descriptor = ((ch["reserved"] & 0x03) << 6) | (len(name) & 0x3F)
        payload += struct.pack("<Bb", ch["unit_code"] & 0xFF, ch["scale_exp"])
        payload.append(descriptor)
        payload += name

    # ---- Sample data ----
    if packed:
        for ch in channels:
            vals = ch["values"]
            prev = 0
            for fr in range(frame_count):
                v = vals[fr]
                d = v if (fr % KEYFRAME_INTERVAL == 0) else v - prev
                prev = v
                payload += write_varint(zz_enc(d))
    else:
        for fr in range(frame_count):
            for ch in channels:
                payload += struct.pack("<i", ch["values"][fr])

    # ---- Timestamps ----
    if variable_timebase:
        ts = doc["timestamps_us"]
        for i in range(1, frame_count):
            d = ts[i] - ts[i - 1] - interval_us
            payload += write_varint(zz_enc(d))

    flag_byte = (0x01 if packed else 0) | (0x02 if variable_timebase else 0)
    header = struct.pack(
        "<4sBBHIII",
        MAGIC,
        flag_byte,
        channel_count,
        frame_count,
        doc["base_time"],
        interval_us,
        zlib.crc32(bytes(payload)),
    )
    return header + bytes(payload)


def main():
    with open(sys.argv[1], "r") as f:
        doc = json.load(f)
    out = encode(doc)
    with open(sys.argv[2], "wb") as f:
        f.write(out)


if __name__ == "__main__":
    main()
