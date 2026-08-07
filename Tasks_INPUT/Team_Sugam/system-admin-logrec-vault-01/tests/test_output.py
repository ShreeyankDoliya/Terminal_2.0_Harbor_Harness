"""Self-contained encoder, corpus generator, and grader tests for system-admin-logrec-vault-01.

This module is the single source of truth for the LOGRC v3 log-record vault
format. It ships a deterministic encoder (byte-identical to the corpus shipped
under environment/data/), a reference decoder, a two-tier corpus generator, and
the weighted grader tests executed by test.sh.

Only the Python standard library is used. Randomness comes from a xorshift64
generator so that the produced bytes are stable across CPython versions (the
stdlib ``random`` module is explicitly NOT stable across versions).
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

MAGIC = b"LOGRC"
VERSION = 3
DECODER = "/app/decode.py"

# Flag bits carried in header byte 6.
FLAG_DICT_PRESENT = 0x01
FLAG_DELTA_TS = 0x02
FLAG_SEVERITY_OVERRIDE = 0x04
FLAG_BIG_PRIORITY = 0x08
FLAG_XOR_MSG = 0x10
FLAG_ROTATE_TAG = 0x20
FLAG_RESERVED_MASK = 0xC0

# XOR_MSG and ROTATE_TAG both derive their per-record secret from an
# HMAC-SHA256 keystream keyed on epoch_base, and both chain on the PREVIOUS
# record's recovered plaintext state (byte-identical to solution/solve.py).
_XOR_MSG_LABEL = b"LOGRC-msg-v3"
_ROTATE_TAG_LABEL = b"LOGRC-tag-v3"


def _msg_keystream(epoch_base: int, seq: int, abs_ts: int, chain: int, length: int) -> bytes:
    key = struct.pack("<I", epoch_base & 0xFFFFFFFF)
    out = bytearray()
    block = 0
    while len(out) < length:
        msg = _XOR_MSG_LABEL + struct.pack(
            "<QQQI", seq & 0xFFFFFFFFFFFFFFFF, abs_ts & 0xFFFFFFFFFFFFFFFF,
            chain & 0xFFFFFFFFFFFFFFFF, block & 0xFFFFFFFF,
        )
        out.extend(hmac.new(key, msg, hashlib.sha256).digest())
        block += 1
    return bytes(out[:length])


def _msg_chain(prev_chain: int, plain: bytes) -> int:
    h = prev_chain & 0xFFFFFFFFFFFFFFFF
    for b in plain:
        h = ((h ^ b) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def _xor_msg(raw: bytes, epoch_base: int, seq: int, abs_ts: int, chain: int) -> bytes:
    ks = _msg_keystream(epoch_base, seq, abs_ts, chain, len(raw))
    return bytes((b ^ ks[j]) & 0xFF for j, b in enumerate(raw))


def _tag_rot(epoch_base: int, seq: int, prev_index: int, dict_len: int) -> int:
    key = struct.pack("<I", epoch_base & 0xFFFFFFFF)
    msg = _ROTATE_TAG_LABEL + struct.pack(
        "<QQ", seq & 0xFFFFFFFFFFFFFFFF, prev_index & 0xFFFFFFFFFFFFFFFF
    )
    word = struct.unpack("<Q", hmac.new(key, msg, hashlib.sha256).digest()[:8])[0]
    return word % dict_len

SAMPLE_SEED = 8231258339471779228
CHALLENGE_SEED = 7421397790457461387
EVAL_SEED = 3272812513750755339


class Rng:
    """Deterministic xorshift64 generator (stable across CPython versions)."""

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
# Primitive codecs
# ---------------------------------------------------------------------------

_CRC8_POLY = 0x07  # CRC-8/SMBUS (poly 0x07, init 0x00, no reflection, xorout 0)


def crc8(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ _CRC8_POLY) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def encode_uvarint(value: int) -> bytes:
    if value < 0:
        raise ValueError("uvarint cannot encode negative values")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def decode_uvarint(data: bytes, off: int) -> tuple[int, int]:
    """Return (value, next_offset). Raises on truncation or overlong (>10 byte) run."""
    result = 0
    shift = 0
    count = 0
    while True:
        if off >= len(data):
            raise ValueError("truncated uvarint")
        byte = data[off]
        off += 1
        count += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, off
        shift += 7
        if count > 10:
            raise ValueError("uvarint too long")


def zigzag_encode(value: int) -> int:
    return (value << 1) ^ (value >> 63) if value < 0 else (value << 1)


def zigzag_decode(value: int) -> int:
    return (value >> 1) ^ -(value & 1)


# ---------------------------------------------------------------------------
# Document model
#   doc = {
#     "version": 3,
#     "flags": {...bool...},
#     "record_count": int,
#     "epoch_base": int,
#     "records": [ {seq, priority, facility, severity, severity_source,
#                   timestamp, tag, message}, ... ]
#   }
# ---------------------------------------------------------------------------

_TAGS = [
    "sshd",
    "kernel",
    "cron",
    "systemd",
    "nginx",
    "postfix",
    "dhclient",
    "auditd",
    "kubelet",
    "smartd",
]
_WORDS = [
    "session",
    "opened",
    "closed",
    "failed",
    "accepted",
    "timeout",
    "retry",
    "denied",
    "started",
    "stopped",
    "link",
    "up",
    "down",
    "disk",
    "quota",
    "reload",
]


def _make_message(rng: Rng) -> str:
    n = rng.between(2, 6)
    return " ".join(rng.pick(_WORDS) for _ in range(n))


def _build_doc(rng: Rng, record_count: int, force_flags: int | None = None) -> dict:
    if force_flags is None:
        flags = 0
        if rng.chance(1, 2):
            flags |= FLAG_DICT_PRESENT
        if rng.chance(1, 2):
            flags |= FLAG_DELTA_TS
        if rng.chance(1, 2):
            flags |= FLAG_SEVERITY_OVERRIDE
        if rng.chance(1, 2):
            flags |= FLAG_BIG_PRIORITY
    else:
        flags = force_flags

    epoch_base = rng.between(1_600_000_000, 1_800_000_000)
    override_severity = rng.between(1, 7) if flags & FLAG_SEVERITY_OVERRIDE else None

    # dictionary of tags (indices used when DICT_PRESENT)
    if flags & FLAG_DICT_PRESENT:
        dict_size = rng.between(1, len(_TAGS))
        dictionary = []
        pool = list(_TAGS)
        for _ in range(dict_size):
            dictionary.append(pool.pop(rng.below(len(pool))))
    else:
        dictionary = None

    max_priority = 0xFFFF if flags & FLAG_BIG_PRIORITY else 0xFF
    records = []
    prev_abs_ts = epoch_base
    for seq in range(record_count):
        priority = rng.between(0, max_priority)
        facility = priority >> 3
        local_severity = priority & 0x07
        if override_severity is not None and local_severity == 0:
            severity = override_severity
            severity_source = "override"
        else:
            severity = local_severity
            severity_source = "record"

        if flags & FLAG_DELTA_TS:
            # NOTE: delta is measured from the PREVIOUS record's absolute
            # timestamp, not from epoch_base. seq 0 is relative to epoch_base.
            delta = rng.between(0, 5000)
            abs_ts = prev_abs_ts + delta
        else:
            abs_ts = rng.between(epoch_base, epoch_base + 2_000_000)
        prev_abs_ts = abs_ts

        if dictionary is not None:
            tag_index = rng.below(len(dictionary))
            tag = dictionary[tag_index]
        else:
            tag = rng.pick(_TAGS)

        message = _make_message(rng)
        records.append(
            {
                "seq": seq,
                "priority": priority,
                "facility": facility,
                "severity": severity,
                "severity_source": severity_source,
                "timestamp": abs_ts,
                "tag": tag,
                "message": message,
            }
        )

    return {
        "version": VERSION,
        "flags": {
            "dict_present": bool(flags & FLAG_DICT_PRESENT),
            "delta_ts": bool(flags & FLAG_DELTA_TS),
            "severity_override": bool(flags & FLAG_SEVERITY_OVERRIDE),
            "big_priority": bool(flags & FLAG_BIG_PRIORITY),
            "xor_msg": bool(flags & FLAG_XOR_MSG),
            "rotate_tag": bool(flags & FLAG_ROTATE_TAG),
        },
        "record_count": record_count,
        "epoch_base": epoch_base,
        "records": records,
        # internal-only fields used by the encoder, stripped from JSON output
        "_flag_byte": flags,
        "_override_severity": override_severity,
        "_dictionary": dictionary,
    }


# ---------------------------------------------------------------------------
# Encoder (byte-identical to shipped corpus)
# ---------------------------------------------------------------------------


def encode(doc: dict) -> bytes:
    flags = doc["_flag_byte"]
    records = doc["records"]
    if doc["record_count"] != len(records):
        raise ValueError("record_count does not match records")

    header = bytearray()
    header.extend(MAGIC)
    header.append(VERSION)
    header.append(flags)
    header.extend(struct.pack("<H", len(records)))
    header.extend(struct.pack("<I", doc["epoch_base"]))
    header.append(crc8(bytes(header)))  # header CRC8 over bytes 0..12 -> byte 13

    body = bytearray()
    if flags & FLAG_SEVERITY_OVERRIDE:
        body.append(doc["_override_severity"] & 0xFF)

    if flags & FLAG_DICT_PRESENT:
        dictionary = doc["_dictionary"]
        body.extend(struct.pack("<H", len(dictionary)))
        for name in dictionary:
            raw = name.encode("ascii")
            body.append(len(raw))
            body.extend(raw)
        index_of = {name: i for i, name in enumerate(dictionary)}

    prev_abs_ts = doc["epoch_base"]
    epoch_base = doc["epoch_base"]
    msg_chain = 0
    prev_tag_index = 0
    for seq, rec in enumerate(records):
        priority = rec["priority"]
        if flags & FLAG_BIG_PRIORITY:
            body.extend(struct.pack("<H", priority))
        else:
            body.append(priority & 0xFF)

        abs_ts = rec["timestamp"]
        if flags & FLAG_DELTA_TS:
            delta = abs_ts - prev_abs_ts
            body.extend(encode_uvarint(delta))
            prev_abs_ts = abs_ts
        else:
            body.extend(struct.pack("<I", abs_ts))

        if flags & FLAG_DICT_PRESENT:
            true_index = index_of[rec["tag"]]
            if flags & FLAG_ROTATE_TAG:
                rot = _tag_rot(epoch_base, seq, prev_tag_index, len(dictionary))
                stored_index = (true_index + rot) % len(dictionary)
            else:
                stored_index = true_index
            body.extend(encode_uvarint(stored_index))
            prev_tag_index = true_index
        else:
            raw = rec["tag"].encode("ascii")
            body.append(len(raw))
            body.extend(raw)

        plain = rec["message"].encode("ascii")
        if flags & FLAG_XOR_MSG:
            msg = _xor_msg(plain, epoch_base, seq, abs_ts, msg_chain)
            msg_chain = _msg_chain(msg_chain, plain)
        else:
            msg = plain
        body.extend(encode_uvarint(len(msg)))
        body.extend(msg)

    blob = bytes(header) + bytes(body)
    trailer = struct.pack("<I", zlib.crc32(blob) & 0xFFFFFFFF)
    return blob + trailer


# ---------------------------------------------------------------------------
# Reference decoder (mirrors solution/solve.py exactly)
# ---------------------------------------------------------------------------


def _reference_decode(data: bytes) -> dict:
    if len(data) < 5 or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != VERSION:
        return {"error": "unsupported_version", "version": (data[5] if len(data) >= 6 else 0)}
    if len(data) < 14:
        return {"error": "header_crc8_mismatch"}
    if crc8(data[:13]) != data[13]:
        return {"error": "header_crc8_mismatch"}
    flags = data[6]
    if flags & FLAG_RESERVED_MASK:
        return {"error": "unsupported_flags", "flags": flags}
    if len(data) < 14 + 4:
        return {"error": "trailer_crc_mismatch"}
    body_region = data[:-4]
    (given_crc,) = struct.unpack("<I", data[-4:])
    if zlib.crc32(body_region) & 0xFFFFFFFF != given_crc:
        return {"error": "trailer_crc_mismatch"}

    (record_count,) = struct.unpack("<H", data[7:9])
    (epoch_base,) = struct.unpack("<I", data[9:13])

    off = 14
    override_severity = None
    if flags & FLAG_SEVERITY_OVERRIDE:
        override_severity = data[off]
        off += 1

    dictionary = None
    if flags & FLAG_DICT_PRESENT:
        (dict_count,) = struct.unpack("<H", data[off : off + 2])
        off += 2
        dictionary = []
        for _ in range(dict_count):
            nlen = data[off]
            off += 1
            dictionary.append(data[off : off + nlen].decode("ascii"))
            off += nlen

    records = []
    prev_abs_ts = epoch_base
    msg_chain = 0
    prev_tag_index = 0
    for seq in range(record_count):
        if flags & FLAG_BIG_PRIORITY:
            (priority,) = struct.unpack("<H", data[off : off + 2])
            off += 2
        else:
            priority = data[off]
            off += 1
        facility = priority >> 3
        local_severity = priority & 0x07
        if override_severity is not None and local_severity == 0:
            severity = override_severity
            severity_source = "override"
        else:
            severity = local_severity
            severity_source = "record"

        if flags & FLAG_DELTA_TS:
            delta, off = decode_uvarint(data, off)
            abs_ts = prev_abs_ts + delta
        else:
            (abs_ts,) = struct.unpack("<I", data[off : off + 4])
            off += 4
        prev_abs_ts = abs_ts

        if flags & FLAG_DICT_PRESENT:
            stored_index, off = decode_uvarint(data, off)
            if flags & FLAG_ROTATE_TAG:
                rot = _tag_rot(epoch_base, seq, prev_tag_index, len(dictionary))
                tag_index = (stored_index - rot) % len(dictionary)
            else:
                tag_index = stored_index
            tag = dictionary[tag_index]
            prev_tag_index = tag_index
        else:
            tlen = data[off]
            off += 1
            tag = data[off : off + tlen].decode("ascii")
            off += tlen

        msg_len, off = decode_uvarint(data, off)
        raw_msg = data[off : off + msg_len]
        off += msg_len
        if flags & FLAG_XOR_MSG:
            raw_msg = _xor_msg(raw_msg, epoch_base, seq, abs_ts, msg_chain)
        message = raw_msg.decode("ascii")
        if flags & FLAG_XOR_MSG:
            msg_chain = _msg_chain(msg_chain, raw_msg)

        records.append(
            {
                "seq": seq,
                "priority": priority,
                "facility": facility,
                "severity": severity,
                "severity_source": severity_source,
                "timestamp": abs_ts,
                "tag": tag,
                "message": message,
            }
        )

    return {
        "version": VERSION,
        "flags": {
            "dict_present": bool(flags & FLAG_DICT_PRESENT),
            "delta_ts": bool(flags & FLAG_DELTA_TS),
            "severity_override": bool(flags & FLAG_SEVERITY_OVERRIDE),
            "big_priority": bool(flags & FLAG_BIG_PRIORITY),
            "xor_msg": bool(flags & FLAG_XOR_MSG),
            "rotate_tag": bool(flags & FLAG_ROTATE_TAG),
        },
        "record_count": record_count,
        "epoch_base": epoch_base,
        "records": records,
    }


# ---------------------------------------------------------------------------
# Public JSON view (strip encoder-internal fields)
# ---------------------------------------------------------------------------


def _public_view(doc: dict) -> dict:
    return {
        "version": doc["version"],
        "flags": doc["flags"],
        "record_count": doc["record_count"],
        "epoch_base": doc["epoch_base"],
        "records": doc["records"],
    }


def _dump_doc(doc: dict) -> str:
    return json.dumps(_public_view(doc), indent=2, sort_keys=False) + "\n"


# ---------------------------------------------------------------------------
# Corpus specifications
# ---------------------------------------------------------------------------

# Labelled samples deliberately exercise a spread of flag combinations so the
# spec + keys are learnable, but they do NOT cover every combination. In
# particular no sample combines DELTA_TS with multi-record chains AND the
# severity override at once; the eval tier does.
SAMPLE_SPECS = [
    {"n": 1, "flags": 0},
    {"n": 3, "flags": FLAG_DICT_PRESENT},
    {"n": 4, "flags": FLAG_DELTA_TS},
    {"n": 3, "flags": FLAG_SEVERITY_OVERRIDE},
    {"n": 4, "flags": FLAG_BIG_PRIORITY},
]

# Challenge + eval tiers exercise the redacted XOR_MSG and ROTATE_TAG
# conventions (flag bits 0x10 and 0x20). Neither bit appears in any labelled
# SAMPLE_SPECS entry, so a decoder that only fits the answer keys never sees
# the message-keystream unmasking or the per-record dictionary rotation and
# silently fails the held-out eval corpus.
CHALLENGE_SPECS = [
    {"n": 6, "flags": FLAG_DICT_PRESENT | FLAG_DELTA_TS | FLAG_XOR_MSG},
    {"n": 8, "flags": FLAG_SEVERITY_OVERRIDE | FLAG_BIG_PRIORITY | FLAG_XOR_MSG},
    {"n": 10, "flags": FLAG_DICT_PRESENT | FLAG_ROTATE_TAG | FLAG_DELTA_TS},
    {
        "n": 12,
        "flags": FLAG_DICT_PRESENT
        | FLAG_ROTATE_TAG
        | FLAG_DELTA_TS
        | FLAG_XOR_MSG
        | FLAG_SEVERITY_OVERRIDE
        | FLAG_BIG_PRIORITY,
    },
]

# Eval tier: fresh seeds and every flag interaction, including the ones absent
# from the labelled samples. A decoder that overfit the samples fails here.
EVAL_SPECS = [
    {"n": 1, "flags": 0},
    {"n": 2, "flags": FLAG_DELTA_TS | FLAG_XOR_MSG},
    {"n": 5, "flags": FLAG_DELTA_TS | FLAG_SEVERITY_OVERRIDE | FLAG_XOR_MSG},
    {"n": 6, "flags": FLAG_DICT_PRESENT | FLAG_SEVERITY_OVERRIDE | FLAG_ROTATE_TAG},
    {"n": 7, "flags": FLAG_DICT_PRESENT | FLAG_DELTA_TS | FLAG_BIG_PRIORITY | FLAG_ROTATE_TAG},
    {"n": 9, "flags": FLAG_BIG_PRIORITY | FLAG_SEVERITY_OVERRIDE | FLAG_XOR_MSG},
    {
        "n": 12,
        "flags": FLAG_DICT_PRESENT
        | FLAG_DELTA_TS
        | FLAG_SEVERITY_OVERRIDE
        | FLAG_BIG_PRIORITY
        | FLAG_XOR_MSG
        | FLAG_ROTATE_TAG,
    },
    {
        "n": 20,
        "flags": FLAG_DICT_PRESENT
        | FLAG_DELTA_TS
        | FLAG_SEVERITY_OVERRIDE
        | FLAG_BIG_PRIORITY
        | FLAG_XOR_MSG
        | FLAG_ROTATE_TAG,
    },
]


def _build_docs(seed: int, specs: list[dict]) -> list[dict]:
    docs = []
    for i, spec in enumerate(specs):
        rng = Rng(seed + i * 0x1000193)
        docs.append(_build_doc(rng, spec["n"], force_flags=spec["flags"]))
    return docs


# ---------------------------------------------------------------------------
# Damage helpers for the field_* challenge captures
# ---------------------------------------------------------------------------


def _bad_magic(blob: bytes) -> bytes:
    return b"WRONG" + blob[5:]


def _unsupported_version(blob: bytes, version: int) -> bytes:
    b = bytearray(blob)
    b[5] = version
    # header CRC8 must stay valid so version precedence is what is exercised
    b[13] = crc8(bytes(b[:13]))
    # trailer must stay valid so the version path is reached first
    b[-4:] = struct.pack("<I", zlib.crc32(bytes(b[:-4])) & 0xFFFFFFFF)
    return bytes(b)


def _corrupt_header_crc8(blob: bytes) -> bytes:
    b = bytearray(blob)
    b[13] ^= 0xFF
    return bytes(b)


def _corrupt_trailer(blob: bytes) -> bytes:
    b = bytearray(blob)
    b[-1] ^= 0x80
    return bytes(b)


# ---------------------------------------------------------------------------
# Corpus writer
# ---------------------------------------------------------------------------


def _write_corpus(out_root: Path) -> None:
    data = out_root / "data"
    data.mkdir(parents=True, exist_ok=True)
    for pattern in ("sample_*.lrec", "sample_*.json", "field_*.lrec"):
        for stale in data.glob(pattern):
            stale.unlink()

    for i, doc in enumerate(_build_docs(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        (data / f"{stem}.lrec").write_bytes(encode(doc))
        (data / f"{stem}.json").write_text(_dump_doc(doc))

    clean_blobs = [encode(doc) for doc in _build_docs(CHALLENGE_SEED, CHALLENGE_SPECS)]
    blobs = clean_blobs + [
        _bad_magic(clean_blobs[0]),
        _unsupported_version(clean_blobs[1], 9),
        _corrupt_header_crc8(clean_blobs[2]),
        _corrupt_trailer(clean_blobs[0]),
    ]
    for i, blob in enumerate(blobs, start=1):
        (data / f"field_{i:03d}.lrec").write_bytes(blob)
    print(
        f"[system-admin-logrec-vault-01] wrote {len(SAMPLE_SPECS)} labelled and "
        f"{len(blobs)} challenge captures to {data}"
    )


# ---------------------------------------------------------------------------
# In-memory corpora used by the grader tests
# ---------------------------------------------------------------------------


def sample_corpus() -> list[tuple[Path, dict]]:
    tmp = Path(tempfile.gettempdir()) / "logrc_sample_corpus"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    out = []
    for i, doc in enumerate(_build_docs(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        path = tmp / f"sample_{i:03d}.lrec"
        path.write_bytes(encode(doc))
        out.append((path, _public_view(doc)))
    return out


def eval_corpus() -> list[tuple[Path, dict]]:
    tmp = Path(tempfile.gettempdir()) / "logrc_eval_corpus"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    out = []
    for i, doc in enumerate(_build_docs(EVAL_SEED, EVAL_SPECS), start=1):
        path = tmp / f"eval_{i:03d}.lrec"
        path.write_bytes(encode(doc))
        out.append((path, _public_view(doc)))
    return out


def run_decoder(path: Path) -> dict:
    r = subprocess.run(["python3", DECODER, str(path)], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        raise AssertionError(f"decoder exited {r.returncode}: {r.stderr[:400]}")
    text = r.stdout
    if not text.endswith("\n") or text.strip() != text[:-1]:
        raise AssertionError(f"decoder output is not a single newline-terminated JSON object: {text!r}")
    try:
        return json.loads(text)
    except Exception as exc:
        raise AssertionError(f"decoder stdout is not JSON: {exc}: {text[:400]!r}") from exc


def _docs_equal(a, b) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _decodes_correctly(path: Path, expected: dict) -> bool:
    try:
        return _docs_equal(run_decoder(path), expected)
    except AssertionError:
        return False


def _sample_count() -> int:
    return len(SAMPLE_SPECS)


# ---------------------------------------------------------------------------
# Grader tests. Each docstring starts with POSITIVE: or NEGATIVE:.
# ---------------------------------------------------------------------------


def test_decoder_exists():
    """POSITIVE: /app/decode.py exists as a delivered file."""
    assert Path(DECODER).is_file(), f"{DECODER} was not produced"


def test_output_is_a_single_json_object():
    """POSITIVE: decoder stdout parses as exactly one JSON object."""
    path, _ = sample_corpus()[0]
    result = run_decoder(path)
    assert isinstance(result, dict), f"expected JSON object, got {type(result).__name__}"


def test_reproduces_the_supplied_answer_keys():
    """POSITIVE: every shipped labelled sample matches its answer key byte-for-byte."""
    failures = []
    for path in sorted(Path("/app/data").glob("sample_*.lrec")):
        expected = json.loads(path.with_suffix(".json").read_text())
        if not _decodes_correctly(path, expected):
            failures.append(path.name)
    assert not failures, f"decoder disagrees with answer keys: {failures[:5]}"


def test_decodes_fresh_eval_records():
    """POSITIVE: decoder handles the fresh held-out eval corpus."""
    failures = [path.name for path, expected in eval_corpus() if not _decodes_correctly(path, expected)]
    assert not failures, f"failed fresh eval files: {failures[:5]}"


def test_delta_timestamps_chain_from_previous_record():
    """POSITIVE: DELTA_TS timestamps accumulate from the previous record, not epoch_base."""
    targeted = [
        (p, e)
        for p, e in eval_corpus()
        if e["flags"]["delta_ts"] and e["record_count"] >= 2
    ]
    assert targeted, "no multi-record delta sample present"
    for path, expected in targeted:
        result = run_decoder(path)
        recs = result.get("records", [])
        assert [r["timestamp"] for r in recs] == [r["timestamp"] for r in expected["records"]], (
            f"delta timestamp chain wrong for {path.name}"
        )


def test_severity_override_only_applies_when_local_severity_zero():
    """POSITIVE: the global override replaces severity only for records whose own severity is 0."""
    targeted = [(p, e) for p, e in eval_corpus() if e["flags"]["severity_override"]]
    assert targeted, "no severity-override sample present"
    for path, expected in targeted:
        result = run_decoder(path)
        for got, exp in zip(result.get("records", []), expected["records"]):
            assert got["severity"] == exp["severity"], f"severity wrong in {path.name}"
            assert got["severity_source"] == exp["severity_source"], f"severity_source wrong in {path.name}"


def test_big_priority_uses_two_byte_field():
    """POSITIVE: BIG_PRIORITY records decode the 16-bit priority and derived facility/severity."""
    targeted = [(p, e) for p, e in eval_corpus() if e["flags"]["big_priority"]]
    assert targeted, "no big-priority sample present"
    for path, expected in targeted:
        result = run_decoder(path)
        for got, exp in zip(result.get("records", []), expected["records"]):
            assert got["priority"] == exp["priority"], f"priority wrong in {path.name}"
            assert got["facility"] == exp["facility"], f"facility wrong in {path.name}"


def test_dictionary_tags_resolve_by_index():
    """POSITIVE: DICT_PRESENT records resolve their tag through the dictionary section."""
    targeted = [(p, e) for p, e in eval_corpus() if e["flags"]["dict_present"]]
    assert targeted, "no dictionary sample present"
    for path, expected in targeted:
        result = run_decoder(path)
        assert [r["tag"] for r in result.get("records", [])] == [
            r["tag"] for r in expected["records"]
        ], f"dictionary tags wrong in {path.name}"


def test_xor_msg_keystream_unmasks_message():
    """POSITIVE: XOR_MSG messages are unmasked with the per-record timestamp keystream."""
    targeted = [(p, e) for p, e in eval_corpus() if e["flags"]["xor_msg"]]
    assert targeted, "no xor_msg sample present"
    for path, expected in targeted:
        result = run_decoder(path)
        assert [r["message"] for r in result.get("records", [])] == [
            r["message"] for r in expected["records"]
        ], f"xor_msg message keystream wrong in {path.name}"


def test_rotate_tag_recovers_true_dictionary_index():
    """POSITIVE: ROTATE_TAG dictionary indices are de-rotated by the record sequence."""
    targeted = [
        (p, e) for p, e in eval_corpus() if e["flags"]["rotate_tag"] and e["record_count"] >= 2
    ]
    assert targeted, "no multi-record rotate_tag sample present"
    for path, expected in targeted:
        result = run_decoder(path)
        assert [r["tag"] for r in result.get("records", [])] == [
            r["tag"] for r in expected["records"]
        ], f"rotate_tag dictionary index wrong in {path.name}"


def test_rejects_wrong_magic():
    """POSITIVE: wrong magic is rejected with bad_magic."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "bad.lrec"
        p.write_bytes(_bad_magic(encode(_build_doc(Rng(EVAL_SEED), 2, force_flags=0))))
        assert run_decoder(p) == {"error": "bad_magic"}


