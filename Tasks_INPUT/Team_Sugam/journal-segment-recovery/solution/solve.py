#!/usr/bin/env python3
"""Reference decoder + encoder for the JRNSEG write-ahead journal segment
format (bundle: journal-segment-recovery).

A single file is installed as BOTH /app/decode.py and /app/encode.py; the mode
is chosen by argument count:

    python3 /app/decode.py <input.jseg>             -> one JSON object + newline
    python3 /app/encode.py <doc.json> <output.jseg> -> byte-exact segment

Only the Python 3.12 standard library is used (json, struct, sys, zlib, hashlib,
hmac).

Wire format (little-endian unless noted)
----------------------------------------
Segment header (20 bytes):
    magic         5s   b"JRNSG"
    version       u8   1 or 2
    flags         u8   bit0 INTERNED, bit1 DOD_TIME, bit2 XOR_FAC,
                       bit3 OBF, bits4-7 reserved (=0)
    block_count   u16
    base_time     u32
    reserved      3s   b"\\x00\\x00\\x00"
    header_crc    u32  zlib.crc32 of the first 16 header bytes

Body: ``block_count`` blocks, each:
    block_len     u16  byte length of the block payload (records only)
    payload       block_len bytes
    block_crc     u32  BIG-ENDIAN zlib.crc32 of (block_len bytes + payload)

When OBF is set the blocks are written to the file in a permuted order (see the
OBF block ordering note below); each block still carries its own valid
big-endian CRC, so a wrong ordering is NOT detected by any CRC check.

Block payload:
    rec_count     uleb
    records       rec_count records

Record:
    packed        u8   low 3 bits severity (0..7), high 5 bits facility (0..23).
                  When XOR_FAC is set the stored high-5-bit field is
                  ``facility ^ (key & 0x1F)``.  The per-block base key is
                  ``HMAC_SHA256(base_time[4 LE], label + block_idx[4 LE])[0] & 0x1F``.
                  The key applied to the N-th record of a block is
                  ``(base_key + sum(severity of records 0..N-1)) & 0x1F`` -- it
                  rotates by the running severity total, so decoding a record
                  requires the severities of every earlier record in the block.
                  Severity itself is never obfuscated.
    ts_field      DOD_TIME clear -> sleb offset from base_time (absolute
                  ts = base_time + offset).  DOD_TIME set -> second-order
                  delta, reset at each block start (running ts=base_time,
                  running first-delta=0): each record stores sleb dd where
                  first_delta += dd and ts += first_delta.
    source_field  INTERNED clear -> uleb len + ascii source.  INTERNED set ->
                  uleb idx; idx==0 means an inline NEW source follows
                  (uleb len + ascii) that is appended to the shared segment
                  table; idx>0 references a SLIDING WINDOW over the table tail:
                  with window_base = max(0, len(table) - INTERN_WINDOW), idx>0
                  resolves to table[window_base + idx - 1].  A string that has
                  scrolled below window_base can no longer be referenced and is
                  re-emitted inline (appending a duplicate table entry).  The
                  table is shared across all blocks in the segment.
    message       uleb len + ascii message.  When OBF is set the ascii bytes are
                  XOR-ed with a per-record keystream before being stored:
                  ``keystream = HMAC_SHA256(base_time[4 LE],
                  msg_label + block_idx[4 LE] + rec_idx[4 LE])`` cycled to the
                  message length.  block_idx and rec_idx are the LOGICAL block
                  and record indices, so the source string is never obfuscated
                  but the message always is.
    attrs         only version 2: uleb attr_count, then attr_count pairs of
                  (key, value) written in ascending key order; each of key and
                  value is an INTERNED-style field sharing the SAME string
                  table when INTERNED is set, otherwise a plain uleb len +
                  ascii string.  When OBF is set the stored attr_count is the
                  true count plus ATTR_BIAS (an off-by-one that silently
                  desyncs a naive decoder).

OBF block ordering
------------------
When OBF is set and block_count > 1 the blocks are emitted to the file in a
header-seeded Fisher-Yates permutation of their logical order.  The permutation
seed is ``HMAC_SHA256(base_time[4 LE], perm_label)`` expanded to a byte stream;
``perm[file_position] = logical_block_index``.  The decoder validates every
block CRC in file order (Pass 1), then reorders the blocks back to logical order
before decoding records (Pass 2), so the interning table and the message/facility
keystreams are keyed by LOGICAL indices.

Trailer: u32 LE zlib.crc32 of every preceding byte (whole file minus trailer).

Decoded JSON (json.dumps sort_keys=True):
    {
      "version": int,
      "flags": {"interned": bool, "dod_time": bool, "xor_fac": bool,
                "obf": bool},
      "block_count": int,
      "base_time": int,
      "records": [
        {"severity": int, "facility": int, "timestamp": int,
         "source": str, "message": str,
         "attrs": {k: v} or null}   # attrs is null unless version == 2
      ]
    }

Error objects (exit code 0 always), in strict precedence order:
    magic mismatch             -> {"error": "bad_magic"}
    version not in {1, 2}      -> {"error": "unsupported_version", "version": N}
    header CRC / reserved bad   -> {"error": "header_crc_mismatch"}
    any block CRC bad           -> {"error": "block_crc_mismatch", "block": i}
    whole-file CRC bad          -> {"error": "trailer_crc_mismatch"}
"""

