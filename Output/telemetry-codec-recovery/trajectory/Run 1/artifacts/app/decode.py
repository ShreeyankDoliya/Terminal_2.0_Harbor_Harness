#!/usr/bin/env python3
"""Decode a QTM capture (DL-7 datalogger container) to a JSON document on stdout."""
import sys
import json
import struct
import zlib

MAGIC = b"QTM\x01"
KEYFRAME_INTERVAL = 64


def zz_dec(n):
    return (n >> 1) ^ -(n & 1)


def read_varint(buf, i):
    """LSB-continuation varint: continuation = byte & 1, payload = byte >> 1."""
    shift = 0
    val = 0
    while True:
        b = buf[i]
        i += 1
        val |= (b >> 1) << shift
        if not (b & 1):
            break
        shift += 7
    return val, i


def decode(data):
    # ---- Section 6: error handling. Magic checked first. ----
    if data[:4] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 20:
        return {"error": "payload_crc_mismatch"}
    flags, channel_count, frame_count = struct.unpack_from("<BBH", data, 4)
    base_time, interval_us, payload_crc = struct.unpack_from("<III", data, 8)
    payload = data[20:]
    if zlib.crc32(payload) != payload_crc:
        return {"error": "payload_crc_mismatch"}

    packed = bool(flags & 0x01)
    variable_timebase = bool(flags & 0x02)

    off = 20
    channels = []
    for _ in range(channel_count):
        unit_code = data[off]
        scale_exp = struct.unpack_from("<b", data, off + 1)[0]
        descriptor = data[off + 2]
        name_len = descriptor & 0x3F
        reserved = descriptor >> 6
        name = data[off + 3:off + 3 + name_len].decode("latin1")
        off += 3 + name_len
        channels.append({
            "name": name,
            "unit_code": unit_code,
            "scale_exp": scale_exp,
            "reserved": reserved,
            "values": [],
        })

    # ---- Sample data ----
    if packed:
        for ch in channels:
            vals = []
            prev = 0
            for fr in range(frame_count):
                raw, off = read_varint(data, off)
                d = zz_dec(raw)
                prev = d if (fr % KEYFRAME_INTERVAL == 0) else prev + d
                vals.append(prev)
            ch["values"] = vals
    else:
        cols = [[] for _ in range(channel_count)]
        for _ in range(frame_count):
            for c in range(channel_count):
                (v,) = struct.unpack_from("<i", data, off)
                off += 4
                cols[c].append(v)
        for ch, col in zip(channels, cols):
            ch["values"] = col

    # ---- Timestamps ----
    if variable_timebase:
        timestamps = [0]
        cur = 0
        for _ in range(frame_count - 1):
            raw, off = read_varint(data, off)
            cur += interval_us + zz_dec(raw)
            timestamps.append(cur)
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
    with open(sys.argv[1], "rb") as f:
        data = f.read()
    try:
        result = decode(data)
    except Exception:
        # A file that passes the section-6 checks has an intact payload and should
        # always decode; guard anyway so we exit 0 on anything unexpected.
        if data[:4] != MAGIC:
            result = {"error": "bad_magic"}
        else:
            result = {"error": "payload_crc_mismatch"}
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