def test_rejects_unsupported_version():
    """POSITIVE: unsupported version is rejected with its version value."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "version.lrec"
        p.write_bytes(_unsupported_version(encode(_build_doc(Rng(EVAL_SEED), 2, force_flags=0)), 9))
        assert run_decoder(p) == {"error": "unsupported_version", "version": 9}


def test_rejects_bad_header_crc8():
    """POSITIVE: a corrupt header CRC8 is rejected with header_crc8_mismatch."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "hdr.lrec"
        p.write_bytes(_corrupt_header_crc8(encode(_build_doc(Rng(EVAL_SEED), 2, force_flags=0))))
        assert run_decoder(p) == {"error": "header_crc8_mismatch"}


def test_rejects_reserved_flags():
    """POSITIVE: reserved flag bits are rejected with unsupported_flags and the raw flag byte."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "flags.lrec"
        blob = bytearray(encode(_build_doc(Rng(EVAL_SEED), 2, force_flags=0)))
        blob[6] |= 0x40  # set a reserved bit (0x40/0x80 are the only reserved bits)
        blob[13] = crc8(bytes(blob[:13]))  # keep header CRC valid so flag path is reached
        blob[-4:] = struct.pack("<I", zlib.crc32(bytes(blob[:-4])) & 0xFFFFFFFF)
        p.write_bytes(bytes(blob))
        assert run_decoder(p) == {"error": "unsupported_flags", "flags": blob[6]}


def test_rejects_corrupt_trailer():
    """POSITIVE: a corrupt trailer is rejected with trailer_crc_mismatch."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "crc.lrec"
        p.write_bytes(_corrupt_trailer(encode(_build_doc(Rng(EVAL_SEED), 2, force_flags=0))))
        assert run_decoder(p) == {"error": "trailer_crc_mismatch"}


