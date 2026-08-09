#!/usr/bin/env python3
"""SNIDX v1.0 decoder. Usage: python3 decode.py <input.snidx>"""
import sys
import json
import zlib

KIND_NAMES = {0: "file", 1: "dir", 2: "symlink"}


def emit(obj):
    sys.stdout.write(json.dumps(obj))
    sys.stdout.write("\n")


def decode(data):
    # --- Header / error paths (spec §2, §5). Order: bad_magic, then
    #     unsupported_version, then trailer_crc_mismatch. ---
    if len(data) < 5 or data[:5] != b"SNIDX":
        return {"error": "bad_magic"}
    if len(data) < 6:
        # Magic ok but no version byte -> treat as unsupported (version absent).
        return {"error": "unsupported_version", "version": 0}
    version = data[5]
    if version != 1:
        return {"error": "unsupported_version", "version": version}

    # Need at least header (16) + trailer (4).
    if len(data) < 20:
        return {"error": "trailer_crc_mismatch"}

    stored_crc = int.from_bytes(data[-4:], "little")
    calc_crc = zlib.crc32(data[:-4]) & 0xFFFFFFFF
    if stored_crc != calc_crc:
        return {"error": "trailer_crc_mismatch"}

    flags = data[6]
    has_targets = bool(flags & 0x01)
    packed = bool(flags & 0x02)
    entry_count = int.from_bytes(data[7:9], "little")
    base_time = int.from_bytes(data[9:13], "little")

    body = data[:-4]
    pos = 16
    entries = []
    prev_name = b""

    for _ in range(entry_count):
        if packed:
            prefix_len = body[pos]; pos += 1
            suffix_len = body[pos]; pos += 1
            suffix = body[pos:pos + suffix_len]; pos += suffix_len
            name = prev_name[:prefix_len] + suffix
        else:
            name_len = body[pos]; pos += 1
            name = body[pos:pos + name_len]; pos += name_len
        prev_name = name

        kind = body[pos]; pos += 1
        size = int.from_bytes(body[pos:pos + 8], "little"); pos += 8
        mtime_off = int.from_bytes(body[pos:pos + 4], "little", signed=True); pos += 4

        target = None
        if kind == 2 and has_targets:
            target_len = body[pos]; pos += 1
            target = body[pos:pos + target_len].decode("ascii"); pos += target_len

        entries.append({
            "name": name.decode("ascii"),
            "kind": KIND_NAMES.get(kind, kind),
            "size": size,
            "mtime": base_time + mtime_off,
            "target": target,
        })

    return {
        "version": version,
        "flags": {"has_targets": has_targets, "packed": packed},
        "entry_count": entry_count,
        "base_time": base_time,
        "entries": entries,
    }


def main():
    if len(sys.argv) != 2:
        sys.stderr.write("usage: decode.py <input.snidx>\n")
        return 2
    with open(sys.argv[1], "rb") as f:
        data = f.read()
    emit(decode(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
