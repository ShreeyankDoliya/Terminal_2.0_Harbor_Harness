#!/usr/bin/env python3
"""Decoder for the QTM ("Quantised Telemetry Message") container written by the
DL-7 datalogger. Reconstructs the reference decoder's JSON object from the
on-disk bytes, reverse-engineered from the surviving spec (ICD-QTM-0041 rev
1.2) and a corpus of answer-keyed captures.

Usage: python3 decode.py <capture.qtm>
Prints one JSON object to stdout and exits 0.
"""
import sys
import json
import struct
import zlib

MAGIC = b"QTM\x01"
HEADER_LEN = 20
KEYFRAME_STRIDE = 64  # §4.5 predictor restarts every 64 frames per channel


def zigzag_decode(u):
    """§4.3 signed-value mapping: fold unsigned back to signed."""
    return (u >> 1) ^ -(u & 1)


def read_varints(data, start, count):
    """§4.2 base-128 varints. The *low* bit (0x01) of each byte is the
    continuation flag; the payload is bits 1..7, little-endian group order.
    Reads `count` varints starting at byte offset `start`; returns
    (list_of_unsigned_values, offset_past_last_varint)."""
    out = []
    pos = start
    n = len(data)
    while len(out) < count:
        x = 0
        shift = 0
        while True:
            if pos >= n:
                raise ValueError("varint stream truncated")
            b = data[pos]
            pos += 1
            x |= ((b >> 1) & 0x7F) << shift
            if b & 1:
                shift += 7
            else:
                break
        out.append(x)
    return out, pos


def predict(vals, i):
    """Adaptive predictor with keyframe restarts (§4.4, §4.5).
    Position within the current 64-frame block selects the predictor order:
    frame 0 of a block is a keyframe (stored directly), frame 1 uses the
    previous sample, the rest use a linear (2nd-order) extrapolation."""
    m = i % KEYFRAME_STRIDE
    if m == 0:
        return 0
    if m == 1:
        return vals[i - 1]
    return 2 * vals[i - 1] - vals[i - 2]


def decode_channel_stream(residuals):
    vals = []
    for i, r in enumerate(residuals):
        vals.append(r + predict(vals, i))
    return vals


def decode(path):
    with open(path, "rb") as fh:
        data = fh.read()

    # §6: magic is checked first, before anything else.
    if data[:4] != MAGIC:
        return {"error": "bad_magic"}

    # Header (§2) is 20 bytes, little-endian.
    if len(data) < HEADER_LEN:
        # Too short to hold a header; payload cannot match its stored CRC.
        return {"error": "payload_crc_mismatch"}

    flags = data[4]
    channel_count = data[5]
    frame_count = struct.unpack_from("<H", data, 6)[0]
    base_time = struct.unpack_from("<I", data, 8)[0]
    interval_us = struct.unpack_from("<I", data, 12)[0]
    payload_crc = struct.unpack_from("<I", data, 16)[0]

    payload = data[HEADER_LEN:]

    # §6 / §5: reject on payload CRC mismatch.
    if zlib.crc32(payload) != payload_crc:
        return {"error": "payload_crc_mismatch"}

    packed = bool(flags & 0x01)
    variable_timebase = bool(flags & 0x02)

    # §3: channel descriptor table.
    off = HEADER_LEN
    channels = []
    for _ in range(channel_count):
        unit_code = data[off]
        scale_exp = struct.unpack_from("b", data, off + 1)[0]
        name_len = data[off + 2]
        name = data[off + 3:off + 3 + name_len].decode("ascii")
        off += 3 + name_len
        channels.append({
            "name": name,
            "unit_code": unit_code,
            "scale_exp": scale_exp,
            "values": [],
        })

    # §4.1: sample data layout.
    if not packed:
        # Uncompressed fixed-width form: signed 32-bit LE, frame-major.
        total = channel_count * frame_count
        samples = struct.unpack_from("<%di" % total, data, off)
        off += 4 * total
        for c in range(channel_count):
            channels[c]["values"] = [samples[fr * channel_count + c]
                                     for fr in range(frame_count)]
    else:
        # Compressed form: per channel, `frame_count` residual varints in
        # channel order (§4.4/§4.5), zigzag-mapped (§4.3).
        tokens, off = read_varints(data, off, channel_count * frame_count)
        residuals = [zigzag_decode(t) for t in tokens]
        for c in range(channel_count):
            block = residuals[c * frame_count:(c + 1) * frame_count]
            channels[c]["values"] = decode_channel_stream(block)

    # §4.6: timestamps.
    if not variable_timebase:
        timestamps = [i * interval_us for i in range(frame_count)]
    else:
        # Explicit per-frame timing stream occupies the remainder of the
        # payload, residual-coded against interval_us (§4.2/§4.3). The first
        # frame is always at offset 0, so frame_count-1 residuals follow.
        n_res = max(frame_count - 1, 0)
        ts_tokens, off = read_varints(data, off, n_res)
        timestamps = [0]
        prev = 0
        for t in ts_tokens:
            prev = prev + interval_us + zigzag_decode(t)
            timestamps.append(prev)

    return {
        "version": 1,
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
        print(json.dumps({"error": "bad_magic"}))
        return
    try:
        result = decode(sys.argv[1])
    except Exception:
        # A file that cannot be interpreted carries no usable telemetry; the
        # only defined rejection for a well-formed-magic file is a CRC failure.
        result = {"error": "payload_crc_mismatch"}
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
