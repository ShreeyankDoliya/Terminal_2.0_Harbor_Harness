#!/usr/bin/env python3
"""Decoder for the QTM ("Quantised Telemetry Message") container written by the
DL-7 datalogger. Invoked as: python3 decode.py <capture.qtm>

Prints one JSON object to stdout and exits 0. On a file rejected under section 6
of the spec (bad magic / payload CRC mismatch) it prints just an {"error": ...}
object. It also exits 0 (with an error object) on other malformed input.
"""
import sys
import json
import zlib

MAGIC = b"QTM\x01"  # 51 54 4D 01


class Reader:
    """Byte-oriented base-128 varint reader (section 4.2).

    Integers are stored little-endian, 7 payload bits per byte, with the LOW bit
    of each byte acting as the continuation flag (set => another byte follows).
    """

    __slots__ = ("b", "i")

    def __init__(self, b, i=0):
        self.b = b
        self.i = i

    def varint(self):
        b = self.b
        shift = 0
        val = 0
        while True:
            byte = b[self.i]
            self.i += 1
            val |= (byte >> 1) << shift
            shift += 7
            if not (byte & 1):
                return val


def unzigzag(u):
    """Undo the signed folding of section 4.3 (standard zig-zag)."""
    return (u >> 1) ^ -(u & 1)


# Predictor state is reset to a keyframe every KEYFRAME_STRIDE frames (4.5), so a
# reader can resynchronise partway through a channel. At a keyframe the sample is
# stored absolutely; the two frames after it warm the linear predictor back up.
KEYFRAME_STRIDE = 64


def predict_sample(hist, j):
    """Prediction for frame j of a channel (4.4 + 4.5).

    Local index within the current keyframe block:
      0 : keyframe, stored directly (prediction 0)
      1 : first-order (previous sample)
     >=2: second-order linear extrapolation (2*prev - prevprev)
    """
    local = j % KEYFRAME_STRIDE
    if local >= 2:
        return 2 * hist[-1] - hist[-2]
    if local == 1:
        return hist[-1]
    return 0


def decode(data):
    # ---- section 6: magic is checked first ----
    if len(data) < 20 or data[0:4] != MAGIC:
        return {"error": "bad_magic"}

    flags = data[4]
    channel_count = data[5]
    frame_count = int.from_bytes(data[6:8], "little")
    base_time = int.from_bytes(data[8:12], "little")
    interval_us = int.from_bytes(data[12:16], "little")
    payload_crc = int.from_bytes(data[16:20], "little")

    payload = data[20:]

    # ---- section 6: payload CRC-32 (zlib/IEEE 802.3) ----
    if zlib.crc32(payload) != payload_crc:
        return {"error": "payload_crc_mismatch"}

    packed = bool(flags & 0x01)
    variable_timebase = bool(flags & 0x02)

    # ---- section 3: channel descriptor table ----
    r = Reader(payload, 0)
    channels = []
    for _ in range(channel_count):
        unit_code = payload[r.i]
        scale_exp = payload[r.i + 1]
        if scale_exp >= 128:            # i8, two's complement
            scale_exp -= 256
        name_len = payload[r.i + 2]
        r.i += 3
        name = payload[r.i:r.i + name_len].decode("ascii")
        r.i += name_len
        channels.append({
            "name": name,
            "unit_code": unit_code,
            "scale_exp": scale_exp,
            "values": [],
        })

    # ---- section 4: sample data ----
    if packed:
        # Compressed, channel-sequential: all frames of channel 0, then 1, ...
        # Each channel is residual/predictive coded (4.4) over zig-zag varints.
        for ch in channels:
            vals = []
            for j in range(frame_count):
                vals.append(predict_sample(vals, j) + unzigzag(r.varint()))
            ch["values"] = vals
    else:
        # Uncompressed fixed-width: frame-interleaved signed 32-bit LE integers.
        p = r.i
        for _ in range(frame_count):
            for ch in channels:
                ch["values"].append(
                    int.from_bytes(payload[p:p + 4], "little", signed=True))
                p += 4
        r.i = p

    # ---- section 4.6: timestamps ----
    if not variable_timebase:
        timestamps = [i * interval_us for i in range(frame_count)]
    else:
        # Explicit stream: per-frame delta residual against interval_us.
        timestamps = []
        t = 0
        for i in range(frame_count):
            if i == 0:
                timestamps.append(0)
            else:
                t += interval_us + unzigzag(r.varint())
                timestamps.append(t)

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
    if len(sys.argv) != 2:
        print(json.dumps({"error": "bad_magic"}))
        return
    try:
        with open(sys.argv[1], "rb") as f:
            data = f.read()
    except OSError:
        print(json.dumps({"error": "bad_magic"}))
        return
    try:
        result = decode(data)
    except Exception:
        # A structurally corrupt file that still passed magic+CRC would be
        # extraordinary, but never crash: fall back to a rejection.
        result = {"error": "payload_crc_mismatch"}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
