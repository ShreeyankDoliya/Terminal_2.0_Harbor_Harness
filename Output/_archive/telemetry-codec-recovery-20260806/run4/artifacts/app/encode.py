#!/usr/bin/env python3
"""Encoder for the QTM ("Quantised Telemetry Message") container written by the
DL-7 datalogger. Reads a decoded document (the shape produced by decode.py) and
reproduces the original capture file byte for byte."""
import sys
import json
import struct
import zlib

MAGIC = b"QTM\x01"
KEYFRAME_INTERVAL = 64


def zigzag_encode(v):
    return (v << 1) if v >= 0 else ((-v) << 1) - 1


def write_varint(u):
    """Emit a variable-length integer: the low bit of every byte is the
    continuation flag, the high 7 bits carry the payload, least-significant
    group first."""
    out = bytearray()
    while True:
        bits = u & 0x7F
        u >>= 7
        out.append((bits << 1) | (1 if u else 0))
        if not u:
            break
    return bytes(out)


def emit_signed(v):
    return write_varint(zigzag_encode(v))


def build_payload(doc):
    flags = doc["flags"]
    packed = bool(flags["packed"])
    variable_timebase = bool(flags["variable_timebase"])
    channel_count = doc["channel_count"]
    frame_count = doc["frame_count"]
    interval_us = doc["interval_us"]
    channels = doc["channels"]

    payload = bytearray()

    # -- Channel descriptor table (§3). --
    for ch in channels:
        payload.append(ch["unit_code"] & 0xFF)
        payload.append(ch["scale_exp"] & 0xFF)
        name = ch["name"].encode("ascii")
        payload.append(((ch["reserved"] & 0x03) << 6) | (len(name) & 0x3F))
        payload += name

    # -- Sample data. --
    if packed:
        # Channel-major zigzag varints; predictor restarts every
        # KEYFRAME_INTERVAL frames (absolute), otherwise stores the delta.
        for ch in channels:
            values = ch["values"]
            for f in range(frame_count):
                if f % KEYFRAME_INTERVAL == 0:
                    payload += emit_signed(values[f])
                else:
                    payload += emit_signed(values[f] - values[f - 1])
    else:
        # Unpacked: frame-major signed 32-bit little-endian.
        for f in range(frame_count):
            for ch in channels:
                payload += struct.pack("<i", ch["values"][f])

    # -- Timestamp stream (§4.6). --
    if variable_timebase:
        ts = doc["timestamps_us"]
        for f in range(1, frame_count):
            jitter = (ts[f] - ts[f - 1]) - interval_us
            payload += emit_signed(jitter)

    return bytes(payload)


def build_file(doc):
    flags = doc["flags"]
    flags_byte = (0x01 if flags["packed"] else 0) | (0x02 if flags["variable_timebase"] else 0)

    payload = build_payload(doc)

    header = bytearray()
    header += MAGIC
    header.append(flags_byte)
    header.append(doc["channel_count"] & 0xFF)
    header += struct.pack("<H", doc["frame_count"])
    header += struct.pack("<I", doc["base_time"])
    header += struct.pack("<I", doc["interval_us"])
    header += struct.pack("<I", zlib.crc32(payload))

    return bytes(header) + payload


def main():
    in_path = sys.argv[1]
    out_path = sys.argv[2]
    with open(in_path, "r") as f:
        doc = json.load(f)
    data = build_file(doc)
    with open(out_path, "wb") as f:
        f.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
