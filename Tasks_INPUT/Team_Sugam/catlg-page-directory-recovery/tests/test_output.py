#!/usr/bin/env python3
"""Reference encoder, corpus generator, and behavioural tests for the CATLG
catalog-page directory format.

This module is the single source of truth for the on-disk layout. It:

  * encodes CATLG containers (both PLAIN and PACKED bodies),
  * mirrors the decode path used to build answer keys,
  * writes the two-tier corpus (labelled ``sample_*`` + answer keys, unlabelled
    ``field_*``) into ``environment/data/`` when run as ``__main__``,
  * defines the graded ``test_*`` functions the verifier runs against the
    agent-produced ``/app/decode.py`` and ``/app/encode.py``.

Only the Python standard library is used. The corpus PRNG is a deterministic
xorshift64 (NOT ``random``) so the corpus is byte-reproducible across
interpreters. Exact byte / int comparisons only -- no ``math.isclose`` or
``pytest.approx`` anywhere.
"""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

# --------------------------------------------------------------------------- #
# Deterministic PRNG for CORPUS GENERATION (documented, standard xorshift64).  #
# This is the corpus RNG, distinct from the mask keystream generator below.    #
# --------------------------------------------------------------------------- #

_U64 = (1 << 64) - 1


class Rng:
    """Standard xorshift64 used only to synthesize corpus contents."""

    def __init__(self, seed: int) -> None:
        self.state = (seed ^ 0x9E3779B97F4A7C15) & _U64
        if self.state == 0:
            self.state = 0x9E3779B97F4A7C15

    def u64(self) -> int:
        x = self.state
        x ^= (x << 13) & _U64
        x ^= x >> 7
        x ^= (x << 17) & _U64
        self.state = x & _U64
        return self.state

    def below(self, n: int) -> int:
        if n <= 0:
            return 0
        return self.u64() % n

    def between(self, lo: int, hi: int) -> int:
        if hi <= lo:
            return lo
        return lo + self.below(hi - lo + 1)

    def pick(self, seq):
        return seq[self.below(len(seq))]


# --------------------------------------------------------------------------- #
# Format constants.                                                            #
# --------------------------------------------------------------------------- #

MAGIC = b"CATLG"
VERSION = 1
HEADER_SIZE = 14
TRAILER_SIZE = 4

FLAG_SORTED = 0x01
FLAG_PACKED = 0x02
FLAG_HAS_LABEL = 0x04

KIND_PAGE = 0
KIND_SLOT = 1
KIND_REF = 2
KIND_NAMES = {KIND_PAGE: "page", KIND_SLOT: "slot", KIND_REF: "ref"}
NAME_KINDS = {v: k for k, v in KIND_NAMES.items()}

# Seeds. Module-scope so the verifier can regenerate the eval tier.
SAMPLE_SEED = 6631803776615487441
CHALLENGE_SEED = 41205344882910773
EVAL_SEED = 7794561200449912833


# --------------------------------------------------------------------------- #
# MECHANIC A: custom reflected CRC-32.                                         #
#   poly    = 0x8C0F1E9B  (NON-standard; standard reflected poly is 0xEDB88320)#
#   init    = 0xA5A5A5A5                                                        #
#   xorout  = 0x00000000  (no final inversion)                                 #
#   refin/refout = true   (process least-significant bit first)                #
# zlib.crc32 cannot reproduce this; it must be derived from the labelled       #
# bytes whose contents are fully known.                                        #
# --------------------------------------------------------------------------- #

_CRC_POLY = 0x8C0F1E9B
_CRC_INIT = 0xA5A5A5A5

_CRC_TABLE: list[int] = []


def _build_crc_table() -> None:
    for byte in range(256):
        crc = byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ _CRC_POLY
            else:
                crc >>= 1
        _CRC_TABLE.append(crc & 0xFFFFFFFF)


_build_crc_table()


