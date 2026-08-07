from __future__ import annotations

import json
import struct
import sys
import zlib

MAGIC = {{MAGIC_ASCII}}
VERSION = {{VERSION_NUM}}
HEADER_SIZE = 7
TRAILER_SIZE = 4


def decode(data: bytes) -> dict:
    if len(data) < 5 or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != VERSION:
        return {"error": "unsupported_version", "version": (data[5] if len(data) >= 6 else 0)}
    if len(data) < HEADER_SIZE + 2 + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}
    body = data[:-TRAILER_SIZE]
    (given_crc,) = struct.unpack("<I", data[-TRAILER_SIZE:])
    if zlib.crc32(body) & 0xFFFFFFFF != given_crc:
        return {"error": "trailer_crc_mismatch"}

    off = HEADER_SIZE
    (entry_count,) = struct.unpack("<H", data[off : off + 2])
    off += 2
    entries = []
    for _ in range(entry_count):
        key_len = data[off]
        off += 1
        key = data[off : off + key_len].decode("ascii")
        off += key_len
        (value,) = struct.unpack("<i", data[off : off + 4])
        off += 4
        entries.append({"key": key, "value": value})
    return {"version": VERSION, "entry_count": entry_count, "entries": entries}


def main() -> int:
    with open(sys.argv[1], "rb") as fh:
        result = decode(fh.read())
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
