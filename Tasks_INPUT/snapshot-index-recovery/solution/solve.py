"""Reference decoder + encoder for the SNIDX v1 container format.

This single file installs itself at both ``/app/decode.py`` and
``/app/encode.py`` (see ``solve.sh``). It dispatches on argument count:

    python3 solve.py <capture.snidx>          -> decode  (JSON to stdout, exit 0)
    python3 solve.py <doc.json> <output.snidx> -> encode (bytes to file, exit 0)

The runtime environment is Python 3.12 with only the standard library,
matching the constraint stated in the agent's instruction.md. The agent's
version of the file will have no access to /app/data or /tests/ at run
time; this reference implementation obeys the same constraint.
"""

from __future__ import annotations

import json
import struct
import sys
import zlib

MAGIC = b"SNIDX"
VERSION = 1
HEADER_SIZE = 16
TRAILER_SIZE = 4
FLAG_HAS_TARGETS = 0x01
FLAG_PACKED = 0x02
KIND_FILE = 0
KIND_DIR = 1
KIND_SYMLINK = 2
KIND_NAMES = {0: "file", 1: "dir", 2: "symlink"}
KIND_CODES = {v: k for k, v in KIND_NAMES.items()}


def decode(data: bytes) -> dict:
    if len(data) < 5 or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != VERSION:
        return {"error": "unsupported_version", "version": (data[5] if len(data) >= 6 else 0)}
    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}
    body, tail = data[:-TRAILER_SIZE], data[-TRAILER_SIZE:]
    (given_crc,) = struct.unpack("<I", tail)
    if zlib.crc32(body) & 0xFFFFFFFF != given_crc:
        return {"error": "trailer_crc_mismatch"}

    flags = data[6]
    entry_count = struct.unpack("<H", data[7:9])[0]
    base_time = struct.unpack("<I", data[9:13])[0]
    has_targets = bool(flags & FLAG_HAS_TARGETS)
    packed = bool(flags & FLAG_PACKED)

    off = HEADER_SIZE
    entries: list[dict] = []
    prev_name = b""
    for _ in range(entry_count):
        if packed:
            shared = data[off]
            suffix_len = data[off + 1]
            suffix = data[off + 2 : off + 2 + suffix_len]
            name = prev_name[:shared] + suffix
            off += 2 + suffix_len
        else:
            name_len = data[off]
            name = data[off + 1 : off + 1 + name_len]
            off += 1 + name_len
        kind_code = data[off]
        size = struct.unpack("<Q", data[off + 1 : off + 9])[0]
        mtime_off = struct.unpack("<i", data[off + 9 : off + 13])[0]
        off += 13
        target = None
        if kind_code == KIND_SYMLINK and has_targets:
            target_len = data[off]
            target = data[off + 1 : off + 1 + target_len].decode("ascii")
            off += 1 + target_len
        entries.append(
            {
                "name": name.decode("ascii"),
                "kind": KIND_NAMES[kind_code],
                "size": size,
                "mtime": base_time + mtime_off,
                "target": target,
            }
        )
        prev_name = name

    return {
        "version": VERSION,
        "flags": {"has_targets": has_targets, "packed": packed},
        "entry_count": entry_count,
        "base_time": base_time,
        "entries": entries,
    }


def _encode_tail(entry: dict, base_time: int, has_targets: bool) -> bytes:
    kind_code = KIND_CODES[entry["kind"]]
    size = int(entry["size"])
    mtime_off = int(entry["mtime"]) - base_time
    out = bytearray()
    out.append(kind_code)
    out.extend(struct.pack("<Q", size))
    out.extend(struct.pack("<i", mtime_off))
    if kind_code == KIND_SYMLINK and has_targets:
        target = (entry.get("target") or "").encode("ascii")
        out.append(len(target))
        out.extend(target)
    return bytes(out)


def encode(doc: dict) -> bytes:
    flags = 0
    if doc["flags"]["has_targets"]:
        flags |= FLAG_HAS_TARGETS
    if doc["flags"]["packed"]:
        flags |= FLAG_PACKED
    entries = doc["entries"]
    base_time = int(doc["base_time"])
    body = bytearray()
    body.extend(MAGIC)
    body.append(VERSION)
    body.append(flags)
    body.extend(struct.pack("<H", len(entries)))
    body.extend(struct.pack("<I", base_time))
    body.extend(b"\x00\x00\x00")

    has_targets = bool(flags & FLAG_HAS_TARGETS)
    packed = bool(flags & FLAG_PACKED)
    prev_name = b""
    for i, entry in enumerate(entries):
        name = entry["name"].encode("ascii")
        if packed:
            shared = 0
            if i > 0:
                limit = min(len(name), len(prev_name), 255)
                while shared < limit and name[shared] == prev_name[shared]:
                    shared += 1
            suffix = name[shared:]
            body.append(shared)
            body.append(len(suffix))
            body.extend(suffix)
        else:
            body.append(len(name))
            body.extend(name)
        body.extend(_encode_tail(entry, base_time, has_targets))
        prev_name = name

    trailer = zlib.crc32(bytes(body)) & 0xFFFFFFFF
    body.extend(struct.pack("<I", trailer))
    return bytes(body)


def main() -> int:
    if len(sys.argv) == 2:
        with open(sys.argv[1], "rb") as fh:
            data = fh.read()
        sys.stdout.write(json.dumps(decode(data)))
        sys.stdout.write("\n")
        return 0
    if len(sys.argv) == 3:
        with open(sys.argv[1], "r") as fh:
            doc = json.load(fh)
        with open(sys.argv[2], "wb") as fh:
            fh.write(encode(doc))
        return 0
    sys.stderr.write("usage: solve.py <capture.snidx>  |  solve.py <doc.json> <output.snidx>\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
