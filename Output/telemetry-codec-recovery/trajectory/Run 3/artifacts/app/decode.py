#!/usr/bin/env python3
"""Decoder for the QTM container format (see ICD-QTM-0041)."""
import sys
import json
import struct
import zlib

MAGIC = b"QTM\x01"


def read_varint(buf, off):
    """Little-endian base-128 varint; continuation is the LOW bit, payload the
    high 7 bits of each byte."""
    shift = 0
    result = 0
    while True:
        c = buf[off]
        off += 1
        result |= (c >> 1) << shift
        if not (c & 1):
            break
        shift += 7
    return result, off


def unzigzag(n):
    return (n >> 1) ^ -(n & 1)


def decode(data):
    # --- header ---
    magic = data[:4]
    if magic != MAGIC:
        return {"error": "bad_magic"}
    flags = data[4]
    channel_count = data[5]
    frame_count = struct.unpack_from("<H", data, 6)[0]
    base_time = struct.unpack_from("<I", data, 8)[0]
    interval_us = struct.unpack_from("<I", data, 12)[0]
    payload_crc = struct.unpack_from("<I", data, 16)[0]

    payload = data[20:]
    if zlib.crc32(payload) != payload_crc:
        return {"error": "payload_crc_mismatch"}

    packed = bool(flags & 0x01)
    variable_timebase = bool(flags & 0x02)

    # --- channel descriptor table ---
    off = 0
    channels = []
    for _ in range(channel_count):
        unit_code = payload[off]
        scale_exp = payload[off + 1]
        if scale_exp >= 128:
            scale_exp -= 256
        db = payload[off + 2]
        name_len = db & 0x3F
        reserved = db >> 6
        name = payload[off + 3:off + 3 + name_len].decode("latin1")
        off += 3 + name_len
        channels.append({
            "name": name,
            "unit_code": unit_code,
            "scale_exp": scale_exp,
            "reserved": reserved,
            "values": [],
        })

    # --- sample data ---
    if packed:
        # channel-major: per channel a keyframe absolute value then (fc-1)
        # first-order deltas, each a zigzag low-bit varint.
        for ch in channels:
            vals = []
            if frame_count:
                v, off = read_varint(payload, off)
                cur = unzigzag(v)
                vals.append(cur)
                for _ in range(frame_count - 1):
                    d, off = read_varint(payload, off)
                    cur += unzigzag(d)
                    vals.append(cur)
            ch["values"] = vals
    else:
        # frame-major: signed 32-bit little-endian samples.
        cols = [[] for _ in channels]
        for _ in range(frame_count):
            for ci in range(channel_count):
                val = struct.unpack_from("<i", payload, off)[0]
                off += 4
                cols[ci].append(val)
        for ci, ch in enumerate(channels):
            ch["values"] = cols[ci]

    # --- timestamps ---
    if variable_timebase:
        timestamps = [0] if frame_count else []
        for _ in range(frame_count - 1):
            d, off = read_varint(payload, off)
            timestamps.append(timestamps[-1] + d)
    else:
        timestamps = [i * interval_us for i in range(frame_count)]

    return {
        "version": 1,
        "flags": {"packed": packed, "variable_timebase": variable_timebase},
        "channel_count": channel_count,
        "frame_count": frame_count,
        "base_time": base_time,
        "interval_us": interval_us,
        "channels": channels,
        "timestamps_us": timestamps,
    }


def main():
    path = sys.argv[1]
    with open(path, "rb") as f:
        data = f.read()
    try:
        if len(data) < 4 or data[:4] != MAGIC:
            result = {"error": "bad_magic"}
        elif len(data) < 20:
            # header incomplete but magic ok: treat as crc mismatch (no valid crc)
            result = {"error": "payload_crc_mismatch"}
        else:
            result = decode(data)
    except Exception:
        # A file whose magic and CRC both check out should always parse; if it
        # somehow does not, fail closed rather than crash.
        result = {"error": "payload_crc_mismatch"}
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
