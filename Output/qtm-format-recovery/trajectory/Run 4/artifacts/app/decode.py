#!/usr/bin/env python3
"""Decoder for the QTM ("Quantised Telemetry Message") container written by the
DL-7 datalogger. See ICD-QTM-0041 rev 1.2. The payload chapter of the spec was
redacted; the layout below was reverse-engineered from reference captures.

Payload facts recovered:
  * varint (spec 4.2/4.3): little-endian base-128, but the CONTINUATION flag is
    the LOW bit of each byte and the 7 data bits are the HIGH bits. The assembled
    unsigned value is zigzag-decoded to signed.
  * unpacked layout (PACKED clear): frame-major i32 LE grid, one i32 per channel
    per frame.
  * packed layout (PACKED set): channel-major run of varints, one residual per
    frame. Predictor is second-order (linear extrapolation): frame 0 stores the
    raw sample; frame 1 stores value-prev; later frames store value-(2*prev-prev2).
    Predictor state resets every 64 frames (spec 4.5 keyframe stride); at each
    restart the raw sample is stored and the two frames after it fall back to
    order-1 then order-2.
  * timestamp stream (spec 4.6, VARIABLE_TIMEBASE set): follows the last channel's
    sample data, occupies the rest of the payload. frame_count-1 varint residuals
    coded against the nominal interval: ts[i] = ts[i-1] + interval_us + residual.
"""

import sys
import json
import struct
import zlib

MAGIC = b"QTM\x01"
KEYFRAME_STRIDE = 64


def decode_varints(buf):
    """Decode a byte buffer of concatenated signed varints (spec 4.2 + 4.3)."""
    out = []
    num = 0
    shift = 0
    for byte in buf:
        num |= (byte >> 1) << shift
        shift += 7
        if byte & 1 == 0:
            out.append((num >> 1) ^ -(num & 1))  # un-zigzag
            num = 0
            shift = 0
    return out


def reconstruct_packed(residuals):
    """Reconstruct one channel's samples from second-order residuals with a
    keyframe restart every KEYFRAME_STRIDE frames."""
    v = []
    for i, r in enumerate(residuals):
        phase = i % KEYFRAME_STRIDE
        if phase == 0:
            v.append(r)                       # keyframe: raw sample
        elif phase == 1:
            v.append(v[-1] + r)               # order-1 prediction
        else:
            v.append(2 * v[-1] - v[-2] + r)   # order-2 (linear) prediction
    return v


def decode(data):
    # ---- Section 6 error handling: magic first, then payload CRC ----
    if data[:4] != MAGIC:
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

    # ---- Section 3: channel descriptor table ----
    descriptors = []
    off = 0
    for _ in range(channel_count):
        unit_code = payload[off]
        scale_exp = payload[off + 1]
        if scale_exp >= 128:
            scale_exp -= 256  # signed i8
        name_len = payload[off + 2]
        name = payload[off + 3:off + 3 + name_len].decode("ascii")
        off += 3 + name_len
        descriptors.append((unit_code, scale_exp, name))

    # ---- Section 4: sample data ----
    channel_values = []
    if not packed:
        # Frame-major uncompressed i32 LE grid.
        grid = struct.unpack_from("<%di" % (channel_count * frame_count), payload, off)
        off += channel_count * frame_count * 4
        for ci in range(channel_count):
            channel_values.append([grid[fi * channel_count + ci] for fi in range(frame_count)])
    else:
        # Channel-major run of varints, then predictive decode per channel.
        remainder = decode_varints(payload[off:])
        for ci in range(channel_count):
            seg = remainder[ci * frame_count:(ci + 1) * frame_count]
            channel_values.append(reconstruct_packed(seg))
        # In packed mode the timestamp stream shares the varint run: it is the
        # tail after all channel residuals.
        ts_residuals = remainder[channel_count * frame_count:]

    # ---- Section 4.6: timestamps ----
    if variable_timebase:
        if packed:
            residuals = ts_residuals
        else:
            residuals = decode_varints(payload[off:])
        timestamps = [0]
        for k in range(frame_count - 1):
            residual = residuals[k] if k < len(residuals) else 0
            timestamps.append(timestamps[-1] + interval_us + residual)
    else:
        timestamps = [i * interval_us for i in range(frame_count)]

    channels = []
    for (unit_code, scale_exp, name), values in zip(descriptors, channel_values):
        channels.append({
            "name": name,
            "unit_code": unit_code,
            "scale_exp": scale_exp,
            "values": values,
        })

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
    with open(path, "rb") as fh:
        data = fh.read()
    try:
        result = decode(data)
    except Exception:
        # A damaged file that slips past the CRC check still must not crash.
        result = {"error": "payload_crc_mismatch"}
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