from __future__ import annotations

import hashlib
import hmac
import json
import struct
import sys
import zlib

MAGIC = b"JRNSG"
SUPPORTED_VERSIONS = (1, 2)
HEADER_LEN = 20
HEADER_CRC_SPAN = 16
TRAILER_LEN = 4

FLAG_INTERNED = 0x01
FLAG_DOD_TIME = 0x02
FLAG_XOR_FAC = 0x04
FLAG_OBF = 0x08
FLAG_RESERVED_MASK = 0xF0

# Interning back-references index a sliding window over the table tail:
# window_base = max(0, len(table) - INTERN_WINDOW); idx>0 -> table[window_base +
# idx - 1].  Entries below window_base fall out of range and are re-emitted
# inline (appending a duplicate), so a string maps to different encoded indices
# as the table grows.
INTERN_WINDOW = 6

# Under OBF the version-2 attribute count is stored biased by ATTR_BIAS; a
# decoder that trusts the stored count verbatim desyncs by one attribute.
ATTR_BIAS = 1

# base key = HMAC_SHA256(key=base_time[4 LE], msg=label+block_idx[4 LE])[0] & 0x1F;
# effective key for record N = (base_key + sum(severity of records 0..N-1)) & 0x1F.
_FAC_KEY_LABEL = b"JRNSG-fac-v2"

# OBF message keystream label and OBF block-permutation seed label.
_OBF_MSG_LABEL = b"JRNSG-msg-v3"
_OBF_PERM_LABEL = b"JRNSG-perm-v3"


def _block_fac_base(base_time: int, block_idx: int) -> int:
    key = struct.pack("<I", base_time & 0xFFFFFFFF)
    msg = _FAC_KEY_LABEL + struct.pack("<I", block_idx & 0xFFFFFFFF)
    digest = hmac.new(key, msg, hashlib.sha256).digest()
    return digest[0] & 0x1F


def _fac_key(base_key: int, sev_sum: int) -> int:
    return (base_key + sev_sum) & 0x1F


def _msg_keystream(base_time: int, block_idx: int, rec_idx: int, length: int) -> bytes:
    if length <= 0:
        return b""
    key = struct.pack("<I", base_time & 0xFFFFFFFF)
    msg = _OBF_MSG_LABEL + struct.pack("<II", block_idx & 0xFFFFFFFF, rec_idx & 0xFFFFFFFF)
    digest = hmac.new(key, msg, hashlib.sha256).digest()
    reps = (length + len(digest) - 1) // len(digest)
    return (digest * reps)[:length]


def _obf_message(base_time: int, block_idx: int, rec_idx: int, raw: bytes) -> bytes:
    ks = _msg_keystream(base_time, block_idx, rec_idx, len(raw))
    return bytes(b ^ k for b, k in zip(raw, ks))


def _block_permutation(base_time: int, block_count: int) -> list[int]:
    order = list(range(block_count))
    if block_count <= 1:
        return order
    key = struct.pack("<I", base_time & 0xFFFFFFFF)
    digest = hmac.new(key, _OBF_PERM_LABEL, hashlib.sha256).digest()
    stream = bytearray(digest)
    while len(stream) < block_count * 2:
        digest = hashlib.sha256(digest).digest()
        stream.extend(digest)
    si = 0
    for i in range(block_count - 1, 0, -1):
        j = stream[si] % (i + 1)
        si += 1
        order[i], order[j] = order[j], order[i]
    return order


class JrnsegError(Exception):
    def __init__(self, tag: str, **extra) -> None:
        super().__init__(tag)
        self.tag = tag
        self.extra = extra


