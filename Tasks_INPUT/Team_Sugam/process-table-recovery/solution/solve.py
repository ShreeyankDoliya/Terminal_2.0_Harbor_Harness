#!/usr/bin/env python3
"""Reference decoder + encoder for the PROCT process-table snapshot format.

This single file is installed as BOTH ``/app/decode.py`` and
``/app/encode.py`` by ``solve.sh``.  It dispatches on ``argc``:

    python3 solve.py <in.psnp>            -> decode: prints one JSON object
    python3 solve.py <doc.json> <out>     -> encode: writes byte-exact .psnp

Only the Python 3.12 standard library is used (json, struct, sys, zlib).

--------------------------------------------------------------------------
PROCT v1 / v2 wire format (little-endian throughout)
--------------------------------------------------------------------------
Header (fixed 20 bytes):
    magic        5s   b"PROCT"
    version      u8   1 or 2  (else unsupported_version)
    flags        u8   bit0 DELTA_PID, bit1 LCP_CMD, bit2 HAS_TID,
                      bit3 XOR_PPID, bit4 RSS_DELTA, bit5 CMD_XOR,
                      bits6-7 reserved, MUST be 0
    proc_count   u16  number of process records
    boot_time    u32  absolute epoch seconds; per-record start is an offset
    reserved     3s   MUST be b"\\x00\\x00\\x00"
    header_crc   u32  zlib.crc32 of the FIRST 16 header bytes (magic..boot_time)
                      -- the 3 reserved bytes are NOT covered by this CRC
Body: ``proc_count`` process records, packed back-to-back.
Trailer (4 bytes):
    file_crc     u32  zlib.crc32 of EVERY preceding byte (header + body)

Each process record:
    pid_field    If DELTA_PID clear: u32 absolute pid.
                 If DELTA_PID set: signed-LEB128 (zigzag) delta added to the
                 previous record's pid; record 0's "previous pid" is 0.
    ppid         If XOR_PPID clear: u32 absolute parent pid.
                 If XOR_PPID set: u32 storing ppid XOR ppid_key.  ppid_key is a
                 32-bit word keyed on boot_time and bound to this record's own
                 pid and index, but ALSO to a chain word carried forward from the
                 plaintext ppid values of every preceding record (record 0's
                 chain is 0).  The mask therefore cannot be reproduced from a
                 single record in isolation -- the whole table must be walked in
                 order.
    state        u8 bitfield: low nibble = state code
                     0 R,1 S,2 D,3 Z,4 T,5 I ; high nibble = flag bits
                     bit4 KERNEL_THREAD, bit5 SESSION_LEADER, bit6 TRACED,
                     bit7 reserved MUST be 0.
    start_off    signed-LEB128 (zigzag); absolute start = boot_time + start_off
    rss_pages    If RSS_DELTA clear: unsigned-LEB128 count of 4096-byte pages.
                 If RSS_DELTA set: signed-LEB128 (zigzag) delta of the page
                 count vs the previous record's page count (record 0 => 0).
                 JSON always emits absolute rss_bytes = pages * 4096.
    cmd_field    If LCP_CMD clear: uLEB128 cmd_len + cmd_len ASCII bytes.
                 If LCP_CMD set: uLEB128 shared (common prefix vs previous
                 record's FULL cmd; record 0 => 0) + uLEB128 suffix_len +
                 suffix; cmd = prev_cmd[:shared] + suffix.
                 If CMD_XOR is also set, the suffix bytes are NOT literal ASCII:
                 they are masked with a keystream keyed on boot_time and chained
                 on the full plaintext cmd of every preceding record, and must be
                 unmasked before the prefix is prepended.
    tid_field    Present only if HAS_TID set: u32 tid (else JSON tid=null).
    extra_field  Present only in version 2: s8 nice (else JSON nice=null).

Decoded JSON (keys sorted; integers only):
    {"version", "flags":{"delta_pid","lcp_cmd","has_tid","xor_ppid","rss_delta","cmd_xor"}, "proc_count",
     "boot_time", "processes":[{"pid","ppid","state","kernel_thread",
     "session_leader","traced","start","rss_bytes","cmd","tid","nice"}, ...]}

Error objects (precedence order, exit code always 0):
    magic != b"PROCT"      -> {"error": "bad_magic"}
    version not in (1, 2)  -> {"error": "unsupported_version", "version": N}
    header CRC mismatch    -> {"error": "header_crc_mismatch"}
    file CRC mismatch      -> {"error": "trailer_crc_mismatch"}
"""
from __future__ import annotations

import hashlib
import hmac
import json
import struct
import sys
import zlib

MAGIC = b"PROCT"
SUPPORTED_VERSIONS = (1, 2)
HEADER_LEN = 20
HEADER_CRC_SPAN = 16  # magic..boot_time inclusive
TRAILER_LEN = 4
PAGE_SIZE = 4096

