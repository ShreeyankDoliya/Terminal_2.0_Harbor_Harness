#!/usr/bin/env python3
"""Decoder for the QTM ("Quantised Telemetry Message") container written by the
DL-7 datalogger. Reconstructed from surviving sample captures and the redacted
ICD-QTM-0041 v1.2 specification.

Invoked as:  python3 decode.py <capture.qtm>
Prints one JSON object to stdout and exits 0.
"""
import sys
import json
import struct
import zlib

MAGIC = b"\x51\x54\x4D\x01"  # "QTM" + 0x01

PACKED = 0x01
VARIABLE_TIMEBASE = 0x02


class BadData(Exception):
    """Raised when the payload cannot be interpreted (e.g. truncated)."""


def read_varint(buf, pos):
    """Byte-oriented base-128 varint (§4.2).

    Continuation flag lives in bit 0 (LSB); the 7 data bits are the upper bits
    of each byte; groups are little-endian.  Returns (value, new_pos).
    """
    shift = 0
    val = 0
    while True:
        if pos >= len(buf):
            raise BadData("varint ran off end of payload")
        byte = buf[pos]
        pos += 1
        val |= (byte >> 1) << shift
        shift += 7
        if byte & 1 == 0:
            break
    return val, pos


def unzigzag(u):
    """Signed value mapping (§4.3): fold unsigned back to signed."""
    return (u >> 1) ^ -(u & 1)


def read_signed_varint(buf, pos):
    u, pos = read_varint(buf, pos)
    return unzigzag(u), pos


# Predictor state is reset at a fixed frame stride (§4.5) so a reader can begin
# decoding a channel partway through the capture.  Observed to be 64: field
# captures show a stored-direct keyframe at frames 64/128/192/... in every
# channel simultaneously, and reconstruction is only continuous across those
# frames when the predictor restarts there.
KEYFRAME_STRIDE = 64


def reconstruct(residuals):
    """Undo predictive coding (§4.4) with keyframe restarts (§4.5).

    At each keyframe (frame 0 and every KEYFRAME_STRIDE thereafter) the sample
    is stored directly.  The first frame after a keyframe is a first-order
    residual (prediction = previous sample); every later frame within the block
    is second-order (prediction = 2*prev - prevprev).  A block never predicts
    across a keyframe boundary, which is what makes random access possible.
    """
    out = []
    for i, r in enumerate(residuals):
        phase = i % KEYFRAME_STRIDE
        if phase == 0:
            pred = 0                              # keyframe: stored directly
        elif phase == 1:
            pred = out[i - 1]                     # first-order
        else:
            pred = 2 * out[i - 1] - out[i - 2]    # second-order
        out.append(pred + r)
    return out


def decode(data):
    # --- header (§2), exactly 20 bytes -------------------------------------
    if len(data) < 20 or data[:4] != MAGIC:
        return {"error": "bad_magic"}

    flags = data[4]
    channel_count = data[5]
    frame_count = struct.unpack_from("<H", data, 6)[0]
    base_time = struct.unpack_from("<I", data, 8)[0]
    interval_us = struct.unpack_from("<I", data, 12)[0]
    payload_crc = struct.unpack_from("<I", data, 16)[0]
    payload = data[20:]

    # --- integrity (§5/§6) -------------------------------------------------
    if zlib.crc32(payload) != payload_crc:
        return {"error": "payload_crc_mismatch"}

    packed = bool(flags & PACKED)
    variable_timebase = bool(flags & VARIABLE_TIMEBASE)

    # --- channel descriptor table (§3) -------------------------------------
    pos = 0
    descriptors = []
    for _ in range(channel_count):
        if pos + 3 > len(payload):
            raise BadData("descriptor table truncated")
        unit_code = payload[pos]
        scale_exp = struct.unpack_from("<b", payload, pos + 1)[0]  # signed i8
        name_len = payload[pos + 2]
        pos += 3
        if pos + name_len > len(payload):
            raise BadData("descriptor name truncated")
        name = payload[pos:pos + name_len].decode("ascii")
        pos += name_len
        descriptors.append((unit_code, scale_exp, name))

    # --- sample data (§4.1) ------------------------------------------------
    channel_values = []
    if not packed:
        # Uncompressed fixed-width form: frame-major interleaved int32 LE.
        need = channel_count * frame_count * 4
        if pos + need > len(payload):
            raise BadData("uncompressed sample block truncated")
        flat = struct.unpack_from("<%di" % (channel_count * frame_count),
                                   payload, pos)
        pos += need
        for c in range(channel_count):
            channel_values.append(list(flat[c::channel_count]))
    else:
        # Compressed form: each channel stored contiguously, residual-coded.
        for _ in range(channel_count):
            residuals = []
            for _f in range(frame_count):
                v, pos = read_signed_varint(payload, pos)
                residuals.append(v)
            channel_values.append(reconstruct(residuals))

    # --- timestamps (§4.6) -------------------------------------------------
    if not variable_timebase:
        timestamps = [i * interval_us for i in range(frame_count)]
    else:
        timestamps = [0] if frame_count else []
        t = 0
        for _ in range(frame_count - 1):
            r, pos = read_signed_varint(payload, pos)
            t += interval_us + r
            timestamps.append(t)

    channels = []
    for (unit_code, scale_exp, name), values in zip(descriptors, channel_values):
        channels.append({
            "name": name,
            "unit_code": unit_code,
            "scale_exp": scale_exp,
            "values": values,
        })

    return {
        "version": data[3],
        "flags": {"packed": packed, "variable_timebase": variable_timebase},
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
        return 0
    try:
        with open(sys.argv[1], "rb") as f:
            data = f.read()
    except OSError:
        print(json.dumps({"error": "bad_magic"}))
        return 0
    try:
        result = decode(data)
    except BadData:
        # A structurally damaged payload that nonetheless passed magic+CRC is
        # vanishingly unlikely, but never crash: report it as unreadable.
        result = {"error": "payload_crc_mismatch"}
    except Exception:
        result = {"error": "payload_crc_mismatch"}
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
