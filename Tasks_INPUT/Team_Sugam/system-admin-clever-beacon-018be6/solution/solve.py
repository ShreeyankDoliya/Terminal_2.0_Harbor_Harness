"""Reference decoder/encoder for the CRONT mount-table snapshot container.

Invoked two ways:
    python3 solve.py <input.lrec>                 -> decode, print one JSON object
    python3 solve.py <document.json> <output.lrec> -> encode, byte-identical rebuild

Standard library only.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import struct
import sys
import zlib

MAGIC = b"CRONT"
VERSION = 2
HEADER_SIZE = 16
TRAILER_SIZE = 4

FLAG_HAS_OPTIONS = 0x01
FLAG_PACKED = 0x02
FLAG_HAS_FSCK = 0x04
FLAG_ROT_INODE = 0x08
FLAG_MTIME_CHAIN = 0x10
FLAG_MP_TABLE = 0x20

# ROT_INODE keystream label (§5.3, redacted). The per-record 64-bit mask is an
# HMAC-SHA256 keyed on the segment's base_time; the message binds the record's
# own decoded size_bytes, its 0-based index, AND a rolling chain word that folds
# in the PREVIOUS record's plaintext inode. The mask therefore cannot be undone
# from one record in isolation: it depends on the decoded inode of the record
# before it (chain seed 0 for the first record).
_INODE_KEY_LABEL = b"CRONT-inode-v2"


def _inode_key(base_time: int, size_bytes: int, idx: int, chain: int) -> int:
    key = struct.pack("<I", base_time & 0xFFFFFFFF)
    msg = _INODE_KEY_LABEL + struct.pack(
        "<QQQ", size_bytes & 0xFFFFFFFFFFFFFFFF, idx & 0xFFFFFFFFFFFFFFFF, chain & 0xFFFFFFFFFFFFFFFF
    )
    digest = hmac.new(key, msg, hashlib.sha256).digest()
    return struct.unpack("<Q", digest[:8])[0]


# MP_TABLE sliding window (§4, redacted). Under FLAG_MP_TABLE the mount_point is
# a back-reference into a segment-wide table, but only the last INTERN_WINDOW
# live entries are addressable: an index of 0 introduces a new inline string
# (appended to the table), a non-zero index i resolves to table[window_base+i-1]
# where window_base = max(0, len(table) - INTERN_WINDOW). Strings that scroll out
# of the window are re-emitted inline as fresh entries.
INTERN_WINDOW = 6


class _MpTable:
    def __init__(self) -> None:
        self.table: list[str] = []
        self.index: dict[str, int] = {}

    def emit(self, value: str) -> bytes:
        window_base = max(0, len(self.table) - INTERN_WINDOW)
        abs_idx = self.index.get(value)
        if abs_idx is not None and abs_idx >= window_base:
            return _write_uvarint(abs_idx - window_base + 1)
        self.table.append(value)
        self.index[value] = len(self.table) - 1
        return _write_uvarint(0) + _write_unpacked_path(value)

    def read(self, data: bytes, off: int) -> tuple[str, int]:
        idx, off = _read_uvarint(data, off)
        if idx == 0:
            value, off = _read_unpacked_path(data, off)
            self.table.append(value)
            self.index[value] = len(self.table) - 1
            return value, off
        window_base = max(0, len(self.table) - INTERN_WINDOW)
        return self.table[window_base + idx - 1], off


# --------------------------------------------------------------------------- #
# varints
# --------------------------------------------------------------------------- #
def _read_uvarint(data: bytes, off: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        byte = data[off]
        off += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, off
        shift += 7


def _write_uvarint(value: int) -> bytes:
    if value < 0:
        raise ValueError("uvarint cannot encode a negative value")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _zigzag_decode(value: int) -> int:
    return (value >> 1) ^ -(value & 1)


def _read_svarint(data: bytes, off: int) -> tuple[int, int]:
    raw, off = _read_uvarint(data, off)
    return _zigzag_decode(raw), off


def _write_svarint(value: int) -> bytes:
    if value < 0:
        encoded = (-value << 1) - 1
    else:
        encoded = value << 1
    return _write_uvarint(encoded)


# --------------------------------------------------------------------------- #
# paths
# --------------------------------------------------------------------------- #
def _read_unpacked_path(data: bytes, off: int) -> tuple[str, int]:
    length = data[off]
    off += 1
    text = data[off : off + length].decode("ascii")
    off += length
    return text, off


def _read_packed_path(data: bytes, off: int, prev: str) -> tuple[str, int]:
    shared = data[off]
    suffix_len = data[off + 1]
    off += 2
    suffix = data[off : off + suffix_len].decode("ascii")
    off += suffix_len
    return prev[:shared] + suffix, off


def _write_unpacked_path(text: str) -> bytes:
    raw = text.encode("ascii")
    if len(raw) > 255:
        raise ValueError("path too long")
    return bytes([len(raw)]) + raw


def _common_prefix(a: str, b: str) -> int:
    limit = min(len(a), len(b), 255)
    i = 0
    while i < limit and a[i] == b[i]:
        i += 1
    return i


def _write_packed_path(text: str, prev: str) -> bytes:
    shared = _common_prefix(prev, text)
    suffix = text[shared:].encode("ascii")
    if len(suffix) > 255:
        raise ValueError("packed suffix too long")
    return bytes([shared, len(suffix)]) + suffix


# --------------------------------------------------------------------------- #
# decode
# --------------------------------------------------------------------------- #
def decode(data: bytes) -> dict:
    if len(data) < 5 or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != VERSION:
        return {"error": "unsupported_version", "version": (data[5] if len(data) >= 6 else 0)}
    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}
    body = data[:-TRAILER_SIZE]
    (given_crc,) = struct.unpack("<I", data[-TRAILER_SIZE:])
    if zlib.crc32(body) & 0xFFFFFFFF != given_crc:
        return {"error": "trailer_crc_mismatch"}

    flags = data[6]
    (entry_count,) = struct.unpack("<H", data[7:9])
    (base_time,) = struct.unpack("<I", data[9:13])
    has_options = bool(flags & FLAG_HAS_OPTIONS)
    packed = bool(flags & FLAG_PACKED)
    has_fsck = bool(flags & FLAG_HAS_FSCK)
    rot_inode = bool(flags & FLAG_ROT_INODE)
    mtime_chain = bool(flags & FLAG_MTIME_CHAIN)
    mp_table = bool(flags & FLAG_MP_TABLE)

    off = HEADER_SIZE
    entries = []
    prev_device = ""
    running_delta = 0
    prev_inode = 0
    mp = _MpTable()
    for idx in range(entry_count):
        if packed:
            device, off = _read_packed_path(data, off, prev_device)
        else:
            device, off = _read_unpacked_path(data, off)
        prev_device = device
        if mp_table:
            mount_point, off = mp.read(data, off)
        else:
            mount_point, off = _read_unpacked_path(data, off)
        fstype, off = _read_unpacked_path(data, off)
        size_bytes, off = _read_uvarint(data, off)
        inode_raw, off = _read_uvarint(data, off)
        if rot_inode:
            inode = inode_raw ^ (_inode_key(base_time, size_bytes, idx, prev_inode) & 0xFFFFFFFFFFFFFFFF)
        else:
            inode = inode_raw
        prev_inode = inode
        stored_delta, off = _read_svarint(data, off)
        if mtime_chain:
            running_delta += stored_delta
            mtime_delta = running_delta
        else:
            mtime_delta = stored_delta
        if has_options:
            options, off = _read_unpacked_path(data, off)
        else:
            options = None
        if has_fsck:
            dump = data[off]
            passno = data[off + 1]
            off += 2
        else:
            dump = None
            passno = None
        entries.append(
            {
                "device": device,
                "mount_point": mount_point,
                "fstype": fstype,
                "size_bytes": size_bytes,
                "inode": inode,
                "mtime": base_time + mtime_delta,
                "options": options,
                "dump": dump,
                "passno": passno,
            }
        )

    return {
        "version": VERSION,
        "flags": {
            "has_options": has_options,
            "packed": packed,
            "has_fsck": has_fsck,
            "rot_inode": rot_inode,
            "mtime_chain": mtime_chain,
            "mp_table": mp_table,
        },
        "entry_count": entry_count,
        "base_time": base_time,
        "entries": entries,
    }


# --------------------------------------------------------------------------- #
# encode
# --------------------------------------------------------------------------- #
def encode(doc: dict) -> bytes:
    flags_in = doc["flags"]
    has_options = bool(flags_in["has_options"])
    packed = bool(flags_in["packed"])
    has_fsck = bool(flags_in["has_fsck"])
    rot_inode = bool(flags_in.get("rot_inode", False))
    mtime_chain = bool(flags_in.get("mtime_chain", False))
    mp_table = bool(flags_in.get("mp_table", False))
    entries = doc["entries"]
    if doc["entry_count"] != len(entries):
        raise ValueError("entry_count does not match entries")
    base_time = int(doc["base_time"])

    flags = 0
    if has_options:
        flags |= FLAG_HAS_OPTIONS
    if packed:
        flags |= FLAG_PACKED
    if has_fsck:
        flags |= FLAG_HAS_FSCK
    if rot_inode:
        flags |= FLAG_ROT_INODE
    if mtime_chain:
        flags |= FLAG_MTIME_CHAIN
    if mp_table:
        flags |= FLAG_MP_TABLE

    body = bytearray()
    body.extend(MAGIC)
    body.append(VERSION)
    body.append(flags)
    body.extend(struct.pack("<H", len(entries)))
    body.extend(struct.pack("<I", base_time & 0xFFFFFFFF))
    body.extend(b"\x00\x00\x00")

    prev_device = ""
    prev_delta = 0
    prev_inode = 0
    mp = _MpTable()
    for idx, entry in enumerate(entries):
        device = entry["device"]
        if packed:
            body.extend(_write_packed_path(device, prev_device))
        else:
            body.extend(_write_unpacked_path(device))
        prev_device = device
        if mp_table:
            body.extend(mp.emit(entry["mount_point"]))
        else:
            body.extend(_write_unpacked_path(entry["mount_point"]))
        body.extend(_write_unpacked_path(entry["fstype"]))
        size_bytes = int(entry["size_bytes"])
        body.extend(_write_uvarint(size_bytes))
        inode = int(entry["inode"])
        if rot_inode:
            inode_stored = inode ^ (_inode_key(base_time, size_bytes, idx, prev_inode) & 0xFFFFFFFFFFFFFFFF)
        else:
            inode_stored = inode
        prev_inode = inode
        body.extend(_write_uvarint(inode_stored))
        delta = int(entry["mtime"]) - base_time
        if mtime_chain:
            body.extend(_write_svarint(delta - prev_delta))
            prev_delta = delta
        else:
            body.extend(_write_svarint(delta))
        if has_options:
            body.extend(_write_unpacked_path(entry["options"]))
        if has_fsck:
            body.append(int(entry["dump"]) & 0xFF)
            body.append(int(entry["passno"]) & 0xFF)

    body.extend(struct.pack("<I", zlib.crc32(bytes(body)) & 0xFFFFFFFF))
    return bytes(body)


# --------------------------------------------------------------------------- #
# entry points
# --------------------------------------------------------------------------- #
def _decode_main(path: str) -> int:
    with open(path, "rb") as fh:
        result = decode(fh.read())
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")
    return 0


def _encode_main(src: str, dst: str) -> int:
    with open(src, "r", encoding="utf-8") as fh:
        doc = json.load(fh)
    with open(dst, "wb") as fh:
        fh.write(encode(doc))
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 2:
        return _decode_main(argv[1])
    if len(argv) == 3:
        return _encode_main(argv[1], argv[2])
    sys.stderr.write("usage: solve.py <input.lrec> | solve.py <document.json> <output.lrec>\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