FLAG_DELTA_PID = 0x01
FLAG_LCP_CMD = 0x02
FLAG_HAS_TID = 0x04
FLAG_XOR_PPID = 0x08
FLAG_RSS_DELTA = 0x10
FLAG_CMD_XOR = 0x20
FLAG_RESERVED_MASK = 0xC0  # bits6-7 must be zero

# HMAC keystreams are keyed on boot_time and advanced by state carried across
# records, so neither mask can be recovered from a single record in isolation.
_PPID_KEY_LABEL = b"PROCT-ppid-v2"
_CMD_KEY_LABEL = b"PROCT-cmd-v2"
_MASK32 = 0xFFFFFFFF
_MASK64 = (1 << 64) - 1


def _ppid_key(boot_time: int, pid: int, idx: int, chain: int) -> int:
    # Per-record 32-bit ppid mask: keyed on boot_time, bound to the record's own
    # pid and index, and chained on the plaintext ppid of the previous record.
    key = struct.pack("<I", boot_time & _MASK32)
    msg = _PPID_KEY_LABEL + struct.pack("<QQQ", pid & _MASK64, idx & _MASK64, chain & _MASK64)
    return struct.unpack_from("<I", hmac.new(key, msg, hashlib.sha256).digest())[0]


def _ppid_chain(prev_chain: int, ppid: int) -> int:
    # FNV-1a fold of the recovered plaintext ppid into the running chain word.
    h = prev_chain
    for b in struct.pack("<I", ppid & _MASK32):
        h = ((h ^ b) * 0x100000001B3) & _MASK64
    return h


def _cmd_keystream(boot_time: int, idx: int, chain: int, length: int) -> bytes:
    # HMAC-SHA256 keystream masking the LCP suffix bytes, chained on the full
    # plaintext command of the previous record.
    key = struct.pack("<I", boot_time & _MASK32)
    out = bytearray()
    block = 0
    while len(out) < length:
        msg = _CMD_KEY_LABEL + struct.pack("<QQI", idx & _MASK64, chain & _MASK64, block)
        out.extend(hmac.new(key, msg, hashlib.sha256).digest())
        block += 1
    return bytes(out[:length])


def _cmd_chain(prev_chain: int, plain: bytes) -> int:
    h = prev_chain
    for b in plain:
        h = ((h ^ b) * 0x100000001B3) & _MASK64
    return h

STATE_LETTERS = ["R", "S", "D", "Z", "T", "I"]
STATE_CODES = {letter: code for code, letter in enumerate(STATE_LETTERS)}
ST_KERNEL_THREAD = 0x10
ST_SESSION_LEADER = 0x20
ST_TRACED = 0x40
ST_RESERVED = 0x80


class ProctError(Exception):
    """Raised with a machine tag matching the JSON error objects."""

    def __init__(self, tag: str, **extra: object) -> None:
        super().__init__(tag)
        self.tag = tag
        self.extra = extra


