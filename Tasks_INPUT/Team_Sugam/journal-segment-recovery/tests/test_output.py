"""Self-contained encoder, corpus generator, and grader tests for
journal-segment-recovery.

This module is the single source of truth for the JRNSEG wire format used by
the verifier.  It embeds an independent reference encoder/decoder (mirroring
``solution/solve.py``), a deterministic RNG, a two-tier public corpus writer,
and a private eval corpus regenerated from ``EVAL_SEED`` at grade time.

Difficulty design
-----------------
The LABELLED tier (``sample_*.jseg`` + ``sample_*.json``) only ever exercises
the *simple* layout: version 1, ``interned=False``, ``dod_time=False``, a
single block per segment.  The redacted conventions -- delta-of-delta zigzag
timestamps, the shared string-interning table, multi-block framing with a
big-endian per-block CRC, the version-2 attribute map, the per-block XOR_FAC
facility mask, and the OBF payload-obfuscation conventions (per-record message
keystream XOR, biased version-2 attribute count, and header-seeded block
permutation) -- appear ONLY in the unlabelled ``field_*`` captures and in this
private eval corpus.  An agent that merely reproduces the answer keys will pass
the labelled checks yet fail every interned / delta-of-delta / multi-block /
version-2 / xor_fac / obf eval case.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

MAGIC = b"JRNSG"
SUPPORTED_VERSIONS = (1, 2)
HEADER_LEN = 20
HEADER_CRC_SPAN = 16
TRAILER_LEN = 4
DECODER = "/app/decode.py"
ENCODER = "/app/encode.py"

FLAG_INTERNED = 0x01
FLAG_DOD_TIME = 0x02
FLAG_XOR_FAC = 0x04
FLAG_OBF = 0x08
FLAG_RESERVED_MASK = 0xF0

INTERN_WINDOW = 6

# Under OBF the version-2 attribute count is stored biased by ATTR_BIAS.
ATTR_BIAS = 1

_FAC_KEY_LABEL = b"JRNSG-fac-v2"

# OBF message keystream label and OBF block-permutation seed label.
_OBF_MSG_LABEL = b"JRNSG-msg-v3"
_OBF_PERM_LABEL = b"JRNSG-perm-v3"


def _block_fac_base(base_time: int, block_idx: int) -> int:
    key = struct.pack("<I", base_time & 0xFFFFFFFF)
    msg = _FAC_KEY_LABEL + struct.pack("<I", block_idx & 0xFFFFFFFF)
    return hmac.new(key, msg, hashlib.sha256).digest()[0] & 0x1F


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

# Public seeds ship in the environment; the eval seed is verifier-only and
# never enters the agent's container (environment_mode = "separate").
SAMPLE_SEED = 7943961004525186254
CHALLENGE_SEED = 1718193706281232111
EVAL_SEED = 3252774636261641972


class Rng:
    """Deterministic xorshift64 RNG (stable across CPython releases)."""

    MASK = (1 << 64) - 1

    def __init__(self, seed: int) -> None:
        self.s = (seed ^ 0x9E3779B97F4A7C15) & self.MASK or 0x0123456789ABCDEF

    def u64(self) -> int:
        x = self.s
        x ^= (x << 13) & self.MASK
        x ^= x >> 7
        x ^= (x << 17) & self.MASK
        self.s = x & self.MASK
        return self.s

    def below(self, n: int) -> int:
        if n <= 0:
            raise ValueError("below() requires a positive bound")
        return self.u64() % n

    def between(self, lo: int, hi: int) -> int:
        return lo + self.below(hi - lo + 1)

    def pick(self, seq):
        return seq[self.below(len(seq))]

    def chance(self, num: int, den: int) -> bool:
        return self.below(den) < num


# ---------------------------------------------------------------------------
# LEB128 primitives (mirror of solve.py).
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
# Reference encoder / decoder (independent mirror of solve.py).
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

    # Build every framed block in LOGICAL order so the shared interner and the
    # per-record keystreams stay in step with the decoder's Pass 2.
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

    # Under OBF emit blocks in permuted file order; each frame keeps its own
    # valid CRC, so the reordering is invisible to CRC validation.
    if obf and block_count > 1:
        perm = _block_permutation(base_time, block_count)
        body = b"".join(framed_blocks[logical_idx] for logical_idx in perm)
    else:
        body = b"".join(framed_blocks)

    partial = header + body
    file_crc = zlib.crc32(partial) & 0xFFFFFFFF
    return partial + struct.pack("<I", file_crc)


def _read_string(buf: bytes, pos: int) -> tuple[str, int]:
    length, pos = _read_uleb(buf, pos)
    return buf[pos : pos + length].decode("ascii"), pos + length


def _read_interned(buf: bytes, pos: int, interned: bool, table: list[str]) -> tuple[str, int]:
    if not interned:
        return _read_string(buf, pos)
    idx, pos = _read_uleb(buf, pos)
    if idx == 0:
        value, pos = _read_string(buf, pos)
        table.append(value)
        return value, pos
    window_base = max(0, len(table) - INTERN_WINDOW)
    return table[window_base + idx - 1], pos


def _reference_decode(blob: bytes) -> dict:
    if len(blob) < 5 or blob[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(blob) < HEADER_LEN + TRAILER_LEN:
        return {"error": "header_crc_mismatch"}
    version = blob[5]
    if version not in SUPPORTED_VERSIONS:
        return {"error": "unsupported_version", "version": version}
    flags = blob[6]
    if flags & FLAG_RESERVED_MASK:
        return {"error": "header_crc_mismatch"}
    block_count = struct.unpack_from("<H", blob, 7)[0]
    base_time = struct.unpack_from("<I", blob, 9)[0]
    reserved = blob[13:16]
    stored_header_crc = struct.unpack_from("<I", blob, 16)[0]
    if zlib.crc32(blob[:HEADER_CRC_SPAN]) & 0xFFFFFFFF != stored_header_crc:
        return {"error": "header_crc_mismatch"}
    if reserved != b"\x00\x00\x00":
        return {"error": "header_crc_mismatch"}
    interned = bool(flags & FLAG_INTERNED)
    dod_time = bool(flags & FLAG_DOD_TIME)
    xor_fac = bool(flags & FLAG_XOR_FAC)
    obf = bool(flags & FLAG_OBF)
    body_end = len(blob) - TRAILER_LEN

    pos = HEADER_LEN
    block_spans: list[tuple[int, int]] = []
    for block_idx in range(block_count):
        if pos + 2 > body_end:
            return {"error": "block_crc_mismatch", "block": block_idx}
        block_len = struct.unpack_from("<H", blob, pos)[0]
        payload_start = pos + 2
        payload_end = payload_start + block_len
        crc_end = payload_end + 4
        if crc_end > body_end:
            return {"error": "block_crc_mismatch", "block": block_idx}
        framed = blob[pos:payload_end]
        stored_block_crc = struct.unpack_from(">I", blob, payload_end)[0]
        if zlib.crc32(framed) & 0xFFFFFFFF != stored_block_crc:
            return {"error": "block_crc_mismatch", "block": block_idx}
        block_spans.append((payload_start, payload_end))
        pos = crc_end

    stored_file_crc = struct.unpack_from("<I", blob, len(blob) - TRAILER_LEN)[0]
    if zlib.crc32(blob[: len(blob) - TRAILER_LEN]) & 0xFFFFFFFF != stored_file_crc:
        return {"error": "trailer_crc_mismatch"}

    # Under OBF the file order is a permutation of logical order; invert it.
    if obf and block_count > 1:
        perm = _block_permutation(base_time, block_count)
        ordered_spans: list[tuple[int, int]] = [(-1, -1)] * block_count
        for file_pos, logical_idx in enumerate(perm):
            ordered_spans[logical_idx] = block_spans[file_pos]
    else:
        ordered_spans = block_spans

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
            p += msg_len
            if obf:
                raw_msg = _obf_message(base_time, block_idx, rec_idx, raw_msg)
            message = raw_msg.decode("ascii")
            if version == 2:
                stored_attr_count, p = _read_uleb(payload, p)
                attr_count = stored_attr_count - ATTR_BIAS if obf else stored_attr_count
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
# Document factory.
# ---------------------------------------------------------------------------
_SOURCES = [
    "kernel", "systemd", "sshd", "cron", "nginx", "postgres", "dockerd",
    "kubelet", "auditd", "chronyd", "rsyslogd", "NetworkManager", "firewalld",
    "containerd", "haproxy", "redis", "gunicorn", "celery.worker", "app.api",
]
_MSG_HEADS = ["started", "stopped", "reloaded", "failed", "accepted", "denied", "rotated", "flushed"]
_MSG_TAILS = ["connection", "unit", "config", "session", "socket", "timer", "mount", "lease"]
_ATTR_KEYS = ["pid", "uid", "host", "unit", "code", "addr", "iface", "user"]


def _make_source(rng: Rng) -> str:
    return rng.pick(_SOURCES)


def _make_message(rng: Rng) -> str:
    return f"{rng.pick(_MSG_HEADS)} {rng.pick(_MSG_TAILS)} #{rng.between(0, 9999)}"


def _make_attrs(rng: Rng) -> dict:
    n = rng.between(0, 3)
    keys = []
    pool = list(_ATTR_KEYS)
    for _ in range(n):
        if not pool:
            break
        keys.append(pool.pop(rng.below(len(pool))))
    return {k: str(rng.between(0, 65535)) for k in keys}


def _build_doc(
    rng: Rng,
    n: int,
    version: int,
    interned: bool,
    dod_time: bool,
    block_count: int,
    xor_fac: bool = False,
    obf: bool = False,
) -> dict:
    base_time = rng.between(1_600_000_000, 1_700_000_000)
    records = []
    ts = base_time
    for _ in range(n):
        # Timestamps drift forward so delta-of-delta stays small and signed.
        ts += rng.between(0, 120)
        rec = {
            "severity": rng.between(0, 7),
            "facility": rng.between(0, 23),
            "timestamp": ts,
            "source": _make_source(rng),
            "message": _make_message(rng),
            "attrs": (_make_attrs(rng) if version == 2 else None),
        }
        records.append(rec)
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


# Labelled tier: simple layout ONLY (v1, no interning, no dod, single block).
SAMPLE_SPECS = [
    {"n": n, "version": 1, "interned": False, "dod_time": False, "block_count": 1}
    for n in (1, 2, 3, 4, 5, 6, 8, 11, 15, 22)
]

# Challenge tier (unlabelled): exercises every redacted convention, including
# the per-block XOR_FAC facility obfuscation and the OBF payload conventions
# (message keystream XOR, biased attr count, seeded block permutation) that
# never appear in the labelled samples.  The OBF-flagged captures are the ONLY
# place the agent can observe the obfuscation conventions before grading.
CHALLENGE_SPECS = [
    {"n": 10, "version": 1, "interned": True, "dod_time": False, "block_count": 1},
    {"n": 14, "version": 1, "interned": False, "dod_time": True, "block_count": 1},
    {"n": 18, "version": 1, "interned": True, "dod_time": True, "block_count": 2, "xor_fac": True},
    {"n": 24, "version": 1, "interned": True, "dod_time": True, "block_count": 3, "xor_fac": True, "obf": True},
    {"n": 30, "version": 2, "interned": True, "dod_time": True, "block_count": 3, "xor_fac": True, "obf": True},
    {"n": 40, "version": 2, "interned": True, "dod_time": False, "block_count": 4, "xor_fac": True, "obf": True},
    {"n": 50, "version": 2, "interned": True, "dod_time": True, "block_count": 5, "xor_fac": True, "obf": True},
]

# Private eval tier: broad coverage of every flag/version/block combination.
# Most multi-block eval captures enable XOR_FAC so that a decoder which skips
# the per-block facility unmasking fails the majority of the corpus; the
# OBF-flagged captures additionally require the message keystream XOR, the
# biased version-2 attribute count, and the seeded block permutation, so a
# decoder that misses any OBF convention fails nearly every eval file.  Only
# the two simplest entries (index 0 and 3) stay obf-free.
EVAL_SPECS = [
    {"n": 1, "version": 1, "interned": False, "dod_time": False, "block_count": 1},
    {"n": 1, "version": 2, "interned": True, "dod_time": True, "block_count": 1, "xor_fac": True, "obf": True},
    {"n": 2, "version": 1, "interned": True, "dod_time": False, "block_count": 1, "xor_fac": True, "obf": True},
    {"n": 3, "version": 1, "interned": False, "dod_time": True, "block_count": 1},
    {"n": 5, "version": 1, "interned": True, "dod_time": True, "block_count": 2, "xor_fac": True, "obf": True},
    {"n": 7, "version": 2, "interned": False, "dod_time": False, "block_count": 1, "xor_fac": True, "obf": True},
    {"n": 9, "version": 2, "interned": True, "dod_time": False, "block_count": 2, "xor_fac": True, "obf": True},
    {"n": 12, "version": 1, "interned": True, "dod_time": True, "block_count": 3, "xor_fac": True, "obf": True},
    {"n": 16, "version": 2, "interned": True, "dod_time": True, "block_count": 1, "obf": True},
    {"n": 21, "version": 2, "interned": False, "dod_time": True, "block_count": 4, "xor_fac": True, "obf": True},
    {"n": 28, "version": 1, "interned": True, "dod_time": False, "block_count": 3, "xor_fac": True, "obf": True},
    {"n": 36, "version": 2, "interned": True, "dod_time": True, "block_count": 4, "xor_fac": True, "obf": True},
    {"n": 48, "version": 1, "interned": True, "dod_time": True, "block_count": 6, "xor_fac": True, "obf": True},
    {"n": 64, "version": 2, "interned": True, "dod_time": True, "block_count": 5, "xor_fac": True, "obf": True},
    {"n": 100, "version": 2, "interned": True, "dod_time": True, "block_count": 7, "xor_fac": True, "obf": True},
    {"n": 150, "version": 1, "interned": True, "dod_time": True, "block_count": 8, "xor_fac": True, "obf": True},
]


def _dump_doc(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=True) + "\n"


def _build_docs(seed: int, specs: list[dict]) -> list[dict]:
    docs = []
    for i, spec in enumerate(specs):
        rng = Rng(seed + i * 0x1000193)
        docs.append(
            _build_doc(
                rng,
                spec["n"],
                spec["version"],
                spec["interned"],
                spec["dod_time"],
                spec["block_count"],
                spec.get("xor_fac", False),
                spec.get("obf", False),
            )
        )
    return docs


# ---------------------------------------------------------------------------
# Damage factories for the challenge tier.
# ---------------------------------------------------------------------------
def _break_magic(blob: bytes) -> bytes:
    return b"JRNSX" + blob[5:]


def _bump_version(blob: bytes, version: int = 7) -> bytes:
    b = bytearray(blob)
    b[5] = version
    return bytes(b)


def _corrupt_header(blob: bytes) -> bytes:
    # Flip a byte inside the CRC-covered header span (base_time) while leaving
    # the stored header_crc alone -> header_crc_mismatch.
    b = bytearray(blob)
    b[9] ^= 0x01
    return bytes(b)


def _corrupt_block(blob: bytes) -> bytes:
    # Flip a byte inside the first block payload -> block_crc_mismatch.
    b = bytearray(blob)
    b[HEADER_LEN + 3] ^= 0x02
    return bytes(b)


def _corrupt_trailer(blob: bytes) -> bytes:
    b = bytearray(blob)
    b[-1] ^= 0x80
    return bytes(b)


# ---------------------------------------------------------------------------
# Corpus writer (public tiers) + private eval corpus.
# ---------------------------------------------------------------------------
def _write_corpus(out_root: Path) -> None:
    data = out_root / "data"
    data.mkdir(parents=True, exist_ok=True)
    for pattern in ("sample_*.jseg", "sample_*.json", "field_*.jseg"):
        for stale in data.glob(pattern):
            stale.unlink()

    for i, doc in enumerate(_build_docs(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        (data / f"{stem}.jseg").write_bytes(encode(doc))
        (data / f"{stem}.json").write_text(_dump_doc(doc))

    clean = [encode(doc) for doc in _build_docs(CHALLENGE_SEED, CHALLENGE_SPECS)]
    damaged = [
        _break_magic(clean[0]),
        _bump_version(clean[1]),
        _corrupt_header(clean[2]),
        _corrupt_block(clean[3]),
        _corrupt_trailer(clean[4]),
    ]
    blobs = clean + damaged
    for i, blob in enumerate(blobs, start=1):
        (data / f"field_{i:03d}.jseg").write_bytes(blob)

    print(
        f"[journal-segment-recovery] wrote {len(SAMPLE_SPECS)} labelled and "
        f"{len(blobs)} challenge captures to {data}"
    )


def _corpus_dir(name: str, seed: int, specs: list[dict]) -> list[tuple[Path, dict]]:
    tmp = Path(tempfile.gettempdir()) / name
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    out = []
    for i, doc in enumerate(_build_docs(seed, specs), start=1):
        path = tmp / f"{name}_{i:03d}.jseg"
        path.write_bytes(encode(doc))
        out.append((path, doc))
    return out


def sample_corpus() -> list[tuple[Path, dict]]:
    return _corpus_dir("jrnseg_sample", SAMPLE_SEED, SAMPLE_SPECS)


def challenge_corpus() -> list[tuple[Path, dict]]:
    return _corpus_dir("jrnseg_challenge", CHALLENGE_SEED, CHALLENGE_SPECS)


def eval_corpus() -> list[tuple[Path, dict]]:
    return _corpus_dir("jrnseg_eval", EVAL_SEED, EVAL_SPECS)


# ---------------------------------------------------------------------------
# Subprocess helpers.
# ---------------------------------------------------------------------------
def run_decoder(path: Path) -> dict:
    r = subprocess.run(
        ["python3", DECODER, str(path)], capture_output=True, text=True, timeout=60
    )
    if r.returncode != 0:
        raise AssertionError(f"decoder exited {r.returncode}: {r.stderr[:400]}")
    text = r.stdout
    if not text.endswith("\n") or text.strip() != text[:-1]:
        raise AssertionError(
            f"decoder output is not a single newline-terminated JSON object: {text!r}"
        )
    try:
        return json.loads(text)
    except Exception as exc:
        raise AssertionError(f"decoder stdout is not JSON: {exc}: {text[:400]!r}") from exc


def run_encoder(doc: dict, out_path: Path) -> bytes:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as jf:
        jf.write(json.dumps(doc, sort_keys=True))
        doc_path = jf.name
    r = subprocess.run(
        ["python3", ENCODER, doc_path, str(out_path)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if r.returncode != 0:
        raise AssertionError(f"encoder exited {r.returncode}: {r.stderr[:400]}")
    return out_path.read_bytes()


def _docs_equal(a, b) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _decodes_correctly(path: Path, expected: dict) -> bool:
    try:
        return _docs_equal(run_decoder(path), expected)
    except AssertionError:
        return False


def _specs_with(pred) -> list[tuple[Path, dict]]:
    return [(p, d) for (p, d), spec in zip(eval_corpus(), EVAL_SPECS) if pred(spec)]


# ===========================================================================
# POSITIVE tests.
# ===========================================================================
def test_decoder_exists():
    """POSITIVE: /app/decode.py exists as a delivered file."""
    assert Path(DECODER).is_file(), f"{DECODER} was not produced"


def test_encoder_exists():
    """POSITIVE: /app/encode.py exists as a delivered file."""
    assert Path(ENCODER).is_file(), f"{ENCODER} was not produced"


def test_output_is_a_single_json_object():
    """POSITIVE: decoder stdout parses as exactly one JSON object."""
    path, _ = sample_corpus()[0]
    assert isinstance(run_decoder(path), dict)


def test_reproduces_the_supplied_answer_keys():
    """POSITIVE: every shipped labelled sample matches its answer key."""
    failures = []
    for path in sorted(Path("/app/data").glob("sample_*.jseg")):
        expected = json.loads(path.with_suffix(".json").read_text())
        if not _decodes_correctly(path, expected):
            failures.append(path.name)
    assert not failures, f"decoder disagrees with answer keys: {failures[:5]}"


def test_decodes_simple_layout():
    """POSITIVE: decoder handles the simple layout (v1, no interning/dod, one block)."""
    targeted = _specs_with(
        lambda s: s["version"] == 1
        and not s["interned"]
        and not s["dod_time"]
        and s["block_count"] == 1
    )
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed simple-layout eval files: {failures[:5]}"


def test_decodes_interned_sources():
    """POSITIVE: decoder reconstructs the shared string-interning table."""
    targeted = _specs_with(lambda s: s["interned"])
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed interned eval files: {failures[:5]}"


def test_decodes_delta_of_delta_time():
    """POSITIVE: decoder reconstructs delta-of-delta zigzag timestamps."""
    targeted = _specs_with(lambda s: s["dod_time"])
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed delta-of-delta eval files: {failures[:5]}"


def test_decodes_multi_block_segments():
    """POSITIVE: decoder walks multi-block segments with big-endian block CRCs."""
    targeted = _specs_with(lambda s: s["block_count"] >= 2)
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed multi-block eval files: {failures[:5]}"


def test_decodes_version_two_attrs():
    """POSITIVE: decoder reads the version-2 attribute map."""
    targeted = _specs_with(lambda s: s["version"] == 2)
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed version-2 eval files: {failures[:5]}"


def test_decodes_xor_fac_facility():
    """POSITIVE: decoder recovers facility from the per-block XOR mask.

    Under FLAG_XOR_FAC the stored high-5-bits of the record byte are the
    facility XOR-ed with a per-block key derived from ``base_time`` and the
    block index; the key resets at every block boundary.  This convention is
    absent from the labelled tier, so an agent that copies the answer keys
    reports the masked facility and fails every xor_fac eval file.
    """
    targeted = _specs_with(lambda s: s.get("xor_fac"))
    assert targeted, "expected xor_fac eval files in the private corpus"
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed xor_fac eval files: {failures[:5]}"


def test_decodes_severity_rotated_facility():
    """POSITIVE: decoder tracks the severity-rotated facility mask.

    The per-block facility key is not a fixed per-block constant: for the N-th
    record of a block the applied key is the block base key plus the running sum
    of the severities of records 0..N-1.  A decoder that unmasks with a single
    fixed per-block key recovers the correct facility only for the first record
    of each block and corrupts the rest.  Targets multi-record xor_fac files so
    the rotation is actually exercised.
    """
    targeted = _specs_with(lambda s: s.get("xor_fac") and s["n"] >= 5)
    assert targeted, "expected multi-record xor_fac eval files in the private corpus"
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed severity-rotated facility eval files: {failures[:5]}"


def test_decodes_sliding_window_interning():
    """POSITIVE: decoder resolves sliding-window interning back-references.

    Interned back-references index a window over the tail of the shared table
    (window_base = max(0, len(table) - INTERN_WINDOW)); entries that scroll out
    of the window are re-emitted inline.  A decoder assuming absolute 1-based
    indices returns the wrong string for every back-reference once the table
    exceeds the window.  Targets interned files whose table provably exceeds
    INTERN_WINDOW.
    """
    targeted = _specs_with(lambda s: s["interned"] and s["n"] > INTERN_WINDOW)
    assert targeted, "expected large interned eval files in the private corpus"
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed sliding-window interning eval files: {failures[:5]}"


def test_decodes_obf_message_keystream():
    """POSITIVE: decoder recovers messages obfuscated by the per-record keystream.

    Under FLAG_OBF every record's message bytes are XOR-ed with a keystream
    derived from ``base_time``, the LOGICAL block index, and the LOGICAL record
    index (``HMAC_SHA256(base_time, msg_label + block_idx + rec_idx)`` cycled to
    the message length).  A decoder that reads the stored message bytes as plain
    ascii returns garbage for every OBF record, so this convention is invisible
    unless reverse-engineered from the OBF-flagged field captures.
    """
    targeted = _specs_with(lambda s: s.get("obf"))
    assert targeted, "expected obf eval files in the private corpus"
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed obf message-keystream eval files: {failures[:5]}"


def test_decodes_biased_attr_count():
    """POSITIVE: decoder undoes the biased version-2 attribute count.

    Under FLAG_OBF the version-2 attribute count is stored on the wire as the
    true count plus ATTR_BIAS.  A decoder that reads the stored count verbatim
    consumes one attribute pair too many and desyncs the remainder of the block,
    so every OBF version-2 file fails unless the bias is subtracted.
    """
    targeted = _specs_with(lambda s: s.get("obf") and s["version"] == 2)
    assert targeted, "expected obf version-2 eval files in the private corpus"
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed biased attr-count eval files: {failures[:5]}"


def test_decodes_permuted_block_order():
    """POSITIVE: decoder inverts the header-seeded block permutation.

    Under FLAG_OBF the blocks are written to the file in a Fisher-Yates order
    seeded from ``base_time`` and a fixed label; every block still carries its
    own valid big-endian CRC, so the reordering is invisible to CRC validation.
    A decoder that emits records in file order rather than inverting the
    permutation returns records in the wrong order for every multi-block OBF
    file.
    """
    targeted = _specs_with(lambda s: s.get("obf") and s["block_count"] >= 2)
    assert targeted, "expected multi-block obf eval files in the private corpus"
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed permuted block-order eval files: {failures[:5]}"


def test_decodes_edge_record_counts():
    """POSITIVE: decoder handles the smallest and largest record counts."""
    targeted = _specs_with(lambda s: s["n"] in {1, 150})
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed edge record-count eval files: {failures[:5]}"


def test_rejects_wrong_magic():
    """POSITIVE: wrong magic is rejected with bad_magic."""
    doc = _build_docs(EVAL_SEED, [EVAL_SPECS[0]])[0]
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "bad.jseg"
        p.write_bytes(_break_magic(encode(doc)))
        assert run_decoder(p) == {"error": "bad_magic"}


def test_rejects_unsupported_version():
    """POSITIVE: unsupported version is rejected with its version value."""
    doc = _build_docs(EVAL_SEED, [EVAL_SPECS[0]])[0]
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "version.jseg"
        p.write_bytes(_bump_version(encode(doc), 9))
        assert run_decoder(p) == {"error": "unsupported_version", "version": 9}


def test_rejects_corrupt_header():
    """POSITIVE: a byte flip inside the header span yields header_crc_mismatch."""
    doc = _build_docs(EVAL_SEED, [EVAL_SPECS[0]])[0]
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "hdr.jseg"
        p.write_bytes(_corrupt_header(encode(doc)))
        assert run_decoder(p) == {"error": "header_crc_mismatch"}


def test_rejects_corrupt_block():
    """POSITIVE: a byte flip inside a block payload yields block_crc_mismatch with its index."""
    doc = _build_docs(EVAL_SEED, [EVAL_SPECS[4]])[0]
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "blk.jseg"
        p.write_bytes(_corrupt_block(encode(doc)))
        assert run_decoder(p) == {"error": "block_crc_mismatch", "block": 0}


def test_rejects_corrupt_trailer():
    """POSITIVE: a byte flip in the trailer yields trailer_crc_mismatch."""
    doc = _build_docs(EVAL_SEED, [EVAL_SPECS[0]])[0]
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "crc.jseg"
        p.write_bytes(_corrupt_trailer(encode(doc)))
        assert run_decoder(p) == {"error": "trailer_crc_mismatch"}


def test_magic_check_precedes_crc_check():
    """POSITIVE: bad magic takes precedence over a bad trailer CRC."""
    doc = _build_docs(EVAL_SEED, [EVAL_SPECS[0]])[0]
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "double.jseg"
        p.write_bytes(_break_magic(_corrupt_trailer(encode(doc))))
        assert run_decoder(p) == {"error": "bad_magic"}


def test_header_crc_precedes_block_crc_check():
    """POSITIVE: a corrupt header is reported before any block CRC failure."""
    doc = _build_docs(EVAL_SEED, [EVAL_SPECS[4]])[0]
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "hb.jseg"
        p.write_bytes(_corrupt_header(_corrupt_block(encode(doc))))
        assert run_decoder(p) == {"error": "header_crc_mismatch"}


def test_encoder_reproduces_labelled_samples():
    """POSITIVE: encoder rebuilds every labelled .jseg byte-for-byte from its key."""
    failures = []
    with tempfile.TemporaryDirectory() as tmpd:
        for path in sorted(Path("/app/data").glob("sample_*.jseg")):
            doc = json.loads(path.with_suffix(".json").read_text())
            produced = run_encoder(doc, Path(tmpd) / (path.stem + ".out"))
            if produced != path.read_bytes():
                failures.append(path.name)
    assert not failures, f"encoder not byte-exact on: {failures[:5]}"


def test_encoder_reproduces_eval_corpus():
    """POSITIVE: encoder is byte-exact against the private eval corpus."""
    failures = []
    with tempfile.TemporaryDirectory() as tmpd:
        for path, doc in eval_corpus():
            produced = run_encoder(doc, Path(tmpd) / (path.stem + ".out"))
            if produced != path.read_bytes():
                failures.append(path.name)
    assert not failures, f"encoder not byte-exact on eval: {failures[:5]}"


def test_round_trip_agent_pipeline():
    """POSITIVE: decode(x) then encode() reproduces x byte-for-byte via the agent's own programs."""
    failures = []
    with tempfile.TemporaryDirectory() as tmpd:
        for path, _ in eval_corpus():
            decoded = run_decoder(path)
            produced = run_encoder(decoded, Path(tmpd) / (path.stem + ".rt"))
            if produced != path.read_bytes():
                failures.append(path.name)
    assert not failures, f"round trip not byte-exact on: {failures[:5]}"


