import sys
import json
import struct
import zlib


def zz_encode(v):
    return (v << 1) if v >= 0 else (((-v) << 1) - 1)


def write_varint(u):
    out = bytearray()
    while True:
        byte = (u & 0x7F) << 1
        u >>= 7
        if u:
            out.append(byte | 1)
        else:
            out.append(byte)
            break
    return bytes(out)


def write_zzvarint(v):
    return write_varint(zz_encode(v))


def encode(doc):
    flags = 0
    if doc["flags"]["packed"]:
        flags |= 0x01
    if doc["flags"]["variable_timebase"]:
        flags |= 0x02
    packed = bool(flags & 0x01)
    variable_timebase = bool(flags & 0x02)

    channel_count = doc["channel_count"]
    frame_count = doc["frame_count"]
    base_time = doc["base_time"]
    interval_us = doc["interval_us"]
    channels = doc["channels"]

    payload = bytearray()

    # Channel descriptor table.
    for ch in channels:
        name = ch["name"].encode("ascii")
        payload.append(ch["unit_code"] & 0xFF)
        payload.append(ch["scale_exp"] & 0xFF)
        payload.append(((ch["reserved"] & 0x03) << 6) | (len(name) & 0x3F))
        payload += name

    if not packed:
        # Uncompressed: frame-major i32 LE.
        for f in range(frame_count):
            for ch in channels:
                payload += struct.pack("<I", ch["values"][f] & 0xFFFFFFFF)
    else:
        # Packed: channel-major zigzag varints.
        for ch in channels:
            values = ch["values"]
            if (ch["reserved"] & 0x02):
                for v in values:
                    payload += write_zzvarint(v)
            else:
                prev = 0
                for k, v in enumerate(values):
                    d = v if k == 0 else v - prev
                    prev = v
                    payload += write_zzvarint(d)
        if variable_timebase:
            ts = doc["timestamps_us"]
            for k in range(frame_count - 1):
                delta = (ts[k + 1] - ts[k]) - interval_us
                payload += write_zzvarint(delta)

    payload_crc = zlib.crc32(bytes(payload)) & 0xFFFFFFFF

    header = bytearray()
    header += b"QTM\x01"
    header.append(flags & 0xFF)
    header.append(channel_count & 0xFF)
    header += struct.pack("<H", frame_count & 0xFFFF)
    header += struct.pack("<I", base_time & 0xFFFFFFFF)
    header += struct.pack("<I", interval_us & 0xFFFFFFFF)
    header += struct.pack("<I", payload_crc)

    return bytes(header) + bytes(payload)


def main():
    in_path = sys.argv[1]
    out_path = sys.argv[2]
    with open(in_path, "r") as f:
        doc = json.load(f)
    data = encode(doc)
    with open(out_path, "wb") as f:
        f.write(data)


if __name__ == "__main__":
    main()
