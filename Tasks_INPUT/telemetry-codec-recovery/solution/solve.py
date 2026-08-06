"""Reference QTM v1 codec. One argument decodes a capture; two encode a document."""

from __future__ import annotations

import json
import struct
import sys
import zlib

MAGIC = b"QTM\x01"
HEADER_SIZE = 20
KEYFRAME_INTERVAL = 64


def predict(values: list[int], i: int, order: int) -> int:
    offset = i % KEYFRAME_INTERVAL
    if order == 2 or offset == 0:
        return 0
    if order == 1 or offset == 1:
        return values[i - 1]
    return 2 * values[i - 1] - values[i - 2]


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


def read_stream(buf: bytes, pos: int, count: int, order: int) -> tuple[list[int], int]:
    values: list[int] = []
    for i in range(count):
        raw, pos = read_varint(buf, pos)
        values.append(predict(values, i, order) + unzigzag(raw))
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
        descriptor = payload[pos + 2]
        reserved = descriptor >> 6
        name_len = descriptor & 0x3F
        pos += 3
        name = payload[pos : pos + name_len].decode("ascii")
        pos += name_len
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
        for channel in channels:
            channel["values"], pos = read_stream(
                payload, pos, frame_count, channel["reserved"]
            )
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


def put_varint(out: bytearray, n: int) -> None:
    while True:
        chunk = n & 0x7F
        n >>= 7
        if n:
            out.append((chunk << 1) | 1)
        else:
            out.append(chunk << 1)
            return


def zigzag(n: int) -> int:
    return (n << 1) if n >= 0 else ((-n << 1) - 1)


def encode(doc: dict) -> bytes:
    flags = 0
    if doc["flags"]["packed"]:
        flags |= 0x01
    if doc["flags"]["variable_timebase"]:
        flags |= 0x02

    channels = doc["channels"]
    frame_count = doc["frame_count"]
    payload = bytearray()

    for channel in channels:
        name = channel["name"].encode("ascii")
        payload.append(channel["unit_code"] & 0xFF)
        payload.append(channel["scale_exp"] & 0xFF)
        payload.append(((channel["reserved"] & 0x03) << 6) | len(name))
        payload += name

    if doc["flags"]["packed"]:
        for channel in channels:
            values = channel["values"]
            order = channel["reserved"]
            for i, value in enumerate(values):
                put_varint(payload, zigzag(value - predict(values, i, order)))
    else:
        for i in range(frame_count):
            for channel in channels:
                payload += struct.pack("<i", channel["values"][i])

    if doc["flags"]["variable_timebase"]:
        timestamps = doc["timestamps_us"]
        interval = doc["interval_us"]
        for i in range(1, frame_count):
            put_varint(payload, zigzag((timestamps[i] - timestamps[i - 1]) - interval))

    crc = zlib.crc32(bytes(payload)) & 0xFFFFFFFF
    header = MAGIC + bytes([flags, len(channels)]) + struct.pack(
        "<HIII", frame_count, doc["base_time"], doc["interval_us"], crc
    )
    return bytes(header) + bytes(payload)


def main() -> int:
    if len(sys.argv) == 3:
        with open(sys.argv[1], "r", encoding="utf-8") as handle:
            doc = json.load(handle)
        with open(sys.argv[2], "wb") as handle:
            handle.write(encode(doc))
        return 0

    with open(sys.argv[1], "rb") as handle:
        data = handle.read()
    sys.stdout.write(json.dumps(decode(data)))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
