#!/usr/bin/env python3
"""Decoder for the QTM container format (DL-7 datalogger captures).

Reconstructs the decoded-capture document. See QTM ICD-QTM-0041 rev 1.2.
The redacted payload chapter (section 4) was recovered from sample captures:

  * flags bit0 PACKED selects the payload layout:
      - unpacked: sample values are frame-interleaved signed int32 (LE),
        one value per channel per frame, in frame then channel order.
      - packed: sample values are stored channel-major (planar). Each
        channel emits a keyframe (frame 0) followed by first-order deltas
        (value[i]-value[i-1]). Every integer is zigzag-mapped then written
        as a base-128 varint whose CONTINUATION flag is the LOW bit and
        whose 7 data bits are the upper bits, least-significant group first.
  * flags bit1 VARIABLE_TIMEBASE appends, after the sample data, a stream of
      frame_count-1 plain (non-zigzag) varint deltas giving the elapsed-time
      of each frame after the first (timestamps_us[0] is always 0).
      When absent, timestamps_us[i] == i * interval_us.
"""
import sys
import json
import struct
import zlib

MAGIC = b"QTM\x01"


def zz_dec(u):
    return (u >> 1) ^ -(u & 1)


def read_varint(buf, pos):
    """Base-128 varint, continuation in the low bit, 7 data bits above it."""
    result = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b >> 1) << shift
        shift += 7
        if not (b & 1):
            break
    return result, pos


def decode(data):
    # Section 6: magic is checked first, then the payload CRC. A file failing
    # either check carries no usable telemetry and is not partially decoded.
    if data[:4] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 20:
        return {"error": "payload_crc_mismatch"}

    flags = data[4]
    channel_count = data[5]
    frame_count = struct.unpack_from("<H", data, 6)[0]
    base_time = struct.unpack_from("<I", data, 8)[0]
    interval_us = struct.unpack_from("<I", data, 12)[0]
    payload_crc = struct.unpack_from("<I", data, 16)[0]
    payload = data[20:]

    if (zlib.crc32(payload) & 0xFFFFFFFF) != payload_crc:
        return {"error": "payload_crc_mismatch"}

    packed = bool(flags & 0x01)
    variable_timebase = bool(flags & 0x02)

    pos = 0
    channels = []
    for _ in range(channel_count):
        unit_code = payload[pos]
        scale_exp = struct.unpack_from("b", payload, pos + 1)[0]
        descriptor = payload[pos + 2]
        name_len = descriptor & 0x3F
        reserved = descriptor >> 6
        name = payload[pos + 3 : pos + 3 + name_len].decode("ascii")
        pos += 3 + name_len
        channels.append(
            {
                "name": name,
                "unit_code": unit_code,
                "scale_exp": scale_exp,
                "reserved": reserved,
                "values": [],
            }
        )

    if packed:
        # Channel-major: keyframe + first-order zigzag-varint deltas.
        for ch in channels:
            if frame_count == 0:
                continue
            v, pos = read_varint(payload, pos)
            cur = zz_dec(v)
            vals = [cur]
            for _ in range(frame_count - 1):
                d, pos = read_varint(payload, pos)
                cur += zz_dec(d)
                vals.append(cur)
            ch["values"] = vals
    else:
        # Frame-interleaved signed int32 little-endian.
        cols = [[] for _ in range(channel_count)]
        for _ in range(frame_count):
            for c in range(channel_count):
                cols[c].append(struct.unpack_from("<i", payload, pos)[0])
                pos += 4
        for c, ch in enumerate(channels):
            ch["values"] = cols[c]

    if variable_timebase:
        timestamps = [0] if frame_count > 0 else []
        cur = 0
        for _ in range(frame_count - 1):
            d, pos = read_varint(payload, pos)
            cur += d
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
        # A file whose CRC validated should always parse; if some malformed
        # input still slips through, reject it rather than crash.
        result = {"error": "payload_crc_mismatch"}
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