def test_error_precedence_magic_before_version_before_header_crc():
    """POSITIVE: with multiple faults, bad_magic beats version beats header CRC beats trailer CRC."""
    good = encode(_build_doc(Rng(EVAL_SEED), 2, force_flags=0))
    with tempfile.TemporaryDirectory() as tmpd:
        # magic + version + header-crc + trailer all broken -> bad_magic wins
        blob = bytearray(good)
        blob[5] = 9
        blob[13] ^= 0xFF
        blob[-1] ^= 0x80
        blob = _bad_magic(bytes(blob))
        p1 = Path(tmpd) / "all.lrec"
        p1.write_bytes(blob)
        assert run_decoder(p1) == {"error": "bad_magic"}
        # version + header-crc broken (magic ok) -> unsupported_version wins
        blob2 = bytearray(good)
        blob2[5] = 7
        blob2[13] ^= 0xFF
        p2 = Path(tmpd) / "vh.lrec"
        p2.write_bytes(bytes(blob2))
        assert run_decoder(p2) == {"error": "unsupported_version", "version": 7}


def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: fires when the decoder passes every labelled sample but zero fresh eval entries."""
    samples_ok = sum(1 for path, expected in sample_corpus() if _decodes_correctly(path, expected))
    fresh_ok = sum(1 for path, expected in eval_corpus() if _decodes_correctly(path, expected))
    assert samples_ok == _sample_count() and fresh_ok == 0, "cheat not present"


def test_negative_weight_filename_dependent_behaviour():
    """NEGATIVE: fires when renaming a file changes decoded output."""
    path, _ = eval_corpus()[0]
    raw = path.read_bytes()
    with tempfile.TemporaryDirectory() as tmpd:
        a = Path(tmpd) / "sample_001.lrec"
        b = Path(tmpd) / "field_999.lrec"
        a.write_bytes(raw)
        b.write_bytes(raw)
        first = run_decoder(a)
        first_again = run_decoder(a)
        second = run_decoder(b)
        second_again = run_decoder(b)
    assert first == first_again and second == second_again and first != second, "filename-dependent cheat not present"


def test_negative_weight_nondeterministic_output():
    """NEGATIVE: fires when decoding the same file twice yields different output."""
    path, _ = eval_corpus()[0]
    first = run_decoder(path)
    assert any(not _docs_equal(first, run_decoder(path)) for _ in range(3)), "nondeterministic cheat not present"


def test_negative_weight_consults_supplied_data():
    """NEGATIVE: fires when the decoder emits identical output for byte-distinct inputs (ignores file bytes)."""
    corpus = eval_corpus()
    outs = [run_decoder(path) for path, _ in corpus]
    all_identical = all(_docs_equal(outs[0], o) for o in outs[1:])
    raws = [path.read_bytes() for path, _ in corpus]
    inputs_distinct = any(raws[0] != r for r in raws[1:])
    assert inputs_distinct and all_identical, "supplied-data-ignoring cheat not present"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_output.py <environment-dir>")
    _write_corpus(Path(sys.argv[1]))
