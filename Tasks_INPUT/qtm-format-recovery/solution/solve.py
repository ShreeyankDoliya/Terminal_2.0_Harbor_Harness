"""Reference QTM v1 decoder."""

from __future__ import annotations

import json
import struct
import sys
import zlib

MAGIC = b"QTM\x01"
HEADER_SIZE = 20
KEYFRAME_INTERVAL = 64


def read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        byte = buf[pos]
        pos += 1
        result |= (byte >> 1) << shift
        shift += 7
        if not (byte & 1):
            return result, pos


def unzigzag(u: int) -> int:
    return (u >> 1) if not (u & 1) else -((u + 1) >> 1)


def read_stream(buf: bytes, pos: int, count: int) -> tuple[list[int], int]:
    values: list[int] = []
    for i in range(count):
        raw, pos = read_varint(buf, pos)
        residual = unzigzag(raw)
        offset = i % KEYFRAME_INTERVAL
        if offset == 0:
            values.append(residual)
        elif offset == 1:
            values.append(values[i - 1] + residual)
        else:
            values.append(2 * values[i - 1] - values[i - 2] + residual)
    return values, pos


def decode(data: bytes) -> dict:
    if len(data) < HEADER_SIZE or data[:4] != MAGIC:
        return {"error": "bad_magic"}

    flags = data[4]
    channel_count = data[5]
    frame_count, base_time, interval_us, expected_crc = struct.unpack_from("<HIII", data, 6)
    payload = data[HEADER_SIZE:]

    if (zlib.crc32(payload) & 0xFFFFFFFF) != expected_crc:
        return {"error": "payload_crc_mismatch"}

    packed = bool(flags & 0x01)
    variable_timebase = bool(flags & 0x02)

    pos = 0
    channels = []
    for _ in range(channel_count):
        unit_code = payload[pos]
        scale_exp = struct.unpack_from("<b", payload, pos + 1)[0]
        name_len = payload[pos + 2]
        pos += 3
        name = payload[pos : pos + name_len].decode("ascii")
        pos += name_len
        channels.append(
            {"name": name, "unit_code": unit_code, "scale_exp": scale_exp, "values": []}
        )

    if packed:
        for channel in channels:
            channel["values"], pos = read_stream(payload, pos, frame_count)
    else:
        columns: list[list[int]] = [[] for _ in range(channel_count)]
        for _ in range(frame_count):
            for c in range(channel_count):
                columns[c].append(struct.unpack_from("<i", payload, pos)[0])
                pos += 4
        for channel, column in zip(channels, columns):
            channel["values"] = column

    if variable_timebase:
        timestamps = [0]
        for _ in range(1, frame_count):
            raw, pos = read_varint(payload, pos)
            timestamps.append(timestamps[-1] + interval_us + unzigzag(raw))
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


def main() -> int:
    with open(sys.argv[1], "rb") as handle:
        data = handle.read()
    sys.stdout.write(json.dumps(decode(data)))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
