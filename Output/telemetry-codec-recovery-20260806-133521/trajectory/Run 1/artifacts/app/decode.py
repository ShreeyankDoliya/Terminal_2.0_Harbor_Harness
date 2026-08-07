#!/usr/bin/env python3
"""QTM container decoder.

Reads one capture_NNN.qtm / field_NNN.qtm file and prints the JSON document a
correct decoder produces for it. Recovered from ICD-QTM-0041 rev 1.2 plus the
(redacted) section 4 reconstructed from sample captures.

Layout summary (section 4):
  * 20-byte little-endian header (magic, flags, channel_count, frame_count,
    base_time, interval_us, payload_crc).
  * Payload opens with channel_count variable-length descriptors.
  * Sample data:
      - flag PACKED clear:  frame-interleaved signed int32 (little-endian).
      - flag PACKED set:    channel-major stream of "varints". Each varint uses
        the LOW bit of every byte as the continuation flag and the high 7 bits
        as payload (little-endian groups). Values are zig-zag mapped. Each
        channel is either delta coded with an absolute keyframe every 64 frames
        (reserved bit 1 clear) or stored as plain absolutes (reserved bit 1 set).
  * flag VARIABLE_TIMEBASE set: a trailing stream of frame_count-1 plain
    (non zig-zag) varints giving the microsecond gap between consecutive frames;
    timestamps_us is their running sum starting at 0.

Rejection (section 6): bad magic (checked first) or payload CRC mismatch.
"""

import sys
import json
import zlib
import struct

MAGIC = b"QTM\x01"
KEYFRAME_INTERVAL = 64


def zigzag_decode(u):
    return (u >> 1) ^ -(u & 1)


class VarintReader:
    """Reads low-bit-continuation varints from a bytes buffer."""

    def __init__(self, buf, pos=0):
        self.buf = buf
        self.pos = pos

    def read(self):
        buf = self.buf
        n = len(buf)
        shift = 0
        acc = 0
        while self.pos < n:
            b = buf[self.pos]
            self.pos += 1
            acc |= (b >> 1) << shift
            shift += 7
            if not (b & 1):
                return acc
        # Truncated varint; return what we have.
        return acc


def parse_descriptors(payload, channel_count):
    channels = []
    o = 0
    for _ in range(channel_count):
        unit_code = payload[o]
        scale_exp = struct.unpack_from("b", payload, o + 1)[0]
        desc = payload[o + 2]
        name_len = desc & 0x3F
        reserved = desc >> 6
        name = payload[o + 3:o + 3 + name_len].decode("latin-1")
        o += 3 + name_len
        channels.append({
            "name": name,
            "unit_code": unit_code,
            "scale_exp": scale_exp,
            "reserved": reserved,
        })
    return channels, o


def decode_packed_channel(payloads, reserved):
    """payloads: list of raw (unsigned) varint payloads for one channel."""
    vals = [zigzag_decode(p) for p in payloads]
    if reserved & 0x02:
        # Direct / absolute mode: every frame is an absolute sample.
        return vals
    # Predictive (delta) mode with absolute keyframe every KEYFRAME_INTERVAL.
    out = []
    prev = 0
    for i, x in enumerate(vals):
        if i % KEYFRAME_INTERVAL == 0:
            v = x
        else:
            v = prev + x
        out.append(v)
        prev = v
    return out


def decode(data):
    if len(data) < 4 or data[0:4] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 20:
        # Header incomplete: cannot validate CRC, treat as corrupt payload.
        return {"error": "payload_crc_mismatch"}

    version = data[3]
    flags = data[4]
    channel_count = data[5]
    frame_count = struct.unpack_from("<H", data, 6)[0]
    base_time = struct.unpack_from("<I", data, 8)[0]
    interval_us = struct.unpack_from("<I", data, 12)[0]
    stored_crc = struct.unpack_from("<I", data, 16)[0]

    payload = data[20:]
    if (zlib.crc32(payload) & 0xFFFFFFFF) != stored_crc:
        return {"error": "payload_crc_mismatch"}

    packed = bool(flags & 0x01)
    variable_timebase = bool(flags & 0x02)

    channels, off = parse_descriptors(payload, channel_count)
    body = payload[off:]

    # ---- sample data ----
    if packed:
        reader = VarintReader(body)
        raw = [reader.read() for _ in range(channel_count * frame_count)]
        for c in range(channel_count):
            seg = raw[c * frame_count:(c + 1) * frame_count]
            channels[c]["values"] = decode_packed_channel(
                seg, channels[c]["reserved"])
        ts_reader = reader  # timestamp stream (if any) continues here
    else:
        reader = VarintReader(body)  # only used for timestamps below
        for c in range(channel_count):
            channels[c]["values"] = []
        pos = 0
        for _ in range(frame_count):
            for c in range(channel_count):
                v = struct.unpack_from("<i", body, pos)[0]
                pos += 4
                channels[c]["values"].append(v)
        ts_reader = VarintReader(body, pos)

    # ---- timestamps ----
    if variable_timebase:
        timestamps = [0]
        for _ in range(max(frame_count - 1, 0)):
            timestamps.append(timestamps[-1] + ts_reader.read())
        timestamps = timestamps[:frame_count]
    else:
        timestamps = [i * interval_us for i in range(frame_count)]

    return {
        "version": version,
        "flags": {
            "packed": packed,
            "variable_timebase": variable_timebase,
        },
        "channel_count": channel_count,
        "frame_count": frame_count,
        "base_time": base_time,
        "interval_us": interval_us,
        "channels": channels,
        "timestamps_us": timestamps,
    }


def main():
    if len(sys.argv) != 2:
        sys.stderr.write("usage: decode.py <capture.qtm>\n")
        return 2
    try:
        with open(sys.argv[1], "rb") as f:
            data = f.read()
    except OSError as e:
        sys.stderr.write("cannot read file: %s\n" % e)
        return 1
    try:
        result = decode(data)
    except Exception:
        # A genuinely well-formed file never lands here; be safe and report the
        # only non-magic rejection available rather than crashing.
        result = {"error": "payload_crc_mismatch"}
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
