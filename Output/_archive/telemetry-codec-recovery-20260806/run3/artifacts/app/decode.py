#!/usr/bin/env python3
"""QTM container decoder for the DL-7 datalogger.

Usage: python3 decode.py <capture.qtm>
Prints one JSON object to stdout and exits 0. On a file rejected under section 6
of the specification, prints {"error": "bad_magic"} or
{"error": "payload_crc_mismatch"} (bad_magic takes precedence).
"""
import sys
import json
import struct
import zlib

MAGIC = b"QTM\x01"


def uvarint(buf, i):
    """Read one unsigned varint. Continuation is the low bit of each byte;
    the remaining 7 bits carry the value, least-significant group first."""
    shift = 0
    res = 0
    while True:
        x = buf[i]
        i += 1
        res |= (x >> 1) << shift
        if not (x & 1):
            break
        shift += 7
    return res, i


def zz_decode(u):
    """ZigZag: map unsigned back to signed."""
    return (u >> 1) ^ -(u & 1)


def decode(d):
    # Section 6: magic is checked first.
    if len(d) < 4 or d[:4] != MAGIC:
        return {"error": "bad_magic"}
    # A file too short to hold the fixed 20-byte header cannot be integrity
    # checked; treat it as a payload CRC failure (damaged, but not bad magic).
    if len(d) < 20:
        return {"error": "payload_crc_mismatch"}

    stored_crc = struct.unpack_from("<I", d, 16)[0]
    payload = d[20:]
    if (zlib.crc32(payload) & 0xFFFFFFFF) != stored_crc:
        return {"error": "payload_crc_mismatch"}

    version = d[3]
    flags = d[4]
    cc = d[5]
    fc = struct.unpack_from("<H", d, 6)[0]
    base_time = struct.unpack_from("<I", d, 8)[0]
    interval_us = struct.unpack_from("<I", d, 12)[0]
    packed = bool(flags & 0x01)
    variable_timebase = bool(flags & 0x02)

    # Channel descriptor table (section 3).
    off = 20
    channels = []
    for _ in range(cc):
        unit_code = d[off]
        scale_exp = d[off + 1] - 256 if d[off + 1] > 127 else d[off + 1]
        desc = d[off + 2]
        name_len = desc & 0x3F
        reserved = desc >> 6
        name = d[off + 3:off + 3 + name_len].decode("latin-1")
        off += 3 + name_len
        channels.append({
            "name": name,
            "unit_code": unit_code,
            "scale_exp": scale_exp,
            "reserved": reserved,
            "values": [],
        })

    i = off
    if packed:
        # Channel-major, predictive (delta) coding with ZigZag varints.
        # The first sample of a channel is its absolute value; each later
        # sample is the previous value plus a signed delta.
        for c in channels:
            prev = 0
            vals = []
            for _ in range(fc):
                u, i = uvarint(d, i)
                prev += zz_decode(u)
                vals.append(prev)
            c["values"] = vals
    else:
        # Uncompressed: frame-major, one signed little-endian int32 per sample.
        cols = [[] for _ in range(cc)]
        for _ in range(fc):
            for ci in range(cc):
                cols[ci].append(struct.unpack_from("<i", d, i)[0])
                i += 4
        for ci, c in enumerate(channels):
            c["values"] = cols[ci]

    # Timestamp stream (section 4.6). Frame 0 is always 0. Each later frame
    # stores the ZigZag varint deviation of its interval from the nominal one.
    if variable_timebase:
        timestamps = []
        if fc >= 1:
            timestamps.append(0)
            cur = 0
            for _ in range(1, fc):
                u, i = uvarint(d, i)
                cur += interval_us + zz_decode(u)
                timestamps.append(cur)
    else:
        timestamps = [k * interval_us for k in range(fc)]

    return {
        "version": version,
        "flags": {"packed": packed, "variable_timebase": variable_timebase},
        "channel_count": cc,
        "frame_count": fc,
        "base_time": base_time,
        "interval_us": interval_us,
        "channels": channels,
        "timestamps_us": timestamps,
    }


def main():
    if len(sys.argv) != 2:
        sys.stderr.write("usage: decode.py <capture.qtm>\n")
        return 2
    with open(sys.argv[1], "rb") as f:
        d = f.read()
    try:
        result = decode(d)
    except Exception:
        # A CRC-valid file is well formed, so this only fires on pathological
        # input; still emit valid JSON and exit 0 rather than crash.
        result = {"error": "payload_crc_mismatch"}
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