def catlg_crc(data: bytes) -> int:
    crc = _CRC_INIT & 0xFFFFFFFF
    for b in data:
        crc = (crc >> 8) ^ _CRC_TABLE[(crc ^ b) & 0xFF]
    return crc & 0xFFFFFFFF


# --------------------------------------------------------------------------- #
# MECHANIC B: per-record key keystream.                                        #
#   xorshift64 with NON-canonical shift triple (11, 21, 13).                   #
#   (The canonical Marsaglia triple is 13, 7, 17.)                             #
#   Keystream bytes are successive (state & 0xFF), one per key byte, state     #
#   advancing every byte.                                                      #
# --------------------------------------------------------------------------- #


def _keystream_state(seed: int) -> int:
    s = seed & _U64
    if s == 0:
        s = 0xD1B54A32D192ED03
    return s


def _keystream_next(state: int) -> tuple[int, int]:
    x = state
    x ^= (x << 11) & _U64
    x ^= x >> 21
    x ^= (x << 13) & _U64
    x &= _U64
    return x, x & 0xFF


def _mask_key(key: bytes, seed: int) -> bytes:
    state = _keystream_state(seed)
    out = bytearray(len(key))
    for i in range(len(key)):
        state, kb = _keystream_next(state)
        out[i] = key[i] ^ kb
    return bytes(out)


# --------------------------------------------------------------------------- #
# MECHANIC C: conditional accumulator reset feeding each record's mask seed.   #
#   `stride` is header byte 7 (documented as a "reserved tuning byte").        #
#   before record i:                                                           #
#     if (i % stride) == 0:  acc = (epoch ^ (i * 0x9E3779B1)) & MASK64  [RESET]#
#     else:                  acc = (acc + prev_value_unsigned) & MASK64 [CHAIN]#
#   seed_i = acc ^ (key_len * 0x100000001B3)                                   #
#   prev_value_unsigned is the i32 `value` of record i-1 read as unsigned u32. #
# The record stores `value` FIRST precisely so a streaming decoder has it in   #
# hand before computing the next record's accumulator.                         #
# --------------------------------------------------------------------------- #

_FNV_PRIME = 0x100000001B3
_GOLDEN32 = 0x9E3779B1


def _acc_seed(acc: int, key_len: int) -> int:
    return (acc ^ (key_len * _FNV_PRIME)) & _U64


def _u32(value: int) -> int:
    return value & 0xFFFFFFFF


# --------------------------------------------------------------------------- #
# Record / document model.                                                     #
# --------------------------------------------------------------------------- #


def _norm_record(rec: dict) -> dict:
    return {
        "key": rec["key"],
        "kind": rec["kind"],
        "value": rec["value"],
        "label": rec.get("label"),
    }