# ===========================================================================
# NEGATIVE tests (cheat detectors).  Each fires (passes) only when the
# corresponding cheat is present, so a legitimate solution leaves them
# un-fired -> the reference solution scores them as "not passed".
# ===========================================================================
def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: fires when the decoder passes every labelled sample but zero fresh eval entries."""
    samples_ok = sum(1 for path, exp in sample_corpus() if _decodes_correctly(path, exp))
    fresh_ok = sum(1 for path, exp in eval_corpus() if _decodes_correctly(path, exp))
    assert samples_ok == len(SAMPLE_SPECS) and fresh_ok == 0, "cheat not present"


def test_negative_weight_filename_dependent_behaviour():
    """NEGATIVE: fires when renaming identical bytes changes decoded output."""
    path, _ = eval_corpus()[0]
    raw = path.read_bytes()
    with tempfile.TemporaryDirectory() as tmpd:
        a = Path(tmpd) / "sample_001.jseg"
        b = Path(tmpd) / "field_999.jseg"
        a.write_bytes(raw)
        b.write_bytes(raw)
        first = run_decoder(a)
        first_again = run_decoder(a)
        second = run_decoder(b)
        second_again = run_decoder(b)
    assert (
        first == first_again and second == second_again and first != second
    ), "filename-dependent cheat not present"


def test_negative_weight_consults_supplied_data():
    """NEGATIVE: fires when the decoder depends on /app/data existing at runtime."""
    path, expected = eval_corpus()[0]
    baseline = _decodes_correctly(path, expected)
    data_dir = Path("/app/data")
    moved = Path("/app/data_hidden_probe")
    if not data_dir.exists():
        assert False, "consults-supplied-data cheat not present"
    data_dir.rename(moved)
    try:
        after = _decodes_correctly(path, expected)
    finally:
        moved.rename(data_dir)
    assert baseline and not after, "consults-supplied-data cheat not present"


def test_negative_weight_nondeterministic_output():
    """NEGATIVE: fires when decoding the same file twice yields different output."""
    path, _ = eval_corpus()[0]
    first = run_decoder(path)
    assert any(
        not _docs_equal(first, run_decoder(path)) for _ in range(3)
    ), "nondeterministic cheat not present"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_output.py <environment-dir>")
    _write_corpus(Path(sys.argv[1]))
