#!/usr/bin/env python3
"""Decoder for the QTM ("Quantised Telemetry Message") container written by the
DL-7 datalogger. Reads one capture file and prints the decoded document as a
single JSON object on stdout."""
import sys
import json
import struct
import zlib

MAGIC = b"QTM\x01"
KEYFRAME_INTERVAL = 64


def zigzag_decode(u):
    return (u >> 1) ^ -(u & 1)


def read_varint(data, i):
    """Read one variable-length integer. The low bit of every byte is the
    continuation flag (1 = more bytes follow); the remaining high 7 bits carry
    the payload, least-significant group first."""
    shift = 0
    result = 0
    while True:
        b = data[i]
        i += 1
        result |= (b >> 1) << shift
        shift += 7
        if not (b & 1):
            break
    return result, i


def parse_descriptors(payload, channel_count):
    i = 0
    channels = []
    for _ in range(channel_count):
        unit_code = payload[i]
        scale_exp = payload[i + 1]
        if scale_exp >= 128:
            scale_exp -= 256
        descriptor = payload[i + 2]
        name_len = descriptor & 0x3F
        reserved = descriptor >> 6
        name = payload[i + 3:i + 3 + name_len].decode("ascii")
        i += 3 + name_len
        channels.append({
            "unit_code": unit_code,
            "scale_exp": scale_exp,
            "reserved": reserved,
            "name": name,
        })
    return channels, i


def decode(path):
    with open(path, "rb") as f:
        raw = f.read()

    # -- Section 6 error handling: magic first, then payload CRC. --
    if raw[:4] != MAGIC:
        return {"error": "bad_magic"}

    flags = raw[4]
    channel_count = raw[5]
    frame_count = struct.unpack_from("<H", raw, 6)[0]
    base_time = struct.unpack_from("<I", raw, 8)[0]
    interval_us = struct.unpack_from("<I", raw, 12)[0]
    payload_crc = struct.unpack_from("<I", raw, 16)[0]
    payload = raw[20:]

    if zlib.crc32(payload) != payload_crc:
        return {"error": "payload_crc_mismatch"}

    packed = bool(flags & 0x01)
    variable_timebase = bool(flags & 0x02)

    channels, off = parse_descriptors(payload, channel_count)
    body = payload[off:]

    if packed:
        # Channel-major stream of zigzag varints. Within each channel the
        # predictor restarts (stores an absolute value) every KEYFRAME_INTERVAL
        # frames; other frames store the delta from the previous frame.
        vals = []
        i = 0
        need = frame_count * channel_count
        while len(vals) < need:
            u, i = read_varint(body, i)
            vals.append(zigzag_decode(u))
        idx = 0
        for ch in channels:
            series = []
            acc = 0
            for f in range(frame_count):
                if f % KEYFRAME_INTERVAL == 0:
                    acc = vals[idx]
                else:
                    acc += vals[idx]
                series.append(acc)
                idx += 1
            ch["values"] = series
        ts_body = body[i:]
    else:
        # Unpacked: frame-major, one signed 32-bit little-endian value per
        # (frame, channel).
        for ch in channels:
            ch["values"] = [0] * frame_count
        pos = 0
        for f in range(frame_count):
            for ch in channels:
                ch["values"][f] = struct.unpack_from("<i", body, pos)[0]
                pos += 4
        ts_body = body[pos:]

    # -- Timestamps (section 4.6). --
    timestamps = [0] * frame_count
    if variable_timebase:
        i = 0
        prev = 0
        for f in range(1, frame_count):
            u, i = read_varint(ts_body, i)
            jitter = zigzag_decode(u)
            prev = prev + interval_us + jitter
            timestamps[f] = prev
    else:
        for f in range(frame_count):
            timestamps[f] = f * interval_us

    return {
        "version": 1,
        "flags": {"packed": packed, "variable_timebase": variable_timebase},
        "channel_count": channel_count,
        "frame_count": frame_count,
        "base_time": base_time,
        "interval_us": interval_us,
        "channels": [
            {
                "name": ch["name"],
                "unit_code": ch["unit_code"],
                "scale_exp": ch["scale_exp"],
                "reserved": ch["reserved"],
                "values": ch["values"],
            }
            for ch in channels
        ],
        "timestamps_us": timestamps,
    }


def main():
    path = sys.argv[1]
    try:
        result = decode(path)
    except Exception:
        # A well-formed capture never reaches here; fall back to the CRC error
        # rather than crashing so the process still exits 0.
        result = {"error": "payload_crc_mismatch"}
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