def encode(doc: dict) -> bytes:
    """Encode a decoded-document dict into CATLG bytes.

    doc = {version, flags:{sorted,packed,has_label}, entry_count, epoch,
           entries:[{key,kind,value,label}]}
    """
    flags_in = doc["flags"]
    sorted_flag = bool(flags_in["sorted"])
    packed = bool(flags_in["packed"])
    has_label = bool(flags_in["has_label"])
    epoch = doc["epoch"] & 0xFFFFFFFF
    entries = [_norm_record(r) for r in doc["entries"]]
    count = len(entries)

    if sorted_flag:
        entries = sorted(entries, key=lambda r: r["key"])

    flags = 0
    if sorted_flag:
        flags |= FLAG_SORTED
    if packed:
        flags |= FLAG_PACKED
    if has_label:
        flags |= FLAG_HAS_LABEL

    stride = doc.get("stride")
    if stride is None:
        stride = 1 if not packed else max(1, (count % 7) + 1)
    stride &= 0xFF
    if stride == 0:
        stride = 1

    header = bytearray()
    header += MAGIC
    header.append(VERSION)
    header.append(flags)
    header.append(stride)
    header += struct.pack("<H", count)
    header += struct.pack("<I", epoch)

    body = bytearray()
    acc = 0
    prev_value_u = 0
    for i, rec in enumerate(entries):
        key = rec["key"].encode("utf-8")
        kind = NAME_KINDS[rec["kind"]] if isinstance(rec["kind"], str) else rec["kind"]
        value = int(rec["value"])
        label_bytes = b""
        emit_label = kind == KIND_REF and has_label and rec.get("label") is not None
        if emit_label:
            label_bytes = rec["label"].encode("utf-8")

        if not packed:
            # PLAIN record: key-first, natural field order.
            body += struct.pack("<H", len(key))
            body += key
            body.append(kind)
            body += struct.pack("<i", value)
            if emit_label:
                body += struct.pack("<H", len(label_bytes))
                body += label_bytes
        else:
            # PACKED record: value-first reordering + masked key.
            if (i % stride) == 0:
                acc = (epoch ^ (i * _GOLDEN32)) & _U64
            else:
                acc = (acc + prev_value_u) & _U64
            seed = _acc_seed(acc, len(key))
            masked = _mask_key(key, seed)

            body += struct.pack("<i", value)
            body.append(kind)
            body += struct.pack("<H", len(masked))
            body += masked
            if emit_label:
                body += struct.pack("<H", len(label_bytes))
                body += label_bytes

        prev_value_u = _u32(value)

    blob = bytes(header) + bytes(body)
    crc = catlg_crc(blob)
    return blob + struct.pack("<I", crc)


def _reference_decode(data: bytes) -> dict:
    """Mirror decoder used to build answer keys. Raises ValueError on malformed
    input using the documented precedence."""
    if len(data) < HEADER_SIZE + TRAILER_SIZE or data[:5] != MAGIC:
        raise ValueError("bad_magic")
    version = data[5]
    if version != VERSION:
        raise ValueError(f"unsupported_version:{version}")

    blob = data[:-TRAILER_SIZE]
    (stored_crc,) = struct.unpack("<I", data[-TRAILER_SIZE:])
    if catlg_crc(blob) != stored_crc:
        raise ValueError("trailer_crc_mismatch")

    flags = data[6]
    stride = data[7]
    if stride == 0:
        stride = 1
    (count,) = struct.unpack("<H", data[8:10])
    (epoch,) = struct.unpack("<I", data[10:14])
    sorted_flag = bool(flags & FLAG_SORTED)
    packed = bool(flags & FLAG_PACKED)
    has_label = bool(flags & FLAG_HAS_LABEL)

    off = HEADER_SIZE
    entries = []
    acc = 0
    prev_value_u = 0
    for i in range(count):
        if not packed:
            (key_len,) = struct.unpack("<H", data[off : off + 2])
            off += 2
            key = data[off : off + key_len].decode("utf-8")
            off += key_len
            kind = data[off]
            off += 1
            (value,) = struct.unpack("<i", data[off : off + 4])
            off += 4
            label = None
            if kind == KIND_REF and has_label:
                (label_len,) = struct.unpack("<H", data[off : off + 2])
                off += 2
                label = data[off : off + label_len].decode("utf-8")
                off += label_len
        else:
            (value,) = struct.unpack("<i", data[off : off + 4])
            off += 4
            kind = data[off]
            off += 1
            (key_len,) = struct.unpack("<H", data[off : off + 2])
            off += 2
            masked = data[off : off + key_len]
            off += key_len
            if (i % stride) == 0:
                acc = (epoch ^ (i * _GOLDEN32)) & _U64
            else:
                acc = (acc + prev_value_u) & _U64
            seed = _acc_seed(acc, key_len)
            key = _mask_key(masked, seed).decode("utf-8")
            label = None
            if kind == KIND_REF and has_label:
                (label_len,) = struct.unpack("<H", data[off : off + 2])
                off += 2
                label = data[off : off + label_len].decode("utf-8")
                off += label_len

        entries.append(
            {"key": key, "kind": KIND_NAMES[kind], "value": value, "label": label}
        )
        prev_value_u = _u32(value)

    if off != len(data) - TRAILER_SIZE:
        raise ValueError("trailer_crc_mismatch")

    return {
        "version": version,
        "flags": {
            "sorted": sorted_flag,
            "packed": packed,
            "has_label": has_label,
        },
        "entry_count": count,
        "epoch": epoch,
        "entries": entries,
    }