# ---------------------------------------------------------------------------
# LEB128 primitives.
# ---------------------------------------------------------------------------
def _read_uleb(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise ProctError("trailer_crc_mismatch")  # truncated body
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, pos
        shift += 7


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


def _zigzag_encode(value: int) -> int:
    return (value << 1) ^ (value >> 63) if value < 0 else (value << 1)


def _zigzag_decode(value: int) -> int:
    return (value >> 1) ^ -(value & 1)


def _read_sleb(buf: bytes, pos: int) -> tuple[int, int]:
    raw, pos = _read_uleb(buf, pos)
    return _zigzag_decode(raw), pos


def _write_sleb(value: int) -> bytes:
    return _write_uleb(_zigzag_encode(value))


# ---------------------------------------------------------------------------
# Decoder.
# ---------------------------------------------------------------------------
def decode(blob: bytes) -> dict:
    if len(blob) < 5 or blob[:5] != MAGIC:
        raise ProctError("bad_magic")
    if len(blob) < HEADER_LEN + TRAILER_LEN:
        raise ProctError("header_crc_mismatch")

    version = blob[5]
    if version not in SUPPORTED_VERSIONS:
        raise ProctError("unsupported_version", version=version)

    flags = blob[6]
    if flags & FLAG_RESERVED_MASK:
        raise ProctError("header_crc_mismatch")

    proc_count = struct.unpack_from("<H", blob, 7)[0]
    boot_time = struct.unpack_from("<I", blob, 9)[0]
    reserved = blob[13:16]
    stored_header_crc = struct.unpack_from("<I", blob, 16)[0]

    if zlib.crc32(blob[:HEADER_CRC_SPAN]) & 0xFFFFFFFF != stored_header_crc:
        raise ProctError("header_crc_mismatch")
    if reserved != b"\x00\x00\x00":
        raise ProctError("header_crc_mismatch")

    stored_file_crc = struct.unpack_from("<I", blob, len(blob) - TRAILER_LEN)[0]
    if zlib.crc32(blob[: len(blob) - TRAILER_LEN]) & 0xFFFFFFFF != stored_file_crc:
        raise ProctError("trailer_crc_mismatch")

    delta_pid = bool(flags & FLAG_DELTA_PID)
    lcp_cmd = bool(flags & FLAG_LCP_CMD)
    has_tid = bool(flags & FLAG_HAS_TID)
    xor_ppid = bool(flags & FLAG_XOR_PPID)
    rss_delta = bool(flags & FLAG_RSS_DELTA)
    cmd_xor = bool(flags & FLAG_CMD_XOR)

    body = blob[HEADER_LEN : len(blob) - TRAILER_LEN]
    pos = 0
    processes = []
    prev_pid = 0
    prev_cmd = ""
    prev_rss_pages = 0
    prev_ppid_chain = 0
    prev_cmd_chain = 0
    for idx in range(proc_count):
        if delta_pid:
            delta, pos = _read_sleb(body, pos)
            pid = prev_pid + delta
        else:
            pid = struct.unpack_from("<I", body, pos)[0]
            pos += 4
        prev_pid = pid

        ppid_raw = struct.unpack_from("<I", body, pos)[0]
        pos += 4
        if xor_ppid:
            ppid = ppid_raw ^ _ppid_key(boot_time, pid, idx, prev_ppid_chain)
            prev_ppid_chain = _ppid_chain(prev_ppid_chain, ppid)
        else:
            ppid = ppid_raw

        state_byte = body[pos]
        pos += 1
        if state_byte & ST_RESERVED:
            raise ProctError("trailer_crc_mismatch")
        code = state_byte & 0x0F
        letter = STATE_LETTERS[code] if code < len(STATE_LETTERS) else "?"
        kernel_thread = bool(state_byte & ST_KERNEL_THREAD)
        session_leader = bool(state_byte & ST_SESSION_LEADER)
        traced = bool(state_byte & ST_TRACED)

        start_off, pos = _read_sleb(body, pos)
        start = boot_time + start_off

        if rss_delta:
            rss_delta_val, pos = _read_sleb(body, pos)
            rss_pages = prev_rss_pages + rss_delta_val
        else:
            rss_pages, pos = _read_uleb(body, pos)
        prev_rss_pages = rss_pages
        rss_bytes = rss_pages * PAGE_SIZE

        if lcp_cmd:
            shared, pos = _read_uleb(body, pos)
            suffix_len, pos = _read_uleb(body, pos)
            suffix_raw = body[pos : pos + suffix_len]
            pos += suffix_len
            if cmd_xor:
                ks = _cmd_keystream(boot_time, idx, prev_cmd_chain, suffix_len)
                suffix_raw = bytes(b ^ ks[j] for j, b in enumerate(suffix_raw))
            cmd = prev_cmd[:shared] + suffix_raw.decode("ascii")
        else:
            cmd_len, pos = _read_uleb(body, pos)
            cmd = body[pos : pos + cmd_len].decode("ascii")
            pos += cmd_len
        if cmd_xor:
            prev_cmd_chain = _cmd_chain(prev_cmd_chain, cmd.encode("ascii"))
        prev_cmd = cmd

        if has_tid:
            tid = struct.unpack_from("<I", body, pos)[0]
            pos += 4
        else:
            tid = None

        if version == 2:
            nice = struct.unpack_from("<b", body, pos)[0]
            pos += 1
        else:
            nice = None

        processes.append(
            {
                "pid": pid,
                "ppid": ppid,
                "state": letter,
                "kernel_thread": kernel_thread,
                "session_leader": session_leader,
                "traced": traced,
                "start": start,
                "rss_bytes": rss_bytes,
                "cmd": cmd,
                "tid": tid,
                "nice": nice,
            }
        )

    return {
        "version": version,
        "flags": {
            "delta_pid": delta_pid,
            "lcp_cmd": lcp_cmd,
            "has_tid": has_tid,
            "xor_ppid": xor_ppid,
            "rss_delta": rss_delta,
            "cmd_xor": cmd_xor,
        },
        "proc_count": proc_count,
        "boot_time": boot_time,
        "processes": processes,
    }


# ---------------------------------------------------------------------------
# Encoder (byte-exact inverse of decode()).
# ---------------------------------------------------------------------------
def encode(doc: dict) -> bytes:
    version = int(doc["version"])
    if version not in SUPPORTED_VERSIONS:
        raise ValueError(f"unsupported version {version}")
    flags_doc = doc["flags"]
    delta_pid = bool(flags_doc["delta_pid"])
    lcp_cmd = bool(flags_doc["lcp_cmd"])
    has_tid = bool(flags_doc["has_tid"])
    xor_ppid = bool(flags_doc.get("xor_ppid", False))
    rss_delta = bool(flags_doc.get("rss_delta", False))
    cmd_xor = bool(flags_doc.get("cmd_xor", False))
    boot_time = int(doc["boot_time"])
    processes = doc["processes"]
    proc_count = len(processes)

    flags = 0
    if delta_pid:
        flags |= FLAG_DELTA_PID
    if lcp_cmd:
        flags |= FLAG_LCP_CMD
    if has_tid:
        flags |= FLAG_HAS_TID
    if xor_ppid:
        flags |= FLAG_XOR_PPID
    if rss_delta:
        flags |= FLAG_RSS_DELTA
    if cmd_xor:
        flags |= FLAG_CMD_XOR

    header_fields = struct.pack("<5sBBHI", MAGIC, version, flags, proc_count, boot_time)
    header16 = header_fields + b"\x00\x00\x00"  # 13 meaningful + 3 reserved = 16 bytes
    header_crc = zlib.crc32(header16) & 0xFFFFFFFF
    header = header16 + struct.pack("<I", header_crc)

    body = bytearray()
    prev_pid = 0
    prev_cmd = ""
    prev_rss_pages = 0
    prev_ppid_chain = 0
    prev_cmd_chain = 0
    for idx, proc in enumerate(processes):
        pid = int(proc["pid"])
        if delta_pid:
            body += _write_sleb(pid - prev_pid)
        else:
            body += struct.pack("<I", pid)
        prev_pid = pid

        ppid = int(proc["ppid"])
        if xor_ppid:
            ppid_stored = ppid ^ _ppid_key(boot_time, pid, idx, prev_ppid_chain)
            prev_ppid_chain = _ppid_chain(prev_ppid_chain, ppid)
        else:
            ppid_stored = ppid
        body += struct.pack("<I", ppid_stored)

        state_byte = STATE_CODES[proc["state"]]
        if proc["kernel_thread"]:
            state_byte |= ST_KERNEL_THREAD
        if proc["session_leader"]:
            state_byte |= ST_SESSION_LEADER
        if proc["traced"]:
            state_byte |= ST_TRACED
        body.append(state_byte)

        body += _write_sleb(int(proc["start"]) - boot_time)

        rss_bytes = int(proc["rss_bytes"])
        if rss_bytes % PAGE_SIZE:
            raise ValueError("rss_bytes must be a multiple of the page size")
        rss_pages = rss_bytes // PAGE_SIZE
        if rss_delta:
            body += _write_sleb(rss_pages - prev_rss_pages)
        else:
            body += _write_uleb(rss_pages)
        prev_rss_pages = rss_pages

        cmd = proc["cmd"]
        cmd_bytes = cmd.encode("ascii")
        if lcp_cmd:
            shared = 0
            prev_bytes = prev_cmd.encode("ascii")
            limit = min(len(prev_bytes), len(cmd_bytes))
            while shared < limit and prev_bytes[shared] == cmd_bytes[shared]:
                shared += 1
            body += _write_uleb(shared)
            suffix = cmd_bytes[shared:]
            body += _write_uleb(len(suffix))
            if cmd_xor:
                ks = _cmd_keystream(boot_time, idx, prev_cmd_chain, len(suffix))
                suffix = bytes(b ^ ks[j] for j, b in enumerate(suffix))
            body += suffix
        else:
            body += _write_uleb(len(cmd_bytes))
            body += cmd_bytes
        if cmd_xor:
            prev_cmd_chain = _cmd_chain(prev_cmd_chain, cmd_bytes)
        prev_cmd = cmd

        if has_tid:
            body += struct.pack("<I", int(proc["tid"]))

        if version == 2:
            body += struct.pack("<b", int(proc["nice"]))

    partial = header + bytes(body)
    file_crc = zlib.crc32(partial) & 0xFFFFFFFF
    return partial + struct.pack("<I", file_crc)


# ---------------------------------------------------------------------------
# CLI dispatch.
# ---------------------------------------------------------------------------
def _decode_main(path: str) -> int:
    blob = open(path, "rb").read()
    try:
        doc = decode(blob)
    except ProctError as exc:
        payload = {"error": exc.tag}
        payload.update(exc.extra)
        sys.stdout.write(json.dumps(payload, sort_keys=True) + "\n")
        return 0
    sys.stdout.write(json.dumps(doc, sort_keys=True) + "\n")
    return 0


def _encode_main(doc_path: str, out_path: str) -> int:
    doc = json.loads(open(doc_path, "r", encoding="utf-8").read())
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
        "usage: solve.py <in.psnp>            # decode to stdout\n"
        "       solve.py <doc.json> <out>     # encode to file\n"
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
