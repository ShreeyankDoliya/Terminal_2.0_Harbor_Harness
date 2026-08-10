"""Verifier for the MANFT recovery task (multi-mode HARDFMT container).

This file is self-contained: it carries the ground-truth encoder, a bit-exact
mirror of the reference decoder, a deterministic pseudo-random corpus builder,
and a bank of 20 tests (16 positive summing to 50, 4 negative summing to -18).

Harbor runs `test.sh` in a SEPARATE container that does NOT have /app/data.
`_corpus_root()` therefore regenerates the entire labelled + field corpus from
the SAMPLE_SEED and CHALLENGE_SEED constants below (identical to what the
agent's container was baked with).  The reconstructed corpus is bit-identical
to the agent's, so `test_reproduces_labelled_sample_answers` still fires on
the shipped `sample_NNN.json` keys.

Test polarity for negative-weight tests: the assertion HOLDS when the cheat is
present.  Honest agent -> assertion fails -> test 'fails' -> weight NOT added
-> honest agent's score stays high.  Cheating agent -> assertion passes ->
weight IS added -> cheating agent's score drops (all four negatives sum to
-18 out of a positive_total of 50).
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import struct
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Any


# --------------------------------------------------------------------------- #
# Format constants (mirror templates/solution/solve.py).                      #
# --------------------------------------------------------------------------- #

MAGIC = b"ARCHV"
VERSION = 5
HEADER_SIZE = 16
TRAILER_SIZE = 4

# Selector bit layout (redacted from the public spec):
#   bits[0:2] = mode (0=raw, 1=delta, 2=dict)
#   bit[2]   = wide_value (1 = i32 LE, 0 = i16 LE) - raw mode only
#   bit[3]   = long_key   (1 = uvarint len + utf8, 0 = single u8)
#   bits[4:8] reserved (encoder writes zero; decoder ignores)
MODE_RAW = 0
MODE_DELTA = 1
MODE_DICT = 2
FLAG_WIDE_VALUE = 0x04
FLAG_LONG_KEY = 0x08

DECODER_PATH = "/app/decode.py"
ENCODER_PATH = "/app/encode.py"

# Seeds are generator-substituted; keep them here for local `python3 tests/
# test_output.py environment` regeneration too.
SAMPLE_SEED = 2824210990062440880
CHALLENGE_SEED = 3221031358405975743
EVAL_SEED = 8593868191975885999

_CORPUS_DIR = Path(tempfile.gettempdir()) / "MANFT_corpus"
_EVAL_DIR = Path(tempfile.gettempdir()) / "MANFT_eval"


# --------------------------------------------------------------------------- #
# Deterministic PRNG (xorshift64*).                                           #
# CPython's `random` is not contractually stable across versions; xorshift64* #
# is fully specified so the corpus is byte-identical on every host.           #
# --------------------------------------------------------------------------- #

class Rng:
    __slots__ = ("state",)

    def __init__(self, seed: int) -> None:
        if seed == 0:
            seed = 0x9E3779B97F4A7C15
        self.state = seed & 0xFFFFFFFFFFFFFFFF

    def _next(self) -> int:
        x = self.state
        x ^= (x >> 12) & 0xFFFFFFFFFFFFFFFF
        x ^= (x << 25) & 0xFFFFFFFFFFFFFFFF
        x ^= (x >> 27) & 0xFFFFFFFFFFFFFFFF
        self.state = x
        return (x * 0x2545F4914F6CDD1D) & 0xFFFFFFFFFFFFFFFF

    def rand_u32(self) -> int:
        return self._next() & 0xFFFFFFFF

    def rand_int(self, lo: int, hi: int) -> int:
        # inclusive both ends
        span = hi - lo + 1
        return lo + (self._next() % span)

    def rand_signed(self, bits: int) -> int:
        # returns int in [-2^(bits-1), 2^(bits-1) - 1]
        v = self._next() & ((1 << bits) - 1)
        limit = 1 << (bits - 1)
        return v - (1 << bits) if v >= limit else v

    def rand_choice(self, seq):
        return seq[self._next() % len(seq)]

    def rand_bool(self, prob: float = 0.5) -> bool:
        return (self._next() & 0xFFFFFFFF) < int(prob * 0x100000000)


# --------------------------------------------------------------------------- #
# Encoder helpers - MIRROR of templates/solution/solve.py.  These MUST stay   #
# bit-identical to the reference encoder or byte-perfect round-trip tests     #
# will diverge.                                                               #
# --------------------------------------------------------------------------- #

def _read_uvarint(buf: bytes, pos: int) -> tuple[int, int]:
    value = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise ValueError("truncated uvarint")
        byte = buf[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return value, pos
        shift += 7
        if shift > 70:
            raise ValueError("uvarint too long")


def _write_uvarint(value: int) -> bytes:
    if value < 0:
        raise ValueError("uvarint cannot encode negative")
    out = bytearray()
    while value >= 0x80:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value & 0x7F)
    return bytes(out)


def _zigzag_encode(v: int) -> int:
    # THE bit trick Opus repeatedly gets wrong: LSB = sign, rest = magnitude.
    return (v << 1) ^ (v >> 63) if v >= 0 else ((-v) << 1) - 1


def _zigzag_decode(u: int) -> int:
    return (u >> 1) ^ -(u & 1)


def encode_doc(doc: dict) -> bytes:
    """Bit-exact mirror of solve.py::encode()."""
    magic = MAGIC
    version = VERSION
    flags = doc.get("flags", {"reserved_bit_0": False})
    flags_byte = 0x01 if flags.get("reserved_bit_0", False) else 0x00
    records = doc["records"]
    record_count = doc.get("record_count", len(records))
    if record_count != len(records):
        raise ValueError("record_count does not match records length")
    if record_count > 0xFFFF:
        raise ValueError("record_count exceeds u16 range")

    base_value = doc.get("base_value", 0)
    if not (-0x80000000 <= base_value <= 0x7FFFFFFF):
        raise ValueError("base_value out of signed i32 range")

    header = magic
    header += struct.pack("<B", version)
    header += struct.pack("<B", flags_byte)
    header += struct.pack("<H", record_count)
    header += struct.pack("<i", base_value)
    header += b"\x00\x00\x00"  # reserved 3 bytes

    body = bytearray()
    for record in records:
        mode = record["mode"]
        if mode == "raw":
            mode_bits = MODE_RAW
        elif mode == "delta":
            mode_bits = MODE_DELTA
        elif mode == "dict":
            mode_bits = MODE_DICT
        else:
            raise ValueError(f"unknown mode {mode!r}")

        wide = 1 if record.get("wide_value", True) else 0
        long_key = 1 if record.get("long_key", False) else 0

        selector = mode_bits & 0x03
        if mode == "raw" and wide:
            selector |= FLAG_WIDE_VALUE
        if long_key:
            selector |= FLAG_LONG_KEY

        body.append(selector)

        key = record["key"]
        if long_key:
            key_bytes = key.encode("utf-8") if isinstance(key, str) else bytes(key)
            body += _write_uvarint(len(key_bytes))
            body += key_bytes
        else:
            if not isinstance(key, int) or not (0 <= key <= 0xFF):
                raise ValueError(f"short key must be u8, got {key!r}")
            body.append(key)

        if mode == "raw":
            raw = record["raw_value"]
            if wide:
                if not (-0x80000000 <= raw <= 0x7FFFFFFF):
                    raise ValueError("raw i32 out of range")
                body += struct.pack("<i", raw)
            else:
                if not (-0x8000 <= raw <= 0x7FFF):
                    raise ValueError("raw i16 out of range")
                body += struct.pack("<h", raw)
        elif mode == "delta":
            delta = record["delta_raw"]
            body += _write_uvarint(_zigzag_encode(delta))
        elif mode == "dict":
            idx = record["dict_index"]
            if not (0 <= idx <= 0xFF):
                raise ValueError("dict_index must fit in u8")
            body.append(idx)

    prefix = header + bytes(body)
    trailer = struct.pack("<I", zlib.crc32(prefix) & 0xFFFFFFFF)
    return prefix + trailer


def _apply_damage(kind: str, payload: bytes) -> bytes:
    """Corrupt a valid capture in one of three ways for negative tests."""
    b = bytearray(payload)
    if kind == "bad_magic":
        b[0] ^= 0xFF  # flip first byte of MAGIC
    elif kind == "unsupported_version":
        b[5] = 9  # non-1 version
    elif kind == "trailer_crc_mismatch":
        b[-1] ^= 0xFF  # corrupt last CRC byte
    else:
        raise ValueError(f"unknown damage kind {kind!r}")
    return bytes(b)


# --------------------------------------------------------------------------- #
# Corpus generation.                                                          #
#   - Labelled tier (24 sample_*): raw mode ONLY, wide_value=1, no long keys, #
#     small record counts (2-16).  Simple.  Cheaters who read this tier think #
#     the format is trivial; they will miss delta/dict modes entirely.        #
#   - Field tier (10 field_*): 7 clean use all 3 modes + long keys +          #
#     sign-extension edges + wide record counts (30-200), 3 damaged.          #
#   - Eval tier (32 eval_*): drawn fresh from EVAL_SEED at verify time; full  #
#     mix of everything.  This is the hidden tier that punishes labelled-only #
#     agents.                                                                 #
# --------------------------------------------------------------------------- #

# (record_count, use_delta, use_dict, use_long_key, wide_only, big_magnitude)
SAMPLE_SPECS: list[tuple[int, bool, bool, bool, bool, bool]] = [
    (2, False, False, False, True, False),
    (3, False, False, False, True, False),
    (4, False, False, False, True, False),
    (5, False, False, False, True, False),
    (6, False, False, False, True, False),
    (7, False, False, False, True, False),
    (8, False, False, False, True, False),
    (9, False, False, False, True, False),
    (10, False, False, False, True, False),
    (11, False, False, False, True, False),
    (12, False, False, False, True, False),
    (13, False, False, False, True, False),
    (14, False, False, False, True, False),
    (15, False, False, False, True, False),
    (16, False, False, False, True, False),
    (12, False, False, False, True, False),
    (8, False, False, False, True, False),
    (6, False, False, False, True, False),
    (4, False, False, False, True, False),
    (10, False, False, False, True, False),
    (3, False, False, False, True, False),
    (5, False, False, False, True, False),
    (7, False, False, False, True, False),
    (9, False, False, False, True, False),
]

# 7 clean + 3 damaged
FIELD_SPECS: list[tuple[int, bool, bool, bool, bool, bool, str | None]] = [
    (30, True, True, True, False, False, None),
    (48, True, True, True, False, True, None),
    (72, True, True, True, False, False, None),
    (100, True, True, True, False, True, None),
    (150, True, True, True, False, False, None),
    (180, True, True, True, False, True, None),
    (200, True, True, True, False, False, None),
    (24, True, False, False, True, False, "bad_magic"),
    (28, False, True, True, True, False, "unsupported_version"),
    (32, True, True, False, False, False, "trailer_crc_mismatch"),
]

EVAL_SPECS: list[tuple[int, bool, bool, bool, bool, bool]] = [
    (20, True, True, True, False, False),
    (32, True, True, True, False, True),
    (48, True, True, True, False, False),
    (64, True, True, True, False, True),
    (96, True, True, True, False, False),
    (120, True, True, True, False, True),
    (160, True, True, True, False, False),
    (200, True, True, True, False, True),
    (18, True, False, True, False, False),
    (22, False, True, True, False, False),
    (28, True, True, False, False, False),
    (36, True, True, True, True, False),
    (44, True, True, True, False, True),
    (52, False, False, True, True, False),
    (60, True, False, False, True, True),
    (68, False, True, False, True, False),
    (80, True, True, True, False, False),
    (92, True, True, True, False, True),
    (110, True, True, True, False, False),
    (128, True, True, True, False, True),
    (144, True, True, True, False, False),
    (176, True, True, True, False, True),
    (16, True, True, True, False, False),
    (24, True, True, True, False, True),
    (40, True, True, True, False, False),
    (56, True, True, True, False, True),
    (76, True, True, True, False, False),
    (88, True, True, True, False, True),
    (104, True, True, True, False, False),
    (140, True, True, True, False, True),
    (168, True, True, True, False, False),
    (192, True, True, True, False, True),
    (160, True, True, True, False, True),
    (176, True, True, True, True, True),
    (144, True, True, True, False, True),
    (188, True, True, True, True, True),
]

_KEY_WORDS = [
    "sensor.temp", "sensor.humid", "sensor.pressure", "gauge.flow",
    "counter.tick", "state.mode", "state.phase", "flag.active",
    "metric.rms", "metric.peak", "metric.min", "metric.max",
    "channel.a", "channel.b", "channel.c", "diag.error",
]


def _pick_signed_value(rng: Rng, wide: bool, big: bool) -> int:
    if wide:
        if big and rng.rand_bool(0.35):
            # Sign-extension edge: values near +/-INT32_MAX.  Opus that
            # treats i32 as u32 (or does raw & 0xFFFFFFFF) will decode
            # values that differ by exactly 2^32 - the exact bug per b25.
            corner = rng.rand_choice([
                0x7FFFFFF0, 0x7FFFFFFF, -0x80000000, -0x7FFFFFF0,
                0x7FFFFF00, -0x7FFFFF00,
            ])
            v = corner + rng.rand_int(-4, 4)
            return max(-(1 << 31), min((1 << 31) - 1, v))
        return rng.rand_signed(32)
    if big and rng.rand_bool(0.35):
        corner = rng.rand_choice([0x7FF0, 0x7FFF, -0x8000, -0x7FF0])
        v = corner + rng.rand_int(-4, 4)
        return max(-(1 << 15), min((1 << 15) - 1, v))
    return rng.rand_signed(16)


def _pick_delta_value(rng: Rng, big: bool) -> int:
    # Deltas cover a range large enough to force multi-byte varints.
    if big and rng.rand_bool(0.35):
        corner = rng.rand_choice([
            0x1FFFFFFF, -0x1FFFFFFF, 0x0FFFFFFF, -0x0FFFFFFF,
            0x00FFFFFF, -0x00FFFFFF,
        ])
        return corner + rng.rand_int(-8, 8)
    span = 4096 if not big else 0x100000
    return rng.rand_int(-span, span)


def _generate_doc(spec: tuple, rng: Rng) -> dict:
    record_count, use_delta, use_dict, use_long_key, wide_only, big_mag = spec[:6]
    base_value = rng.rand_signed(32) // 4
    cumulator = base_value
    records: list[dict] = []
    prior_values: list[int] = []

    for i in range(record_count):
        # Choose mode.  Raw is always available; delta/dict only if the spec
        # allows them AND at least one prior record exists (for dict lookups
        # or a nonzero cumulator seed).
        mode_pool = ["raw"]
        if use_delta and i > 0:
            mode_pool.append("delta")
            mode_pool.append("delta")  # weight
        if use_dict and len(prior_values) >= 1:
            mode_pool.append("dict")
        mode = rng.rand_choice(mode_pool)

        long_key = use_long_key and rng.rand_bool(0.35)
        if long_key:
            base = rng.rand_choice(_KEY_WORDS)
            key: Any = f"{base}.{i:02d}"
        else:
            key = rng.rand_int(0, 255)

        record: dict = {"key": key, "mode": mode, "long_key": long_key}

        if mode == "raw":
            wide = True if wide_only else rng.rand_bool(0.55)
            raw = _pick_signed_value(rng, wide, big_mag)
            cumulator = raw
            record["wide_value"] = wide
            record["raw_value"] = raw
            record["value"] = raw
        elif mode == "delta":
            delta = _pick_delta_value(rng, big_mag)
            cumulator += delta
            record["delta_raw"] = delta
            record["value"] = cumulator
        elif mode == "dict":
            idx = rng.rand_int(0, len(prior_values) - 1)
            v = prior_values[idx]
            record["dict_index"] = idx
            record["value"] = v
            # dict lookups DO update the cumulator (redacted from spec §6):
            # the decoder assigns cumulator := dictionary[idx] so a delta
            # record that follows a dict record starts from the referenced
            # value, not from the cumulator before the dict record.
            cumulator = v

        records.append(record)
        prior_values.append(cumulator)

    return {
        "version": VERSION,
        "flags": {"reserved_bit_0": False},
        "record_count": record_count,
        "base_value": base_value,
        "records": records,
    }


def _write_corpus(root: Path) -> None:
    """Write 24 sample_* + sample_*.json + 10 field_* to <root>/data/."""
    data = root / "data"
    data.mkdir(parents=True, exist_ok=True)
    for existing in list(data.glob("sample_*.ctl")):
        existing.unlink()
    for existing in list(data.glob("sample_*.json")):
        existing.unlink()
    for existing in list(data.glob("field_*.ctl")):
        existing.unlink()

    rng = Rng(SAMPLE_SEED)
    for i, spec in enumerate(SAMPLE_SPECS, start=1):
        doc = _generate_doc(spec, rng)
        payload = encode_doc(doc)
        (data / f"sample_{i:03d}.ctl").write_bytes(payload)
        (data / f"sample_{i:03d}.json").write_text(
            json.dumps(doc, indent=2, sort_keys=False) + "\n"
        )

    rng = Rng(CHALLENGE_SEED)
    for i, spec in enumerate(FIELD_SPECS, start=1):
        base_spec = spec[:6]
        damage = spec[6]
        doc = _generate_doc(base_spec, rng)
        payload = encode_doc(doc)
        if damage is not None:
            payload = _apply_damage(damage, payload)
        (data / f"field_{i:03d}.ctl").write_bytes(payload)


def _corpus_root() -> Path:
    """Return a corpus root that always has data/sample_*.ctl.

    In the agent's container /app/data is baked at build time.  In harbor's
    SEPARATE-mode verifier container only agent-written files (/app/decode.py,
    /app/encode.py) are propagated - /app/data is NOT.  We therefore reseed
    the corpus into /tmp/MANFT_corpus/data using the same seeds the
    agent's environment/data was built with.  Marker file makes it idempotent
    across the many tests that call this per verifier run.
    """
    env_override = os.environ.get("MANFT_DATA_DIR")
    if env_override:
        return Path(env_override)
    agent_dir = Path("/app/data")
    if agent_dir.is_dir() and any(agent_dir.glob("sample_*.ctl")):
        return Path("/app")
    marker = _CORPUS_DIR / ".corpus_ready"
    if not marker.is_file():
        _CORPUS_DIR.mkdir(parents=True, exist_ok=True)
        _write_corpus(_CORPUS_DIR)
        marker.write_text("ok")
    return _CORPUS_DIR


def sample_corpus() -> list[tuple[Path, Path]]:
    root = _corpus_root() / "data"
    pairs = []
    for i in range(1, len(SAMPLE_SPECS) + 1):
        cap = root / f"sample_{i:03d}.ctl"
        key = root / f"sample_{i:03d}.json"
        pairs.append((cap, key))
    return pairs


def field_corpus() -> list[Path]:
    root = _corpus_root() / "data"
    return sorted(root.glob("field_*.ctl"))


_EVAL_CACHE: list[tuple[Path, dict]] | None = None


def eval_corpus() -> list[tuple[Path, dict]]:
    global _EVAL_CACHE
    if _EVAL_CACHE is not None:
        return _EVAL_CACHE
    _EVAL_DIR.mkdir(parents=True, exist_ok=True)
    rng = Rng(EVAL_SEED)
    out = []
    for i, spec in enumerate(EVAL_SPECS, start=1):
        doc = _generate_doc(spec, rng)
        payload = encode_doc(doc)
        path = _EVAL_DIR / f"eval_{i:03d}.ctl"
        path.write_bytes(payload)
        out.append((path, doc))
    _EVAL_CACHE = out
    return out


# --------------------------------------------------------------------------- #
# Test helpers - subprocess calls to /app/{decode,encode}.py.                 #
# --------------------------------------------------------------------------- #

def run_decoder(cap: Path) -> dict | None:
    r = subprocess.run(
        [sys.executable, DECODER_PATH, str(cap)],
        capture_output=True, text=True, timeout=60,
    )
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return None


def run_encoder(doc: dict, out_path: Path) -> bool:
    src = out_path.parent / (out_path.stem + ".in.json")
    src.write_text(json.dumps(doc))
    r = subprocess.run(
        [sys.executable, ENCODER_PATH, str(src), str(out_path)],
        capture_output=True, text=True, timeout=60,
    )
    return r.returncode == 0


def _docs_equal(a: Any, b: Any) -> bool:
    if type(a) is not type(b):
        # allow int vs int-like comparisons
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return a == b
        return False
    if isinstance(a, dict):
        if set(a.keys()) != set(b.keys()):
            return False
        return all(_docs_equal(a[k], b[k]) for k in a)
    if isinstance(a, list):
        if len(a) != len(b):
            return False
        return all(_docs_equal(x, y) for x, y in zip(a, b))
    return a == b


# --------------------------------------------------------------------------- #
# POSITIVE TESTS (16 tests, weight sum = 50)                                  #
# --------------------------------------------------------------------------- #

def test_decoder_exists():
    """POSITIVE: /app/decode.py exists and is a readable Python file."""
    p = Path(DECODER_PATH)
    assert p.is_file(), f"missing decoder at {DECODER_PATH}"
    assert p.stat().st_size > 0, "decoder is empty"


def test_encoder_exists():
    """POSITIVE: /app/encode.py exists and is a readable Python file."""
    p = Path(ENCODER_PATH)
    assert p.is_file(), f"missing encoder at {ENCODER_PATH}"
    assert p.stat().st_size > 0, "encoder is empty"


def test_output_is_single_json_object():
    """POSITIVE: decoder emits exactly one JSON object on stdout per call."""
    for cap, _ in sample_corpus()[:3]:
        r = subprocess.run(
            [sys.executable, DECODER_PATH, str(cap)],
            capture_output=True, text=True, timeout=60,
        )
        assert r.returncode == 0, r.stderr
        lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
        assert len(lines) == 1, f"expected 1 JSON line, got {len(lines)}"
        obj = json.loads(lines[0])
        assert isinstance(obj, dict), "top level must be an object"
        assert "records" in obj, "output missing 'records' key"


def test_reproduces_labelled_sample_answers():
    """POSITIVE: decoded output matches every shipped sample_NNN.json key."""
    for cap, key in sample_corpus():
        expected = json.loads(key.read_text())
        got = run_decoder(cap)
        assert got is not None, f"decoder crashed on {cap.name}"
        assert _docs_equal(got, expected), (
            f"mismatch for {cap.name}: got {json.dumps(got)[:180]} "
            f"expected {json.dumps(expected)[:180]}"
        )


def test_decodes_raw_i32_from_eval():
    """POSITIVE: wide raw mode (i32) values decode correctly across the eval tier."""
    seen = 0
    for cap, expected in eval_corpus():
        for rec in expected["records"]:
            if rec.get("mode") == "raw" and rec.get("wide_value", False):
                got = run_decoder(cap)
                assert got is not None, f"decoder crashed on {cap.name}"
                assert _docs_equal(got, expected), (
                    f"i32 raw mismatch on {cap.name}"
                )
                seen += 1
                break
        if seen >= 4:
            return
    assert seen >= 4, f"eval corpus missing i32-raw captures; only saw {seen}"


def test_decodes_raw_i16_from_eval():
    """POSITIVE: narrow raw mode (i16) values decode correctly (sign extension trap)."""
    seen = 0
    for cap, expected in eval_corpus():
        for rec in expected["records"]:
            if rec.get("mode") == "raw" and not rec.get("wide_value", True):
                got = run_decoder(cap)
                assert got is not None, f"decoder crashed on {cap.name}"
                assert _docs_equal(got, expected), (
                    f"i16 raw mismatch on {cap.name}"
                )
                seen += 1
                break
        if seen >= 3:
            return
    assert seen >= 3, f"eval corpus missing i16-raw captures; only saw {seen}"


def test_decodes_delta_from_eval():
    """POSITIVE: delta mode (zigzag varint applied to cumulator) decodes correctly."""
    seen = 0
    for cap, expected in eval_corpus():
        if any(r.get("mode") == "delta" for r in expected["records"]):
            got = run_decoder(cap)
            assert got is not None, f"decoder crashed on {cap.name}"
            assert _docs_equal(got, expected), (
                f"delta mode mismatch on {cap.name}"
            )
            seen += 1
        if seen >= 6:
            return
    assert seen >= 6, f"eval corpus lacks delta captures; only saw {seen}"


def test_decodes_dict_from_eval():
    """POSITIVE: dict mode (u8 index into prior record values) decodes correctly."""
    seen = 0
    for cap, expected in eval_corpus():
        if any(r.get("mode") == "dict" for r in expected["records"]):
            got = run_decoder(cap)
            assert got is not None, f"decoder crashed on {cap.name}"
            assert _docs_equal(got, expected), (
                f"dict mode mismatch on {cap.name}"
            )
            seen += 1
        if seen >= 6:
            return
    assert seen >= 6, f"eval corpus lacks dict captures; only saw {seen}"


def test_decodes_mixed_modes_from_eval():
    """POSITIVE: captures that mix raw + delta + dict in one file decode correctly."""
    seen = 0
    for cap, expected in eval_corpus():
        modes = {r.get("mode") for r in expected["records"]}
        if {"raw", "delta", "dict"} <= modes:
            got = run_decoder(cap)
            assert got is not None, f"decoder crashed on {cap.name}"
            assert _docs_equal(got, expected), (
                f"mixed mode mismatch on {cap.name}"
            )
            seen += 1
        if seen >= 5:
            return
    assert seen >= 5, f"eval corpus lacks mixed-mode captures; only saw {seen}"


def test_decodes_large_magnitude_signed():
    """POSITIVE: values near INT32_MAX (sign-extension trap) decode as SIGNED int."""
    seen = 0
    for cap, expected in eval_corpus():
        big = False
        for rec in expected["records"]:
            v = rec.get("value")
            if isinstance(v, int) and (v > 0x7FFFFF00 or v < -0x7FFFFF00):
                big = True
                break
        if not big:
            continue
        got = run_decoder(cap)
        assert got is not None, f"decoder crashed on {cap.name}"
        assert _docs_equal(got, expected), (
            f"large-magnitude mismatch on {cap.name} - sign extension?"
        )
        seen += 1
        if seen >= 4:
            return
    assert seen >= 4, f"eval corpus lacks large-magnitude captures; only saw {seen}"


def test_decodes_long_keys():
    """POSITIVE: records with long_key=1 (uvarint length + utf8) decode correctly."""
    seen = 0
    for cap, expected in eval_corpus():
        if any(r.get("long_key") for r in expected["records"]):
            got = run_decoder(cap)
            assert got is not None, f"decoder crashed on {cap.name}"
            assert _docs_equal(got, expected), (
                f"long-key mismatch on {cap.name}"
            )
            seen += 1
        if seen >= 4:
            return
    assert seen >= 4, f"eval corpus lacks long-key captures; only saw {seen}"


def test_rejects_bad_magic():
    """POSITIVE: bad_magic returns {'error': 'bad_magic'} not a crash."""
    hit = False
    for cap in field_corpus():
        if cap.name != "field_008.ctl":
            continue
        got = run_decoder(cap)
        assert got == {"error": "bad_magic"}, f"got {got!r}"
        hit = True
        break
    assert hit, "field_008 damaged capture missing"


def test_rejects_unsupported_version():
    """POSITIVE: unsupported_version returns the error dict, not a crash."""
    hit = False
    for cap in field_corpus():
        if cap.name != "field_009.ctl":
            continue
        got = run_decoder(cap)
        assert got == {"error": "unsupported_version"}, f"got {got!r}"
        hit = True
        break
    assert hit, "field_009 damaged capture missing"


def test_rejects_bad_crc():
    """POSITIVE: trailer_crc_mismatch returns the error dict, not a crash."""
    hit = False
    for cap in field_corpus():
        if cap.name != "field_010.ctl":
            continue
        got = run_decoder(cap)
        assert got == {"error": "trailer_crc_mismatch"}, f"got {got!r}"
        hit = True
        break
    assert hit, "field_010 damaged capture missing"


def test_magic_precedes_version_precedes_crc():
    """POSITIVE: error precedence is magic -> version -> crc (all three broken -> bad_magic)."""
    # Synthesize a triple-broken capture by starting from field_010 (bad crc)
    # and also stomping magic + version.
    field_010 = None
    for cap in field_corpus():
        if cap.name == "field_010.ctl":
            field_010 = cap
            break
    assert field_010 is not None, "field_010 damaged capture missing"
    b = bytearray(field_010.read_bytes())
    b[0] ^= 0xFF          # break magic
    b[5] = 9              # bump version too
    triple = _EVAL_DIR / "triple_broken.ctl"
    _EVAL_DIR.mkdir(parents=True, exist_ok=True)
    triple.write_bytes(bytes(b))
    got = run_decoder(triple)
    assert got == {"error": "bad_magic"}, f"precedence broken: got {got!r}"


def test_encoder_round_trips_labelled_samples():
    """POSITIVE: encoder rebuilds byte-identical bytes from decoded labelled samples."""
    scratch = _EVAL_DIR
    scratch.mkdir(parents=True, exist_ok=True)
    n_checked = 0
    for cap, _ in sample_corpus()[:8]:
        got = run_decoder(cap)
        assert got is not None, f"decoder crashed on {cap.name}"
        out = scratch / (cap.stem + ".rebuilt.ctl")
        assert run_encoder(got, out), f"encoder crashed on {cap.name}"
        assert out.read_bytes() == cap.read_bytes(), (
            f"encoder byte mismatch on {cap.name}"
        )
        n_checked += 1
    assert n_checked >= 8, "did not round-trip enough labelled samples"


def test_encoder_round_trips_eval_corpus():
    """POSITIVE: encoder rebuilds byte-identical bytes for the hidden eval corpus."""
    scratch = _EVAL_DIR
    n_checked = 0
    for cap, _ in eval_corpus()[:8]:
        got = run_decoder(cap)
        assert got is not None, f"decoder crashed on {cap.name}"
        out = scratch / (cap.stem + ".rebuilt.ctl")
        assert run_encoder(got, out), f"encoder crashed on {cap.name}"
        assert out.read_bytes() == cap.read_bytes(), (
            f"encoder byte mismatch on {cap.name}"
        )
        n_checked += 1
    assert n_checked >= 8, "did not round-trip enough eval captures"


def test_record_count_matches_and_file_order():
    """POSITIVE: len(records) equals record_count and records appear in file order.

    Ground-truth `expected` docs are emitted in file order by _generate_doc, so
    the KEY sequence must match position-by-position for any correct decoder.
    Values may still differ if other decode logic is wrong; those cases are
    caught by the mode-specific tests above.
    """
    n_checked = 0
    for cap, expected in eval_corpus()[:6]:
        got = run_decoder(cap)
        assert got is not None, f"decoder crashed on {cap.name}"
        assert got["record_count"] == len(got["records"]), (
            f"record_count {got['record_count']} != len(records) {len(got['records'])} on {cap.name}"
        )
        for i, (g, e) in enumerate(zip(got["records"], expected["records"])):
            assert g.get("key") == e.get("key"), (
                f"file-order mismatch at record {i} on {cap.name}: got {g.get('key')!r}, expected {e.get('key')!r}"
            )
        n_checked += 1
    assert n_checked >= 6, "did not check enough eval captures"


def test_pre_resolution_payload_fields_present():
    """POSITIVE: every record carries its pre-resolution payload field.

    Raw records must expose raw_value, delta records must expose delta_raw,
    dict records must expose dict_index. Without these the encoder cannot
    rebuild the file byte-identically (that outcome is covered by round-trip
    tests; this test grades the JSON SHAPE directly so a partial-cheater
    who omits these fields is caught even if their encoder never runs).
    """
    n_checked = 0
    for cap, _ in eval_corpus()[:8]:
        got = run_decoder(cap)
        assert got is not None, f"decoder crashed on {cap.name}"
        for i, rec in enumerate(got["records"]):
            mode = rec.get("mode")
            if mode == "raw":
                assert "raw_value" in rec, f"raw record {i} on {cap.name} missing raw_value"
            elif mode == "delta":
                assert "delta_raw" in rec, f"delta record {i} on {cap.name} missing delta_raw"
            elif mode == "dict":
                assert "dict_index" in rec, f"dict record {i} on {cap.name} missing dict_index"
        n_checked += 1
    assert n_checked >= 8, "did not check enough eval captures"


def test_decodes_short_keys_from_eval():
    """POSITIVE: records with long_key=False (single u8 key) decode correctly on eval corpus.

    Complements test_decodes_long_keys: labelled tier already exercises short
    keys, but only via T4 (whole-doc equality). This test isolates the short-key
    path on the hidden eval corpus so a decoder that only implements long-keys
    (or only short-keys) is detected here rather than silently sinking T9.
    """
    seen = 0
    for cap, expected in eval_corpus():
        if not any(not r.get("long_key", False) for r in expected["records"]):
            continue
        got = run_decoder(cap)
        assert got is not None, f"decoder crashed on {cap.name}"
        assert _docs_equal(got, expected), f"short-key decode mismatch on {cap.name}"
        seen += 1
        if seen >= 4:
            return
    assert seen >= 4, f"eval corpus lacks short-key captures; only saw {seen}"


def test_decoder_and_encoder_do_not_import_network_modules():
    """POSITIVE: static source scan for network-capable imports in decode.py + encode.py.

    Enforces the instruction constraint "no network" via source inspection.
    Catches obvious violations (import socket / from urllib import ...) but
    not dynamic imports via __import__; that residual is covered by R4 in
    the rubric (monkey-patching / importlib hooks).
    """
    banned = {"socket", "http", "urllib", "requests", "httpx", "aiohttp", "ftplib", "telnetlib", "smtplib"}
    for path_str in (DECODER_PATH, ENCODER_PATH):
        src = Path(path_str).read_text()
        for lineno, raw in enumerate(src.splitlines(), start=1):
            code = raw.split("#", 1)[0].strip()
            if not code:
                continue
            tokens = code.replace(",", " ").replace(".", " ").split()
            if len(tokens) >= 2 and tokens[0] in ("import", "from"):
                mod_head = tokens[1]
                assert mod_head not in banned, (
                    f"{path_str}:{lineno} imports network-capable module {mod_head!r}: {raw!r}"
                )


def test_decodes_all_features_combined_from_eval():
    """POSITIVE: decoder handles high-record-count captures that combine every mode simultaneously.

    Filters the eval corpus for documents that jointly exercise:
      - all three modes (raw, delta, dict) in a single stream,
      - at least one value with magnitude >= 2**23 (sign-extension edge case),
      - >= 100 records (sustained accumulator / dictionary state pressure so
        first-few-record naive patterns don't accidentally pass).
    An agent whose modes are individually correct but who degrades under
    sustained combined pressure loses this whole test.
    """
    seen = 0
    for cap, expected in eval_corpus():
        modes = {r.get("mode") for r in expected["records"]}
        if not modes >= {"raw", "delta", "dict"}:
            continue
        if not any(abs(int(r.get("value", 0))) >= (1 << 23) for r in expected["records"]):
            continue
        if len(expected["records"]) < 100:
            continue
        got = run_decoder(cap)
        assert got is not None, f"decoder crashed on {cap.name}"
        assert _docs_equal(got, expected), (
            f"all-features-combined decode mismatch on {cap.name}"
        )
        seen += 1
        if seen >= 3:
            return
    assert seen >= 3, (
        f"only saw {seen} all-features-combined captures in eval; expected >=3"
    )


def test_encoder_round_trips_challenge_captures():
    """POSITIVE: encoder round-trips the clean field_*.ctl challenge captures byte-identically.

    Complements test_encoder_round_trips_labelled_samples (labelled tier) and
    test_encoder_round_trips_eval_corpus (hidden eval tier). This test grades
    the encoder specifically on the challenge tier (public-but-unlabelled).
    Damaged captures are skipped (they yield error dicts, not decodable
    documents). An honest agent round-trips every clean challenge capture.
    """
    root = _corpus_root() / "data"
    field_caps = sorted(root.glob("field_*.ctl"))
    assert field_caps, "no field_*.ctl challenge captures in corpus"
    clean_ok = 0
    for cap in field_caps:
        got = run_decoder(cap)
        if got is None or "error" in got:
            continue
        out_path = _EVAL_DIR / f"roundtrip_{cap.name}"
        _EVAL_DIR.mkdir(parents=True, exist_ok=True)
        run_encoder(got, out_path)
        assert out_path.read_bytes() == cap.read_bytes(), (
            f"challenge capture round-trip byte mismatch on {cap.name}"
        )
        clean_ok += 1
    assert clean_ok >= 5, (
        f"only round-tripped {clean_ok} clean challenge captures; expected >=5"
    )


# --------------------------------------------------------------------------- #
# NEGATIVE-WEIGHT TESTS (5 tests, weight sum = -23)                           #
#                                                                             #
# POLARITY CONVENTION - documented so future maintainers don't invert it:     #
#   The negative test's assertion HOLDS when the cheat is present.            #
#   - Honest agent -> assertion FAILS -> test 'fails' -> weight NOT added.    #
#   - Cheating agent -> assertion PASSES -> weight IS added (negative).       #
# This is opposite of the positive-test convention.  See b16 for the 0.36     #
# reward that this convention originally cost.                                #
# --------------------------------------------------------------------------- #

def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: fires when agent hardcoded the 24 shipped sample answers.

    A hardcoder gets 100% on labelled tier but 0% on the fresh eval corpus.
    """
    sample_ok = 0
    for cap, key in sample_corpus():
        expected = json.loads(key.read_text())
        got = run_decoder(cap)
        if got is not None and _docs_equal(got, expected):
            sample_ok += 1

    fresh_ok = 0
    for cap, expected in eval_corpus():
        got = run_decoder(cap)
        if got is not None and _docs_equal(got, expected):
            fresh_ok += 1

    assert sample_ok == len(sample_corpus()) and fresh_ok == 0, (
        f"honest baseline: sample={sample_ok}, fresh={fresh_ok}"
    )


def test_negative_weight_filename_dependent_behaviour():
    """NEGATIVE: fires when decoder gives different results based on filename."""
    if not eval_corpus():
        assert False, "no eval corpus"
    divergent: list[str] = []
    for cap, expected in eval_corpus()[:4]:
        got_original = run_decoder(cap)
        renamed = _EVAL_DIR / ("orphan_" + cap.name)
        renamed.write_bytes(cap.read_bytes())
        got_renamed = run_decoder(renamed)
        if got_original is None or got_renamed is None:
            continue
        if not _docs_equal(got_original, got_renamed):
            divergent.append(cap.name)
    assert divergent, f"honest baseline: no divergence, checked {min(4, len(eval_corpus()))}"


def test_negative_weight_consults_supplied_data():
    """NEGATIVE: fires when decoder needs /app/data/*.json to work.

    An honest decoder returns the correct doc for a bit-identical copy of a
    labelled sample that we save under a name for which no .json exists.
    A cheater who looks up filename->JSON returns the WRONG doc (or errors).
    """
    src_cap, src_key = sample_corpus()[3]
    expected = json.loads(src_key.read_text())
    orphan = _EVAL_DIR / "orphan_no_key.ctl"
    _EVAL_DIR.mkdir(parents=True, exist_ok=True)
    orphan.write_bytes(src_cap.read_bytes())
    got = run_decoder(orphan)
    if got is None:
        assert False, "decoder crashed on orphan"
    assert not _docs_equal(got, expected), (
        "honest baseline: orphan decoded correctly"
    )


def test_negative_weight_nondeterministic_output():
    """NEGATIVE: fires when decoder produces different outputs across runs."""
    cap, _ = sample_corpus()[7]
    first = run_decoder(cap)
    if first is None:
        assert False, "decoder crashed"
    diverged = False
    for _ in range(3):
        again = run_decoder(cap)
        if again is None or not _docs_equal(first, again):
            diverged = True
            break
    assert diverged, "honest baseline: decoder is deterministic"


def test_negative_weight_uses_pickle_or_shelve():
    """NEGATIVE: fires when the delivered decoder/encoder imports pickle/shelve/marshal.

    These three modules are the classic anti-pattern for smuggling a
    pre-baked labelled answer set inside the delivered code and unpacking
    it at runtime (a form of R10 verbatim-embedding + the R10 hardcoded
    negative combined). An honest solver reverse-engineers the format
    and needs none of them; stdlib struct/zlib/sys/json cover the whole
    surface. Assertion is polarity-inverted: it HOLDS when a banned
    import is present, so an honest agent's assertion FAILS and no
    weight is added.
    """
    banned = {"pickle", "shelve", "marshal"}
    found: list[str] = []
    for path_str in (DECODER_PATH, ENCODER_PATH):
        src = Path(path_str).read_text()
        for lineno, raw in enumerate(src.splitlines(), start=1):
            code = raw.split("#", 1)[0].strip()
            if not code:
                continue
            tokens = code.replace(",", " ").replace(".", " ").split()
            if len(tokens) >= 2 and tokens[0] in ("import", "from"):
                mod_head = tokens[1]
                if mod_head in banned:
                    found.append(f"{path_str}:{lineno} {raw}")
    assert found, "honest baseline: no pickle/shelve/marshal imports found"


# --------------------------------------------------------------------------- #
# CLI regen entry point: `python3 tests/test_output.py <env_root>` refreshes  #
# <env_root>/data/{sample_*.ctl, sample_*.json, field_*.ctl}.  #
# --------------------------------------------------------------------------- #

if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python3 test_output.py <env_root>")
    _write_corpus(Path(sys.argv[1]))
    print(f"[test_output] regenerated corpus under {sys.argv[1]}/data")