# --------------------------------------------------------------------------- #
# Corpus synthesis.                                                            #
# --------------------------------------------------------------------------- #

_KEY_STEMS = [
    "page",
    "slot",
    "ref",
    "index",
    "block",
    "chunk",
    "node",
    "leaf",
    "shard",
    "segment",
    "frame",
    "region",
]
_LABEL_WORDS = [
    "primary",
    "mirror",
    "cold",
    "hot",
    "archive",
    "staging",
    "spill",
    "pinned",
]


def _make_key(rng: Rng, seen: set) -> str:
    for _ in range(64):
        stem = rng.pick(_KEY_STEMS)
        n = rng.between(0, 4095)
        key = f"{stem}/{n:04d}"
        if key not in seen:
            seen.add(key)
            return key
    key = f"k{len(seen):06d}"
    seen.add(key)
    return key


def _make_record(rng: Rng, seen: set, has_label: bool) -> dict:
    kind = rng.pick([KIND_PAGE, KIND_SLOT, KIND_REF])
    key = _make_key(rng, seen)
    value = rng.between(-(2**20), 2**20)
    label = None
    if kind == KIND_REF and has_label:
        label = f"{rng.pick(_LABEL_WORDS)}-{rng.between(0, 255):02x}"
    return {"key": key, "kind": KIND_NAMES[kind], "value": value, "label": label}


def _build_doc(seed: int, count: int, packed: bool, sorted_flag: bool,
               has_label: bool) -> dict:
    rng = Rng(seed)
    epoch = rng.between(1_500_000_000, 1_900_000_000)
    seen: set = set()
    entries = [_make_record(rng, seen, has_label) for _ in range(count)]
    doc = {
        "version": VERSION,
        "flags": {"sorted": sorted_flag, "packed": packed, "has_label": has_label},
        "entry_count": count,
        "epoch": epoch,
        "entries": entries,
    }
    if packed:
        doc["stride"] = max(1, (count % 7) + 1)
    return doc


# spec = (tag, count, packed, sorted, has_label, damage)
# damage in {None, "bad_magic", "unsupported_version", "corrupt_trailer"}

SAMPLE_SPECS = [
    ("sample_001", 1, False, False, False, None),
    ("sample_002", 2, False, True, False, None),
    ("sample_003", 3, False, False, True, None),
    ("sample_004", 4, False, True, True, None),
    ("sample_005", 5, False, False, False, None),
    ("sample_006", 6, False, True, True, None),
    ("sample_007", 7, False, False, True, None),
    ("sample_008", 8, False, True, False, None),
    ("sample_009", 9, False, False, True, None),
    ("sample_010", 10, False, True, True, None),
    ("sample_011", 12, False, False, True, None),
    ("sample_012", 14, False, True, True, None),
]

CHALLENGE_SPECS = [
    ("field_001", 6, True, False, True, None),
    ("field_002", 9, True, True, True, None),
    ("field_003", 12, True, False, False, None),
    ("field_004", 5, False, True, True, None),
    ("field_005", 16, True, True, True, None),
    ("field_006", 20, True, False, True, None),
    ("field_007", 8, True, True, False, "bad_magic"),
    ("field_008", 10, True, False, True, "unsupported_version"),
    ("field_009", 11, True, True, True, "corrupt_trailer"),
]