# ---------------------------------------------------------------------------
# LEB128 primitives.
# ---------------------------------------------------------------------------
def _write_uleb(value: int) -> bytes:
    if value < 0:
        raise ValueError("uleb value must be non-negative")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _read_uleb(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise JrnsegError("block_crc_mismatch", block=-1)
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, pos
        shift += 7


def _zigzag_encode(value: int) -> int:
    return (value << 1) ^ (value >> 63) if value < 0 else (value << 1)


def _zigzag_decode(value: int) -> int:
    return (value >> 1) ^ -(value & 1)


def _write_sleb(value: int) -> bytes:
    return _write_uleb(_zigzag_encode(value))


def _read_sleb(buf: bytes, pos: int) -> tuple[int, int]:
    raw, pos = _read_uleb(buf, pos)
    return _zigzag_decode(raw), pos


# ---------------------------------------------------------------------------
# Decoder.
# ---------------------------------------------------------------------------
def _read_string(buf: bytes, pos: int) -> tuple[str, int]:
    length, pos = _read_uleb(buf, pos)
    raw = buf[pos : pos + length]
    if len(raw) != length:
        raise JrnsegError("block_crc_mismatch", block=-1)
    return raw.decode("ascii"), pos + length


def _read_interned(buf: bytes, pos: int, interned: bool, table: list[str]) -> tuple[str, int]:
    if not interned:
        return _read_string(buf, pos)
    idx, pos = _read_uleb(buf, pos)
    if idx == 0:
        value, pos = _read_string(buf, pos)
        table.append(value)
        return value, pos
    window_base = max(0, len(table) - INTERN_WINDOW)
    abs_idx = window_base + idx - 1
    if abs_idx >= len(table):
        raise JrnsegError("block_crc_mismatch", block=-1)
    return table[abs_idx], pos


def decode(blob: bytes) -> dict:
    if len(blob) < 5 or blob[:5] != MAGIC:
        raise JrnsegError("bad_magic")
    if len(blob) < HEADER_LEN + TRAILER_LEN:
        raise JrnsegError("header_crc_mismatch")
    version = blob[5]
    if version not in SUPPORTED_VERSIONS:
        raise JrnsegError("unsupported_version", version=version)
    flags = blob[6]
    if flags & FLAG_RESERVED_MASK:
        raise JrnsegError("header_crc_mismatch")
    block_count = struct.unpack_from("<H", blob, 7)[0]
    base_time = struct.unpack_from("<I", blob, 9)[0]
    reserved = blob[13:16]
    stored_header_crc = struct.unpack_from("<I", blob, 16)[0]
    if zlib.crc32(blob[:HEADER_CRC_SPAN]) & 0xFFFFFFFF != stored_header_crc:
        raise JrnsegError("header_crc_mismatch")
    if reserved != b"\x00\x00\x00":
        raise JrnsegError("header_crc_mismatch")

    interned = bool(flags & FLAG_INTERNED)
    dod_time = bool(flags & FLAG_DOD_TIME)
    xor_fac = bool(flags & FLAG_XOR_FAC)
    obf = bool(flags & FLAG_OBF)

    body_end = len(blob) - TRAILER_LEN

    # Pass 1: validate every block frame and its big-endian block CRC BEFORE
    # the whole-file trailer CRC.  This fixes the precedence contract
    # magic > version > header_crc > block_crc > trailer_crc.  No record
    # decoding happens here.  Frames are walked in FILE order.
    pos = HEADER_LEN
    block_spans: list[tuple[int, int]] = []
    for block_idx in range(block_count):
        if pos + 2 > body_end:
            raise JrnsegError("block_crc_mismatch", block=block_idx)
        block_len = struct.unpack_from("<H", blob, pos)[0]
        frame_start = pos
        payload_start = pos + 2
        payload_end = payload_start + block_len
        crc_end = payload_end + 4
        if crc_end > body_end:
            raise JrnsegError("block_crc_mismatch", block=block_idx)
        framed = blob[frame_start:payload_end]
        stored_block_crc = struct.unpack_from(">I", blob, payload_end)[0]
        if zlib.crc32(framed) & 0xFFFFFFFF != stored_block_crc:
            raise JrnsegError("block_crc_mismatch", block=block_idx)
        block_spans.append((payload_start, payload_end))
        pos = crc_end

    stored_file_crc = struct.unpack_from("<I", blob, len(blob) - TRAILER_LEN)[0]
    if zlib.crc32(blob[: len(blob) - TRAILER_LEN]) & 0xFFFFFFFF != stored_file_crc:
        raise JrnsegError("trailer_crc_mismatch")

    # Under OBF the file order is a permutation of logical order; invert it so
    # that Pass 2 walks blocks in LOGICAL order (the shared interning table and
    # the per-record keystreams are keyed by logical indices).
    if obf and block_count > 1:
        perm = _block_permutation(base_time, block_count)
        ordered_spans: list[tuple[int, int]] = [(-1, -1)] * block_count
        for file_pos, logical_idx in enumerate(perm):
            ordered_spans[logical_idx] = block_spans[file_pos]
    else:
        ordered_spans = block_spans

    # Pass 2: decode records.  The shared interning table spans all blocks.
    table: list[str] = []
    records: list[dict] = []
    for block_idx, (payload_start, payload_end) in enumerate(ordered_spans):
        payload = blob[payload_start:payload_end]
        p = 0
        rec_count, p = _read_uleb(payload, p)
        prev_ts = base_time
        prev_first_delta = 0
        base_key = _block_fac_base(base_time, block_idx) if xor_fac else 0
        sev_sum = 0
        try:
            for rec_idx in range(rec_count):
                packed = payload[p]
                p += 1
                severity = packed & 0x07
                fac_key = _fac_key(base_key, sev_sum) if xor_fac else 0
                facility = (((packed >> 3) & 0x1F) ^ fac_key) & 0x1F
                sev_sum += severity

                if dod_time:
                    dd, p = _read_sleb(payload, p)
                    first_delta = prev_first_delta + dd
                    ts = prev_ts + first_delta
                    prev_first_delta = first_delta
                    prev_ts = ts
                else:
                    off, p = _read_sleb(payload, p)
                    ts = base_time + off

                source, p = _read_interned(payload, p, interned, table)

                msg_len, p = _read_uleb(payload, p)
                raw_msg = payload[p : p + msg_len]
                if len(raw_msg) != msg_len:
                    raise JrnsegError("block_crc_mismatch", block=block_idx)
                p += msg_len
                if obf:
                    raw_msg = _obf_message(base_time, block_idx, rec_idx, raw_msg)
                message = raw_msg.decode("ascii")

                if version == 2:
                    stored_attr_count, p = _read_uleb(payload, p)
                    attr_count = stored_attr_count - ATTR_BIAS if obf else stored_attr_count
                    if attr_count < 0:
                        raise JrnsegError("block_crc_mismatch", block=block_idx)
                    attrs: dict | None = {}
                    for _ in range(attr_count):
                        key, p = _read_interned(payload, p, interned, table)
                        val, p = _read_interned(payload, p, interned, table)
                        attrs[key] = val
                else:
                    attrs = None

                records.append(
                    {
                        "severity": severity,
                        "facility": facility,
                        "timestamp": ts,
                        "source": source,
                        "message": message,
                        "attrs": attrs,
                    }
                )
        except IndexError as exc:
            raise JrnsegError("block_crc_mismatch", block=block_idx) from exc

    return {
        "version": version,
        "flags": {
            "interned": interned,
            "dod_time": dod_time,
            "xor_fac": xor_fac,
            "obf": obf,
        },
        "block_count": block_count,
        "base_time": base_time,
        "records": records,
    }


# ---------------------------------------------------------------------------
# Encoder (exact inverse).
# ---------------------------------------------------------------------------
def _emit_string(value: str) -> bytes:
    raw = value.encode("ascii")
    return _write_uleb(len(raw)) + raw


class _Interner:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled
        self.table: list[str] = []
        self.index: dict[str, int] = {}

    def emit(self, value: str) -> bytes:
        if not self.enabled:
            return _emit_string(value)
        window_base = max(0, len(self.table) - INTERN_WINDOW)
        abs_idx = self.index.get(value)
        if abs_idx is not None and abs_idx >= window_base:
            return _write_uleb(abs_idx - window_base + 1)
        self.table.append(value)
        self.index[value] = len(self.table) - 1
        return _write_uleb(0) + _emit_string(value)


def _partition(total: int, blocks: int) -> list[int]:
    if blocks <= 0:
        raise ValueError("block_count must be positive")
    base = total // blocks
    extra = total % blocks
    splits = [0]
    acc = 0
    for i in range(blocks):
        acc += base + (1 if i < extra else 0)
        splits.append(acc)
    return splits


def encode(doc: dict) -> bytes:
    version = int(doc["version"])
    if version not in SUPPORTED_VERSIONS:
        raise ValueError(f"unsupported version {version}")
    flags_doc = doc["flags"]
    interned = bool(flags_doc["interned"])
    dod_time = bool(flags_doc["dod_time"])
    xor_fac = bool(flags_doc.get("xor_fac", False))
    obf = bool(flags_doc.get("obf", False))
    base_time = int(doc["base_time"])
    block_count = int(doc["block_count"])
    records = doc["records"]

    flags = 0
    if interned:
        flags |= FLAG_INTERNED
    if dod_time:
        flags |= FLAG_DOD_TIME
    if xor_fac:
        flags |= FLAG_XOR_FAC
    if obf:
        flags |= FLAG_OBF

    header16 = struct.pack("<5sBBHI", MAGIC, version, flags, block_count, base_time) + b"\x00\x00\x00"
    header_crc = zlib.crc32(header16) & 0xFFFFFFFF
    header = header16 + struct.pack("<I", header_crc)

    splits = _partition(len(records), block_count)
    interner = _Interner(interned)

    # Build every block frame (block_len + payload + big-endian CRC) in LOGICAL
    # order so the shared interner and the per-record keystreams stay in step
    # with the decoder's Pass 2.
    framed_blocks: list[bytes] = []
    for block_idx in range(block_count):
        start, end = splits[block_idx], splits[block_idx + 1]
        chunk = records[start:end]
        payload = bytearray()
        payload += _write_uleb(len(chunk))
        prev_ts = base_time
        prev_first_delta = 0
        base_key = _block_fac_base(base_time, block_idx) if xor_fac else 0
        sev_sum = 0
        for rec_idx, rec in enumerate(chunk):
            severity = int(rec["severity"]) & 0x07
            facility = int(rec["facility"]) & 0x1F
            fac_key = _fac_key(base_key, sev_sum) if xor_fac else 0
            stored_fac = (facility ^ fac_key) & 0x1F
            payload.append(severity | (stored_fac << 3))
            sev_sum += severity

            ts = int(rec["timestamp"])
            if dod_time:
                first_delta = ts - prev_ts
                dd = first_delta - prev_first_delta
                payload += _write_sleb(dd)
                prev_first_delta = first_delta
                prev_ts = ts
            else:
                payload += _write_sleb(ts - base_time)

            payload += interner.emit(rec["source"])

            raw_msg = rec["message"].encode("ascii")
            if obf:
                raw_msg = _obf_message(base_time, block_idx, rec_idx, raw_msg)
            payload += _write_uleb(len(raw_msg)) + raw_msg

            if version == 2:
                attrs = rec["attrs"] or {}
                stored_attr_count = len(attrs) + ATTR_BIAS if obf else len(attrs)
                payload += _write_uleb(stored_attr_count)
                for key in sorted(attrs):
                    payload += interner.emit(key)
                    payload += interner.emit(attrs[key])

        block_len = len(payload)
        framed = struct.pack("<H", block_len) + bytes(payload)
        block_crc = zlib.crc32(framed) & 0xFFFFFFFF
        framed_blocks.append(framed + struct.pack(">I", block_crc))

    # Under OBF emit the framed blocks in permuted file order; each frame keeps
    # its own valid CRC, so the reordering is invisible to CRC validation.
    if obf and block_count > 1:
        perm = _block_permutation(base_time, block_count)
        file_order = [framed_blocks[logical_idx] for logical_idx in perm]
        body = b"".join(file_order)
    else:
        body = b"".join(framed_blocks)

    partial = header + body
    file_crc = zlib.crc32(partial) & 0xFFFFFFFF
    return partial + struct.pack("<I", file_crc)


# ---------------------------------------------------------------------------
# CLI dispatch.
# ---------------------------------------------------------------------------
def _decode_main(path: str) -> int:
    with open(path, "rb") as fh:
        blob = fh.read()
    try:
        result = decode(blob)
    except JrnsegError as exc:
        result = {"error": exc.tag, **exc.extra}
    sys.stdout.write(json.dumps(result, sort_keys=True) + "\n")
    return 0


def _encode_main(doc_path: str, out_path: str) -> int:
    with open(doc_path, "r", encoding="utf-8") as fh:
        doc = json.load(fh)
    blob = encode(doc)
    with open(out_path, "wb") as fh:
        fh.write(blob)
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 2:
        return _decode_main(argv[1])
    if len(argv) == 3:
        return _encode_main(argv[1], argv[2])
    sys.stderr.write(
        "usage: decode.py <input.jseg>  |  encode.py <doc.json> <output.jseg>\n"
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
