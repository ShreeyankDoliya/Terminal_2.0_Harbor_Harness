import sys
import json
import struct
import zlib


def zz_decode(u):
    return (u >> 1) ^ -(u & 1)


def read_varints(b, count):
    """Read `count` LSB-continuation base-128 varints from b starting at 0.
    Returns (list_of_signed_values, bytes_consumed)."""
    vals = []
    i = 0
    n = len(b)
    for _ in range(count):
        res = 0
        sh = 0
        while True:
            if i >= n:
                raise ValueError("varint overrun")
            x = b[i]
            i += 1
            res |= (x >> 1) << sh
            sh += 7
            if x & 1 == 0:
                break
        vals.append(zz_decode(res))
    return vals, i


def decode(data):
    # Section 6: magic is checked first.
    if data[:4] != b"QTM\x01":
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

    # --- Channel descriptor table ---
    off = 0
    descriptors = []
    for _ in range(channel_count):
        unit_code = payload[off]
        scale_exp = payload[off + 1]
        if scale_exp >= 128:
            scale_exp -= 256
        db = payload[off + 2]
        name_len = db & 0x3F
        reserved = db >> 6
        name = payload[off + 3:off + 3 + name_len].decode("ascii")
        off += 3 + name_len
        descriptors.append((name, unit_code, scale_exp, reserved))

    body = payload[off:]

    channels = []
    if not packed:
        # Uncompressed layout: frame-major i32 LE.
        cols = [[] for _ in range(channel_count)]
        p = 0
        for _ in range(frame_count):
            for c in range(channel_count):
                v = struct.unpack_from("<i", body, p)[0]
                p += 4
                cols[c].append(v)
        for c, (name, uc, se, res) in enumerate(descriptors):
            channels.append({
                "name": name, "unit_code": uc, "scale_exp": se,
                "reserved": res, "values": cols[c],
            })
        timestamps = [i * interval_us for i in range(frame_count)]
    else:
        # Packed layout: channel-major zigzag varints.
        need = channel_count * frame_count + (frame_count - 1 if variable_timebase else 0)
        allvals, _consumed = read_varints(body, need)
        idx = 0
        for (name, uc, se, res) in descriptors:
            seg = allvals[idx:idx + frame_count]
            idx += frame_count
            if res & 0x02:
                values = list(seg)
            else:
                values = []
                acc = 0
                for k, d in enumerate(seg):
                    acc = d if k == 0 else acc + d
                    values.append(acc)
            channels.append({
                "name": name, "unit_code": uc, "scale_exp": se,
                "reserved": res, "values": values,
            })
        if variable_timebase:
            stream = allvals[idx:idx + (frame_count - 1)]
            timestamps = [0]
            t = 0
            for k in range(frame_count - 1):
                t = t + interval_us + stream[k]
                timestamps.append(t)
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
    path = sys.argv[1]
    with open(path, "rb") as f:
        data = f.read()
    obj = decode(data)
    sys.stdout.write(json.dumps(obj))
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