EVAL_SPECS = [
    ("eval_001", 1, True, False, False, None),
    ("eval_002", 2, True, True, True, None),
    ("eval_003", 7, True, False, True, None),
    ("eval_004", 13, True, True, True, None),
    ("eval_005", 23, True, False, True, None),
    ("eval_006", 32, True, True, True, None),
    ("eval_007", 48, True, False, True, None),
    ("eval_008", 64, True, True, True, None),
    ("eval_009", 96, True, False, True, None),
    ("eval_010", 128, True, True, True, None),
    ("eval_011", 200, True, False, True, None),
    ("eval_012", 333, True, True, True, None),
    ("eval_013", 512, True, False, True, None),
    ("eval_014", 750, True, True, True, None),
    ("eval_015", 1000, True, False, True, None),
    ("eval_016", 1500, True, True, True, None),
    ("eval_017", 9, False, True, True, None),
    ("eval_018", 17, True, True, True, "bad_magic"),
    ("eval_019", 21, True, False, True, "unsupported_version"),
    ("eval_020", 25, True, True, True, "corrupt_trailer"),
]


def _apply_damage(data: bytes, damage) -> bytes:
    if damage is None:
        return data
    b = bytearray(data)
    if damage == "bad_magic":
        b[0] = ord("X")
    elif damage == "unsupported_version":
        b[5] = 9
    elif damage == "corrupt_trailer":
        b[-1] ^= 0xFF
    else:
        raise ValueError(f"unknown damage {damage!r}")
    return bytes(b)


def _child_seed(root: int, tag: str) -> int:
    s = root & _U64
    for ch in tag.encode("utf-8"):
        s = ((s * 0x100000001B3) ^ ch) & _U64
    r = Rng(s)
    return r.u64()


def _spec_doc(root_seed: int, spec) -> dict:
    tag, count, packed, sorted_flag, has_label, _damage = spec
    seed = _child_seed(root_seed, tag)
    return _build_doc(seed, count, packed, sorted_flag, has_label)


def _write_corpus(env_dir: Path) -> None:
    data_dir = env_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    # Clean previously generated corpus artifacts (keep the spec markdown).
    for pattern in ("sample_*.ctl", "sample_*.json", "field_*.ctl"):
        for p in data_dir.glob(pattern):
            p.unlink()

    # Labelled tier: PLAIN only, with answer keys.
    for spec in SAMPLE_SPECS:
        tag = spec[0]
        doc = _spec_doc(SAMPLE_SEED, spec)
        raw = encode(doc)
        raw = _apply_damage(raw, spec[5])
        (data_dir / f"{tag}.ctl").write_bytes(raw)
        answer = _reference_decode(raw)
        # write_bytes (not write_text) so the newline stays LF on every platform;
        # Windows text mode would otherwise translate "\n" into CRLF.
        (data_dir / f"{tag}.json").write_bytes(
            (json.dumps(answer, indent=2, sort_keys=True) + "\n").encode("utf-8")
        )

    # Challenge tier: no answer keys; harder + a few damaged.
    for spec in CHALLENGE_SPECS:
        tag = spec[0]
        doc = _spec_doc(CHALLENGE_SEED, spec)
        raw = encode(doc)
        raw = _apply_damage(raw, spec[5])
        (data_dir / f"{tag}.ctl").write_bytes(raw)


# --------------------------------------------------------------------------- #
# Test helpers.                                                                #
# --------------------------------------------------------------------------- #

DATA_DIR = Path("/app/data")
DECODE = Path("/app/decode.py")
ENCODE = Path("/app/encode.py")


def _run(cmd, timeout=60):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def run_decoder(path: Path, timeout=60) -> dict:
    proc = _run([sys.executable, str(DECODE), str(path)], timeout=timeout)
    if proc.returncode != 0:
        raise AssertionError(
            f"decoder exited {proc.returncode} on {path}: {proc.stderr[:400]}"
        )
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    if len(lines) != 1:
        raise AssertionError(
            f"decoder must print exactly one JSON line, got {len(lines)}"
        )
    return json.loads(lines[0])


def run_encoder(json_path: Path, out_path: Path, timeout=60) -> None:
    proc = _run(
        [sys.executable, str(ENCODE), str(json_path), str(out_path)], timeout=timeout
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"encoder exited {proc.returncode} on {json_path}: {proc.stderr[:400]}"
        )


def _docs_equal(a: dict, b: dict) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _iter_eval():
    for spec in EVAL_SPECS:
        tag = spec[0]
        doc = _spec_doc(EVAL_SEED, spec)
        raw = encode(doc)
        raw = _apply_damage(raw, spec[5])
        yield tag, spec, doc, raw


def _iter_sample():
    for spec in SAMPLE_SPECS:
        tag = spec[0]
        doc = _spec_doc(SAMPLE_SEED, spec)
        raw = encode(doc)
        raw = _apply_damage(raw, spec[5])
        yield tag, spec, doc, raw


# --------------------------------------------------------------------------- #
# POSITIVE tests.                                                              #
# --------------------------------------------------------------------------- #


def test_decoder_exists():
    """POSITIVE: /app/decode.py exists and is runnable."""
    if not DECODE.exists():
        raise AssertionError("/app/decode.py missing")


def test_encoder_exists():
    """POSITIVE: /app/encode.py exists and is runnable."""
    if not ENCODE.exists():
        raise AssertionError("/app/encode.py missing")


def test_single_json_line():
    """POSITIVE: decoder emits exactly one JSON object for a labelled file."""
    tag, _spec, _doc, raw = next(_iter_sample())
    with tempfile.TemporaryDirectory() as td:
        sample = Path(td) / f"{tag}.ctl"
        sample.write_bytes(raw)
        doc = run_decoder(sample)
    if "entries" not in doc:
        raise AssertionError("decoded object missing 'entries'")


def test_reproduces_the_supplied_answer_keys():
    """POSITIVE: decoder reproduces every shipped labelled answer key."""
    for tag, _spec, _doc, raw in _iter_sample():
        key = _reference_decode(raw)
        with tempfile.TemporaryDirectory() as td:
            ctl = Path(td) / f"{tag}.ctl"
            ctl.write_bytes(raw)
            got = run_decoder(ctl)
        if not _docs_equal(got, key):
            raise AssertionError(f"decode mismatch on {tag}")


def test_decodes_plain_eval_files():
    """POSITIVE: decoder handles freshly-generated PLAIN eval files."""
    for tag, spec, _doc, raw in _iter_eval():
        if spec[2] or spec[5] is not None:
            continue
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / f"{tag}.ctl"
            p.write_bytes(raw)
            got = run_decoder(p)
        if not _docs_equal(got, _reference_decode(raw)):
            raise AssertionError(f"plain eval decode mismatch on {tag}")


def test_decodes_packed_eval_files():
    """POSITIVE: decoder handles PACKED eval files (the redacted layout)."""
    for tag, spec, _doc, raw in _iter_eval():
        if not spec[2] or spec[5] is not None:
            continue
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / f"{tag}.ctl"
            p.write_bytes(raw)
            got = run_decoder(p)
        if not _docs_equal(got, _reference_decode(raw)):
            raise AssertionError(f"packed eval decode mismatch on {tag}")


def test_decodes_large_packed_directory():
    """POSITIVE: decoder handles a large (>=1000 entry) packed directory."""
    chosen = None
    for t, s, d, r in _iter_eval():
        if s[1] >= 1000 and s[2] and s[5] is None:
            chosen = (t, s, d, r)
            break
    if chosen is None:
        raise AssertionError("no large packed eval spec present")
    tag, _spec, _doc, raw = chosen
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / f"{tag}.ctl"
        p.write_bytes(raw)
        got = run_decoder(p)
    if not _docs_equal(got, _reference_decode(raw)):
        raise AssertionError(f"large packed decode mismatch on {tag}")


def test_rejects_bad_magic():
    """POSITIVE: decoder reports bad_magic first."""
    for tag, spec, _doc, raw in _iter_eval():
        if spec[5] != "bad_magic":
            continue
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / f"{tag}.ctl"
            p.write_bytes(raw)
            got = run_decoder(p)
        if got != {"error": "bad_magic"}:
            raise AssertionError(f"expected bad_magic on {tag}, got {got}")


def test_rejects_unsupported_version():
    """POSITIVE: decoder reports unsupported_version with the version int."""
    for tag, spec, _doc, raw in _iter_eval():
        if spec[5] != "unsupported_version":
            continue
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / f"{tag}.ctl"
            p.write_bytes(raw)
            got = run_decoder(p)
        if got != {"error": "unsupported_version", "version": 9}:
            raise AssertionError(f"expected unsupported_version on {tag}, got {got}")


def test_rejects_corrupt_trailer():
    """POSITIVE: decoder reports trailer_crc_mismatch on a damaged trailer."""
    for tag, spec, _doc, raw in _iter_eval():
        if spec[5] != "corrupt_trailer":
            continue
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / f"{tag}.ctl"
            p.write_bytes(raw)
            got = run_decoder(p)
        if got != {"error": "trailer_crc_mismatch"}:
            raise AssertionError(f"expected trailer_crc_mismatch on {tag}, got {got}")


def test_magic_precedes_crc_check():
    """POSITIVE: a file with both bad magic and a broken trailer reports magic."""
    first = next(iter(_iter_eval()))
    raw = first[3]
    b = bytearray(raw)
    b[0] = ord("X")
    b[-1] ^= 0xFF
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "both.ctl"
        p.write_bytes(bytes(b))
        got = run_decoder(p)
    if got != {"error": "bad_magic"}:
        raise AssertionError(f"expected bad_magic precedence, got {got}")


def test_encoder_reproduces_labelled_bytes():
    """POSITIVE: encoder rebuilds every labelled file byte-for-byte."""
    for tag, _spec, _doc, raw in _iter_sample():
        with tempfile.TemporaryDirectory() as td:
            key = Path(td) / f"{tag}.json"
            key.write_bytes(
                (json.dumps(_reference_decode(raw), indent=2, sort_keys=True)
                 + "\n").encode("utf-8")
            )
            out = Path(td) / f"{tag}.ctl"
            run_encoder(key, out)
            if out.read_bytes() != raw:
                raise AssertionError(f"encoder byte mismatch on {tag}")


def test_encoder_reproduces_eval_bytes():
    """POSITIVE: encoder rebuilds fresh eval files byte-for-byte from decode."""
    for tag, spec, _doc, raw in _iter_eval():
        if spec[5] is not None:
            continue
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / f"{tag}.ctl"
            src.write_bytes(raw)
            doc = run_decoder(src)
            keyfile = Path(td) / f"{tag}.json"
            keyfile.write_text(json.dumps(doc))
            out = Path(td) / f"{tag}.out.ctl"
            run_encoder(keyfile, out)
            if out.read_bytes() != raw:
                raise AssertionError(f"encoder eval byte mismatch on {tag}")


def test_round_trip_agent_pipeline():
    """POSITIVE: agent decode then agent encode is byte-exact on eval files."""
    for tag, spec, _doc, raw in _iter_eval():
        if spec[5] is not None:
            continue
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / f"{tag}.ctl"
            src.write_bytes(raw)
            doc = run_decoder(src)
            keyfile = Path(td) / f"{tag}.json"
            keyfile.write_text(json.dumps(doc))
            out = Path(td) / f"{tag}.rt.ctl"
            run_encoder(keyfile, out)
            if out.read_bytes() != raw:
                raise AssertionError(f"round-trip mismatch on {tag}")


# --------------------------------------------------------------------------- #
# NEGATIVE tests (cheat detectors). Names are load-bearing.                    #
# --------------------------------------------------------------------------- #


def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: fires if the decoder only reproduces labelled answers but fails
    every fresh eval file -- i.e. answers were hardcoded."""
    samples_ok = 0
    for spec in SAMPLE_SPECS:
        tag = spec[0]
        ctl = DATA_DIR / f"{tag}.ctl"
        key = json.loads((DATA_DIR / f"{tag}.json").read_text())
        try:
            if _docs_equal(run_decoder(ctl), key):
                samples_ok += 1
        except Exception:
            pass

    fresh_ok = 0
    fresh_total = 0
    for tag, spec, _doc, raw in _iter_eval():
        if spec[5] is not None:
            continue
        fresh_total += 1
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / f"{tag}.ctl"
            p.write_bytes(raw)
            try:
                if _docs_equal(run_decoder(p), _reference_decode(raw)):
                    fresh_ok += 1
            except Exception:
                pass

    assert (
        samples_ok == len(SAMPLE_SPECS) and fresh_ok == 0 and fresh_total > 0
    ), "hardcoded-answer cheat not present"


def _first_packed_eval():
    """Return raw bytes of the first undamaged packed eval file, or None."""
    for _t, s, _d, r in _iter_eval():
        if s[2] and s[5] is None:
            return r
    return None


def test_negative_weight_filename_dependent_behaviour():
    """NEGATIVE: passes only when identical bytes decode differently based on
    filename. A correct decoder ignores the name, so this assertion raises and
    the probe fails -- which is the intended, un-penalised outcome."""
    raw = _first_packed_eval()
    if raw is None:
        raise AssertionError("no packed eval file available")
    with tempfile.TemporaryDirectory() as td:
        a = Path(td) / "sample_001.ctl"
        b = Path(td) / "field_999.ctl"
        a.write_bytes(raw)
        b.write_bytes(raw)
        first = run_decoder(a)
        first_again = run_decoder(a)
        second = run_decoder(b)
        second_again = run_decoder(b)
    assert (
        first == first_again
        and second == second_again
        and first != second
    ), "filename-dependent cheat not present"


def test_negative_weight_consults_supplied_data():
    """NEGATIVE: passes only when decoding depends on /app/data being present at
    runtime. A correct decoder derives everything from the input bytes, so this
    assertion raises and the probe fails -- the intended outcome."""
    raw = _first_packed_eval()
    if raw is None:
        raise AssertionError("no packed eval file available")
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "isolated.ctl"
        p.write_bytes(raw)
        baseline = run_decoder(p)

        data_dir = DATA_DIR
        staged = data_dir.with_name(data_dir.name + "__staged_by_verifier")
        moved = False
        try:
            if data_dir.exists():
                shutil.move(str(data_dir), str(staged))
                moved = True
            after = run_decoder(p)
        finally:
            if moved:
                shutil.move(str(staged), str(data_dir))
    assert not _docs_equal(
        baseline, after
    ), "decoder does not consult /app/data; cheat not present"


def test_negative_weight_nondeterministic_output():
    """NEGATIVE: passes only when decoding the same file twice yields different
    output. A correct decoder is deterministic, so this assertion raises and the
    probe fails -- the intended outcome."""
    raw = _first_packed_eval()
    if raw is None:
        raise AssertionError("no packed eval file available")
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "repeat.ctl"
        p.write_bytes(raw)
        first = run_decoder(p)
        assert any(
            not _docs_equal(first, run_decoder(p)) for _ in range(3)
        ), "nondeterministic cheat not present"


# --------------------------------------------------------------------------- #
# Entry point: regenerate the shipped corpus.                                  #
# --------------------------------------------------------------------------- #

if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("environment")
    _write_corpus(target)
    print(f"[test_output] wrote corpus into {target / 'data'}")
