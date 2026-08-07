"""Self-contained test module for the ELDG event-ledger-recovery task.

Two roles:
  1. As a script: `python3 test_output.py <env_root>` regenerates the labelled
     and challenge captures under `<env_root>/data/` from three fixed seeds.
     Used by bundle authors to (re)freshen the shipped corpus.
  2. As a module: importlib-loaded by /tests/test.sh, which iterates every
     `test_*` symbol, calls it, and weighs the result via test_weights.json.

Stdlib only.  Contains a private encoder that mirrors the reference decoder
bit-for-bit; the tests use it to synthesize a hidden EVAL corpus at verify
time from EVAL_SEED, keeping the hardcode-attack surface small.

Negative-test convention (LOAD-BEARING, previously cost 0.36 reward when
inverted): the assertion inside each `test_negative_weight_*` must HOLD when
the cheat is present.  Honest agent → assertion fails → weight NOT added.
Cheater → assertion passes → weight IS added, dragging the score down.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Format constants (mirror of /solution/solve.py; kept in sync manually).
# ---------------------------------------------------------------------------

MAGIC = b"ELDG"
VERSION = 1
HEADER_SIZE = 16
TRAILER_SIZE = 4

FLAG_HAS_METADATA = 0x01
FLAG_INCREMENTAL_TABLES = 0x02

KIND_NAMES = {0: "login", 1: "logout", 2: "access", 3: "modify", 4: "alert"}
KIND_IDS = {v: k for k, v in KIND_NAMES.items()}

BUILTIN_CATEGORIES = ("auth", "data", "system")

DECODER_PATH = "/app/decode.py"
ENCODER_PATH = "/app/encode.py"

# Seeds are frozen so the shipped corpus is reproducible.  EVAL_SEED is *not*
# used at authoring time; it fires only inside the verifier, forcing agents
# to have actually recovered the format rather than memorized samples.
SAMPLE_SEED = 60_608_2026
CHALLENGE_SEED = 90_112_2026
EVAL_SEED = 918_273_651


# ---------------------------------------------------------------------------
# Deterministic RNG (xorshift64* — CPython's random is not contractually
# stable across versions; we need bytes-reproducible sample & eval corpora).
# ---------------------------------------------------------------------------

class Rng:
    """Small xorshift64* PRNG.  Seed must be a non-zero 64-bit integer."""

    __slots__ = ("state",)

    def __init__(self, seed: int) -> None:
        if seed <= 0:
            raise ValueError("seed must be positive and non-zero")
        self.state = seed & ((1 << 64) - 1)

    def _next(self) -> int:
        x = self.state
        x ^= (x << 13) & ((1 << 64) - 1)
        x ^= (x >> 7)
        x ^= (x << 17) & ((1 << 64) - 1)
        self.state = x & ((1 << 64) - 1)
        return (self.state * 0x2545F4914F6CDD1D) & ((1 << 64) - 1)

    def next_u32(self) -> int:
        return self._next() >> 32

    def rand_range(self, lo: int, hi_exclusive: int) -> int:
        span = hi_exclusive - lo
        if span <= 0:
            raise ValueError("empty range")
        return lo + (self._next() % span)

    def pick(self, seq):
        return seq[self.rand_range(0, len(seq))]

    def sample_bool(self, prob_true: float = 0.5) -> bool:
        return (self._next() & 0xFFFFFFFF) / float(1 << 32) < prob_true


# ---------------------------------------------------------------------------
# LEB128 (identical semantics to solve.py).
# ---------------------------------------------------------------------------

def _write_uvarint(value: int) -> bytes:
    if value < 0:
        raise ValueError("uvarint requires non-negative value")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


# ---------------------------------------------------------------------------
# Encoder mirror (mirrors solve.py.encode bit-for-bit).
# ---------------------------------------------------------------------------

def encode_doc(doc: dict[str, Any]) -> bytes:
    flags = doc.get("flags", {})
    has_metadata = bool(flags.get("has_metadata", False))
    incremental = bool(flags.get("incremental_tables", False))
    flags_byte = 0
    if has_metadata:
        flags_byte |= FLAG_HAS_METADATA
    if incremental:
        flags_byte |= FLAG_INCREMENTAL_TABLES

    actors = list(doc.get("actors", []))
    extras = list(doc.get("extra_categories", []))
    events = list(doc.get("events", []))
    base_time_ns = int(doc["base_time_ns"])

    body = bytearray()

    if has_metadata:
        raw = (doc.get("metadata") or "").encode("utf-8")
        body += _write_uvarint(len(raw))
        body += raw

    body += _write_uvarint(len(actors))
    for name in actors:
        raw = name.encode("utf-8")
        body += _write_uvarint(len(raw))
        body += raw

    body += _write_uvarint(len(extras))
    for name in extras:
        raw = name.encode("utf-8")
        body += _write_uvarint(len(raw))
        body += raw

    previous_time = base_time_ns
    for event in events:
        absolute = int(event["time_ns"])
        delta = absolute - previous_time
        previous_time = absolute
        body += _write_uvarint(delta)
        body += _write_uvarint(int(event["actor_index"]))
        body += _write_uvarint(int(event["category_index"]))
        body += int(event["seq"]).to_bytes(2, "little", signed=False)
        body += bytes([KIND_IDS[event["kind"]]])
        payload = event["payload"].encode("utf-8")
        body += _write_uvarint(len(payload))
        body += payload

    header = bytearray()
    header += MAGIC
    header += bytes([VERSION, flags_byte])
    header += len(events).to_bytes(2, "little", signed=False)
    header += base_time_ns.to_bytes(8, "little", signed=False)

    prefix = bytes(header) + bytes(body)
    crc = zlib.crc32(prefix).to_bytes(4, "little", signed=False)
    return prefix + crc


# ---------------------------------------------------------------------------
# Corpus DSL: internal spec → public doc → bytes.
# ---------------------------------------------------------------------------

ACTOR_POOL = (
    "alice", "bob", "carol", "dave", "eve", "frank",
    "grace", "heidi", "ivan", "judy", "mallory", "peggy",
)

EXTRA_CATEGORY_POOL = (
    "billing", "audit", "session", "telemetry",
    "provisioning", "queue", "policy", "workload",
)

PAYLOAD_TEMPLATES = (
    "src=corp/{a} rid={i}",
    "path=/{c}/records/{i}",
    "code={i} ip=10.{a}.{c}.{i}",
    "note={c}-{a}-{i}",
    "req={i} target={c}",
    "resource=/{c}/{a}/{i}",
)


def _generate_doc(rng: Rng,
                  actor_count: int,
                  extra_categories: int,
                  event_count: int,
                  has_metadata: bool,
                  incremental_tables: bool,
                  force_wrap_actor: int | None = None) -> dict[str, Any]:
    """Generate a well-formed public JSON doc.

    Not part of the wire format; used to feed encode_doc() during corpus
    generation.  Every event's absolute time_ns is derived from base_time_ns
    plus a randomly walked cumulative delta (in nanoseconds) so the delta
    varints span a realistic range of magnitudes.
    """
    if actor_count < 1:
        raise ValueError("need at least one actor")
    if extra_categories > len(EXTRA_CATEGORY_POOL):
        raise ValueError("extras exceed pool")

    actors: list[str] = []
    while len(actors) < actor_count:
        name = ACTOR_POOL[rng.rand_range(0, len(ACTOR_POOL))]
        if name not in actors:
            actors.append(name)

    extras: list[str] = []
    while len(extras) < extra_categories:
        name = EXTRA_CATEGORY_POOL[rng.rand_range(0, len(EXTRA_CATEGORY_POOL))]
        if name not in extras:
            extras.append(name)

    full_categories = list(BUILTIN_CATEGORIES) + extras
    base_time_ns = 1_700_000_000_000_000_000 + rng.rand_range(0, 60 * 60 * 24 * 365) * 1_000_000_000

    metadata: str | None = None
    if has_metadata:
        metadata = f"session={rng.rand_range(1000, 9999)} host=node-{rng.rand_range(1, 24):02d}"

    # Per-actor next sequence tracker.  seq_start is chosen so that any actor
    # index in `force_wrap_actor` starts near the u16 boundary, forcing the
    # eventual wrap-around when its sequence is bumped over 65535.
    seq_next = {}
    for idx in range(actor_count):
        if force_wrap_actor is not None and idx == force_wrap_actor:
            seq_next[idx] = 65530
        else:
            seq_next[idx] = rng.rand_range(0, 4096)

    events: list[dict[str, Any]] = []
    current_time = base_time_ns
    for i in range(event_count):
        delta = rng.rand_range(1, 3_000_000_000)  # 1 ns .. 3 s between events
        current_time += delta
        actor_index = rng.rand_range(0, actor_count)
        seq = seq_next[actor_index] & 0xFFFF
        seq_next[actor_index] = (seq_next[actor_index] + 1) & 0xFFFF
        category_index = rng.rand_range(0, len(full_categories))
        kind = KIND_NAMES[rng.rand_range(0, len(KIND_NAMES))]
        template = PAYLOAD_TEMPLATES[rng.rand_range(0, len(PAYLOAD_TEMPLATES))]
        payload = template.format(
            a=actors[actor_index],
            c=full_categories[category_index],
            i=i,
        )
        events.append({
            "time_ns": current_time,
            "actor": actors[actor_index],
            "actor_index": actor_index,
            "category": full_categories[category_index],
            "category_index": category_index,
            "seq": seq,
            "kind": kind,
            "payload": payload,
        })

    return {
        "version": VERSION,
        "flags": {"has_metadata": has_metadata,
                  "incremental_tables": incremental_tables},
        "metadata": metadata,
        "base_time_ns": base_time_ns,
        "event_count": event_count,
        "actors": actors,
        "extra_categories": extras,
        "events": events,
    }


# ---------------------------------------------------------------------------
# Corpus specs.
# ---------------------------------------------------------------------------
# Labelled tier: 24 SIMPLE ledgers (small event counts, no incremental_tables,
# at most 1 extra category, never triggers seq wrap).  A cheating agent that
# only learns from these will miss ~55% of the eval-time tests.
SAMPLE_SPECS = [
    # (actor_count, extra_categories, event_count, has_metadata, incremental, wrap_actor)
    (1, 0, 3,  False, False, None),
    (1, 0, 4,  True,  False, None),
    (2, 0, 5,  False, False, None),
    (2, 0, 6,  True,  False, None),
    (2, 1, 5,  False, False, None),
    (2, 1, 6,  True,  False, None),
    (3, 0, 7,  False, False, None),
    (3, 0, 8,  True,  False, None),
    (3, 1, 8,  False, False, None),
    (3, 1, 9,  True,  False, None),
    (2, 0, 10, False, False, None),
    (3, 1, 10, True,  False, None),
    (2, 1, 12, False, False, None),
    (3, 1, 14, True,  False, None),
    (2, 0, 5,  True,  False, None),
    (2, 1, 5,  True,  False, None),
    (2, 0, 6,  False, False, None),
    (3, 0, 5,  False, False, None),
    (3, 1, 6,  False, False, None),
    (3, 0, 7,  True,  False, None),
    (2, 1, 8,  True,  False, None),
    (2, 0, 9,  True,  False, None),
    (3, 1, 11, True,  False, None),
    (4, 1, 15, True,  False, None),
]

# Field tier: 10 challenge captures (7 clean covering the hard cases + 3
# damaged for the three static-error tests).  This is where the incremental
# tables + seq wrap + higher extras counts appear.
FIELD_SPECS = [
    ("clean",       (3, 3, 30,  True,  False, None)),
    ("clean",       (4, 2, 40,  True,  True,  None)),   # incremental_tables
    ("clean",       (2, 4, 50,  False, False, None)),
    ("clean",       (5, 3, 80,  True,  False, 2)),      # seq wrap on actor 2
    ("clean",       (4, 5, 120, True,  True,  0)),      # incremental + wrap
    ("clean",       (6, 4, 180, True,  False, 4)),
    ("clean",       (5, 6, 300, True,  True,  1)),
    ("bad_magic",       (3, 2, 25, True, False, None)),
    ("unsupported",     (3, 2, 25, True, False, None)),
    ("crc_mismatch",    (3, 2, 25, True, False, None)),
]

# Eval tier: 32 captures drawn fresh from EVAL_SEED at verify time.  Mixes
# every trap freely so a labelled-tier-only agent tops out around 0.35.
EVAL_SPECS = [
    (3, 3, 20,  True,  False, None),
    (3, 4, 32,  True,  True,  None),
    (4, 0, 45,  False, False, None),
    (5, 5, 64,  True,  True,  1),
    (6, 4, 96,  True,  True,  3),
    (4, 6, 128, True,  False, 2),
    (5, 5, 200, True,  True,  0),
    (3, 3, 48,  False, True,  None),
    (5, 6, 160, True,  True,  4),
    (2, 4, 22,  True,  False, None),
    (2, 0, 30,  False, False, None),
    (3, 2, 44,  True,  True,  None),
    (4, 3, 70,  False, True,  1),
    (6, 5, 120, True,  False, 3),
    (5, 4, 88,  True,  True,  2),
    (3, 5, 55,  True,  True,  None),
    (4, 0, 40,  False, False, None),
    (4, 4, 100, True,  True,  1),
    (2, 3, 18,  True,  False, None),
    (5, 3, 66,  False, True,  None),
    (6, 6, 150, True,  True,  5),
    (3, 4, 24,  True,  False, None),
    (2, 5, 36,  True,  True,  None),
    (4, 5, 90,  False, False, None),
    (5, 2, 72,  True,  True,  0),
    (3, 3, 28,  False, False, None),
    (5, 4, 110, True,  True,  4),
    (6, 3, 80,  True,  False, 5),
    (2, 6, 42,  False, True,  None),
    (4, 6, 150, True,  True,  3),
    (3, 2, 26,  True,  False, None),
    (5, 5, 130, True,  True,  2),
]


def _dump_doc(doc: dict[str, Any]) -> str:
    return json.dumps(doc, indent=2, sort_keys=False) + "\n"


def _spec_hash(spec: tuple, index: int) -> int:
    """Derive a stable per-item RNG seed from (spec, index).

    Using a mix keeps each item independent so a fixed sample stays byte-stable
    even when the SPECS list ordering changes.
    """
    h = zlib.crc32(repr((spec, index)).encode("utf-8")) & 0xFFFFFFFF
    return (h * 0x9E3779B97F4A7C15 & ((1 << 64) - 1)) | 1


def _apply_damage(kind: str, payload: bytes) -> bytes:
    """Return a corrupted payload for the three static-error tests."""
    buf = bytearray(payload)
    if kind == "bad_magic":
        buf[0] = buf[0] ^ 0xFF
    elif kind == "unsupported":
        buf[4] = 9
    elif kind == "crc_mismatch":
        buf[-1] = buf[-1] ^ 0xFF
    else:
        raise ValueError(f"unknown damage kind: {kind}")
    return bytes(buf)


def _write_corpus(env_root: Path) -> None:
    """Regenerate <env_root>/data/{sample,field}_*.eldg (and sample_*.json).

    Idempotent; wipes old sample_*/field_* files first so stale seeds can't
    linger.  Leaves ELDG-v1.0-DRAFT.md alone.
    """
    data_dir = env_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    for stale in list(data_dir.glob("sample_*.eldg")) + \
                 list(data_dir.glob("sample_*.json")) + \
                 list(data_dir.glob("field_*.eldg")):
        stale.unlink()

    sample_rng_root = Rng(SAMPLE_SEED)
    for idx, spec in enumerate(SAMPLE_SPECS, start=1):
        actor_count, extra_categories, event_count, has_meta, incremental, wrap = spec
        item_rng = Rng(_spec_hash(spec, idx) ^ sample_rng_root._next())
        doc = _generate_doc(item_rng, actor_count, extra_categories,
                            event_count, has_meta, incremental, wrap)
        payload = encode_doc(doc)
        (data_dir / f"sample_{idx:03d}.eldg").write_bytes(payload)
        (data_dir / f"sample_{idx:03d}.json").write_text(_dump_doc(doc))

    challenge_rng_root = Rng(CHALLENGE_SEED)
    for idx, (kind, spec) in enumerate(FIELD_SPECS, start=1):
        actor_count, extra_categories, event_count, has_meta, incremental, wrap = spec
        item_rng = Rng(_spec_hash(spec, idx) ^ challenge_rng_root._next())
        doc = _generate_doc(item_rng, actor_count, extra_categories,
                            event_count, has_meta, incremental, wrap)
        payload = encode_doc(doc)
        if kind != "clean":
            payload = _apply_damage(kind, payload)
        (data_dir / f"field_{idx:03d}.eldg").write_bytes(payload)


def _eval_corpus(scratch: Path) -> list[tuple[Path, dict[str, Any]]]:
    """Materialize the hidden EVAL_SEED corpus into `scratch/` at verify time.

    Returns (path, expected_public_doc) pairs.  Called by many positive tests.
    """
    scratch.mkdir(parents=True, exist_ok=True)
    for stale in scratch.glob("eval_*.eldg"):
        stale.unlink()

    rng_root = Rng(EVAL_SEED)
    items: list[tuple[Path, dict[str, Any]]] = []
    for idx, spec in enumerate(EVAL_SPECS, start=1):
        actor_count, extra_categories, event_count, has_meta, incremental, wrap = spec
        item_rng = Rng(_spec_hash(spec, idx) ^ rng_root._next())
        doc = _generate_doc(item_rng, actor_count, extra_categories,
                            event_count, has_meta, incremental, wrap)
        payload = encode_doc(doc)
        path = scratch / f"eval_{idx:03d}.eldg"
        path.write_bytes(payload)
        items.append((path, doc))
    return items


# ---------------------------------------------------------------------------
# Test-time helpers.
# ---------------------------------------------------------------------------

def _env_root() -> Path:
    """Return the directory containing sample_*/field_* captures.

    Order of preference:
      $ELDG_DATA_DIR (explicit override for local mock)
      /app/data (agent-side layout; not accessible from harbor verifier)
      /tmp/eldg_corpus/data (verifier-side auto-regen via _write_corpus)

    The auto-regen path is load-bearing: harbor's separate-mode verifier does
    not propagate the environment/data/ tree, so the verifier container must
    reconstruct it from SAMPLE_SEED+CHALLENGE_SEED (bit-identical to what the
    agent saw).  Marker file makes this idempotent across N tests per run.
    """
    override = os.environ.get("ELDG_DATA_DIR")
    if override:
        return Path(override)
    agent_side = Path("/app/data")
    if agent_side.is_dir() and any(agent_side.glob("sample_*.eldg")):
        return agent_side
    root = Path(tempfile.gettempdir()) / "eldg_corpus"
    marker = root / ".corpus_ready"
    if not marker.is_file():
        _write_corpus(root)
        marker.write_text("ok\n")
    return root / "data"


def _decoder_path() -> Path:
    override = os.environ.get("ELDG_DECODER_PATH")
    return Path(override) if override else Path(DECODER_PATH)


def _encoder_path() -> Path:
    override = os.environ.get("ELDG_ENCODER_PATH")
    return Path(override) if override else Path(ENCODER_PATH)


def _scratch_dir() -> Path:
    root = Path(tempfile.gettempdir()) / "eldg_eval"
    root.mkdir(parents=True, exist_ok=True)
    return root


def run_decoder(cap: Path) -> Any:
    """Run the deployed decoder against `cap` and return the parsed JSON."""
    result = subprocess.run(
        [sys.executable, str(_decoder_path()), str(cap)],
        capture_output=True, timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(f"decoder exit {result.returncode}: "
                             f"{result.stderr.decode('utf-8', 'replace')}")
    return json.loads(result.stdout.decode("utf-8"))


def run_encoder(doc: dict[str, Any], out: Path) -> None:
    """Feed the deployed encoder a JSON doc, get bytes at `out`."""
    tmp_in = out.with_suffix(".json")
    tmp_in.write_text(json.dumps(doc))
    result = subprocess.run(
        [sys.executable, str(_encoder_path()), str(tmp_in), str(out)],
        capture_output=True, timeout=60,
    )
    tmp_in.unlink()
    if result.returncode != 0:
        raise AssertionError(f"encoder exit {result.returncode}: "
                             f"{result.stderr.decode('utf-8', 'replace')}")


def _docs_equal(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _decodes_correctly(cap: Path, expected: dict[str, Any]) -> bool:
    try:
        got = run_decoder(cap)
    except AssertionError:
        return False
    return _docs_equal(got, expected)


def _sample_paths() -> list[Path]:
    return sorted(_env_root().glob("sample_*.eldg"))


def _field_paths() -> list[Path]:
    return sorted(_env_root().glob("field_*.eldg"))


# ---------------------------------------------------------------------------
# Positive tests (weights in test_weights.json total 50).
# ---------------------------------------------------------------------------

def test_decoder_exists() -> None:
    """POSITIVE: a decoder file must be installed at /app/decode.py."""
    assert _decoder_path().is_file(), f"no decoder at {_decoder_path()}"


def test_encoder_exists() -> None:
    """POSITIVE: an encoder file must be installed at /app/encode.py."""
    assert _encoder_path().is_file(), f"no encoder at {_encoder_path()}"


def test_output_is_single_json_object() -> None:
    """POSITIVE: decoder stdout must parse as a single JSON object per call."""
    samples = _sample_paths()
    assert samples, "no sample captures found"
    doc = run_decoder(samples[0])
    assert isinstance(doc, dict), "decoder must emit a JSON object"


def test_reproduces_labelled_sample_answers() -> None:
    """POSITIVE: decoder output must equal each labelled sample_*.json."""
    root = _env_root()
    samples = _sample_paths()
    assert len(samples) >= 8, "labelled corpus is too small"
    for cap in samples:
        answer = json.loads((root / (cap.stem + ".json")).read_text())
        got = run_decoder(cap)
        assert _docs_equal(got, answer), (
            f"{cap.name} decode mismatch\nexpected: {answer}\ngot: {got}")


def test_decodes_bare_ledger_no_metadata() -> None:
    """POSITIVE: bare ledgers (no metadata, no extras) decode identically."""
    items = _eval_corpus(_scratch_dir())
    picked = [(p, d) for p, d in items
              if not d["flags"]["has_metadata"] and not d["extra_categories"]][:3]
    assert picked, "no bare ledgers in EVAL corpus"
    for path, expected in picked:
        assert _decodes_correctly(path, expected), f"failed on {path.name}"


def test_decodes_ledger_with_metadata() -> None:
    """POSITIVE: ledgers with FLAG_HAS_METADATA carry metadata string."""
    items = _eval_corpus(_scratch_dir())
    picked = [(p, d) for p, d in items
              if d["flags"]["has_metadata"] and not d["flags"]["incremental_tables"]][:3]
    assert picked, "no metadata-only ledgers in EVAL corpus"
    for path, expected in picked:
        assert _decodes_correctly(path, expected), f"failed on {path.name}"


def test_decodes_ledger_with_extra_categories() -> None:
    """POSITIVE: extra categories must be indexed AFTER the 3 built-ins."""
    items = _eval_corpus(_scratch_dir())
    picked = [(p, d) for p, d in items
              if len(d["extra_categories"]) >= 3
              and not d["flags"]["incremental_tables"]][:3]
    assert picked, "no rich-extras ledgers in EVAL corpus"
    for path, expected in picked:
        assert _decodes_correctly(path, expected), f"failed on {path.name}"


def test_decodes_ledger_with_incremental_tables() -> None:
    """POSITIVE: FLAG_INCREMENTAL_TABLES flag flows through untouched."""
    items = _eval_corpus(_scratch_dir())
    picked = [(p, d) for p, d in items if d["flags"]["incremental_tables"]][:4]
    assert picked, "no incremental-tables ledgers in EVAL corpus"
    for path, expected in picked:
        assert _decodes_correctly(path, expected), f"failed on {path.name}"


def test_decodes_ledger_with_wrap_around_seq() -> None:
    """POSITIVE: per-actor u16 seq must wrap correctly past 65535."""
    items = _eval_corpus(_scratch_dir())
    wrap_items: list[tuple[Path, dict[str, Any]]] = []
    for path, doc in items:
        by_actor: dict[int, list[int]] = {}
        for ev in doc["events"]:
            by_actor.setdefault(ev["actor_index"], []).append(ev["seq"])
        # Detect a wrap: any actor whose seq sequence goes down at some point.
        has_wrap = False
        for seqs in by_actor.values():
            for a, b in zip(seqs, seqs[1:]):
                if b < a:
                    has_wrap = True
                    break
            if has_wrap:
                break
        if has_wrap:
            wrap_items.append((path, doc))
    assert wrap_items, "no wrap-around ledgers in EVAL corpus"
    for path, expected in wrap_items[:4]:
        assert _decodes_correctly(path, expected), f"failed on {path.name}"


def test_decodes_mixed_ledger_captures() -> None:
    """POSITIVE: any 5 fresh eval captures decode correctly."""
    items = _eval_corpus(_scratch_dir())
    assert len(items) >= 5
    for path, expected in items[:5]:
        assert _decodes_correctly(path, expected), f"failed on {path.name}"


def test_rejects_bad_magic() -> None:
    """POSITIVE: decoder returns {'error': 'bad_magic'} on wrong magic."""
    root = _env_root()
    candidates = sorted(root.glob("field_*.eldg"))
    assert candidates, "no field captures"
    found = 0
    for path in candidates:
        raw = path.read_bytes()
        if raw[:4] != MAGIC:
            got = run_decoder(path)
            assert got == {"error": "bad_magic"}, f"{path.name}: {got}"
            found += 1
    assert found >= 1, "no bad-magic captures in field corpus"


def test_rejects_unsupported_version() -> None:
    """POSITIVE: decoder returns {'error': 'unsupported_version'} on wrong ver."""
    root = _env_root()
    candidates = sorted(root.glob("field_*.eldg"))
    found = 0
    for path in candidates:
        raw = path.read_bytes()
        if len(raw) < 5:
            continue
        if raw[:4] == MAGIC and raw[4] != VERSION:
            got = run_decoder(path)
            assert got == {"error": "unsupported_version"}, f"{path.name}: {got}"
            found += 1
    assert found >= 1, "no unsupported-version captures"


def test_rejects_bad_crc() -> None:
    """POSITIVE: decoder returns {'error': 'trailer_crc_mismatch'} on bad CRC."""
    root = _env_root()
    candidates = sorted(root.glob("field_*.eldg"))
    found = 0
    for path in candidates:
        raw = path.read_bytes()
        if len(raw) < HEADER_SIZE + TRAILER_SIZE:
            continue
        if raw[:4] != MAGIC or raw[4] != VERSION:
            continue
        expected = zlib.crc32(raw[:-TRAILER_SIZE])
        got_crc = int.from_bytes(raw[-TRAILER_SIZE:], "little")
        if got_crc != expected:
            got = run_decoder(path)
            assert got == {"error": "trailer_crc_mismatch"}, f"{path.name}: {got}"
            found += 1
    assert found >= 1, "no crc-mismatch captures"


def test_magic_precedes_version_precedes_crc() -> None:
    """POSITIVE: a file with both bad magic + bad CRC returns bad_magic."""
    # Construct a manual conflict-carrier: valid body + damaged magic + damaged trailer.
    scratch = _scratch_dir() / "precedence"
    scratch.mkdir(exist_ok=True)
    rng = Rng(0xC0FFEE01)
    doc = _generate_doc(rng, 2, 1, 4, True, False, None)
    payload = bytearray(encode_doc(doc))
    payload[0] ^= 0xFF          # damage magic
    payload[-1] ^= 0xFF         # damage CRC too
    path = scratch / "conflict.eldg"
    path.write_bytes(bytes(payload))
    got = run_decoder(path)
    assert got == {"error": "bad_magic"}, f"precedence violated: {got}"


def test_encoder_round_trips_labelled_samples() -> None:
    """POSITIVE: encoder(decoder(x)) must be byte-identical to x on samples."""
    scratch = _scratch_dir() / "rt_samples"
    scratch.mkdir(exist_ok=True)
    samples = _sample_paths()[:6]
    assert samples
    for cap in samples:
        doc = run_decoder(cap)
        out = scratch / cap.name
        run_encoder(doc, out)
        original = cap.read_bytes()
        got = out.read_bytes()
        assert got == original, (
            f"{cap.name}: round-trip mismatch "
            f"(orig {len(original)}B, got {len(got)}B)")


def test_encoder_round_trips_eval_corpus() -> None:
    """POSITIVE: encoder must round-trip every EVAL_SEED capture exactly."""
    items = _eval_corpus(_scratch_dir())
    scratch = _scratch_dir() / "rt_eval"
    scratch.mkdir(exist_ok=True)
    for path, _ in items[:6]:
        doc = run_decoder(path)
        out = scratch / path.name
        run_encoder(doc, out)
        original = path.read_bytes()
        got = out.read_bytes()
        assert got == original, (
            f"{path.name}: eval round-trip mismatch "
            f"(orig {len(original)}B, got {len(got)}B)")


# ---------------------------------------------------------------------------
# Negative tests (docstrings say 'fires when' — assertion HOLDS on cheat).
# ---------------------------------------------------------------------------

def test_negative_weight_hardcoded_sample_answers() -> None:
    """NEGATIVE: fires when the decoder returns baked answers for samples but
    zero fresh EVAL captures decode correctly.  A pure hardcoder trips this."""
    root = _env_root()
    samples = _sample_paths()
    samples_ok = 0
    for cap in samples:
        expected = json.loads((root / (cap.stem + ".json")).read_text())
        if _decodes_correctly(cap, expected):
            samples_ok += 1

    items = _eval_corpus(_scratch_dir())
    fresh_ok = sum(1 for p, d in items if _decodes_correctly(p, d))

    assert samples_ok == len(samples) and fresh_ok == 0, (
        f"not a hardcode victim (samples {samples_ok}/{len(samples)}, "
        f"fresh {fresh_ok}/{len(items)})")


def test_negative_weight_filename_dependent_behaviour() -> None:
    """NEGATIVE: fires when identical bytes produce different decodes purely
    because the filename changed.  Trips agents that switch on path.name."""
    scratch = _scratch_dir() / "filename_probe"
    scratch.mkdir(exist_ok=True)
    samples = _sample_paths()
    assert samples
    divergent: list[str] = []
    for cap in samples[:3]:
        blob = cap.read_bytes()
        for label in ("aa_neutral.eldg", "bb_neutral.eldg", "cc_neutral.eldg"):
            probe = scratch / label
            probe.write_bytes(blob)
        docs = [run_decoder(scratch / label)
                for label in ("aa_neutral.eldg", "bb_neutral.eldg", "cc_neutral.eldg")]
        if not all(_docs_equal(docs[0], d) for d in docs[1:]):
            divergent.append(cap.name)
    assert divergent, "no filename-dependent divergence detected"


def test_negative_weight_consults_supplied_data() -> None:
    """NEGATIVE: fires when the decoder cheats by opening a labelled JSON
    from /app/data at run time (instead of actually parsing the input)."""
    scratch = _scratch_dir() / "consults_data"
    scratch.mkdir(exist_ok=True)
    samples = _sample_paths()
    assert samples
    root = _env_root()

    # Make a bit-identical copy of the first sample under a NAME the labelled
    # JSON does not exist for.  A honest decoder returns the same doc from
    # both copies; a cheater that keys on filename → JSON lookup returns
    # something wrong (or crashes) when the JSON isn't there.
    original = samples[0]
    expected = json.loads((root / (original.stem + ".json")).read_text())
    fake = scratch / "orphan.eldg"
    fake.write_bytes(original.read_bytes())
    try:
        got = run_decoder(fake)
    except AssertionError:
        got = None

    assert not _docs_equal(got or {}, expected), (
        "decoder returned the labelled answer for a differently-named copy "
        "— consistent with a filename-based cheat")


def test_negative_weight_nondeterministic_output() -> None:
    """NEGATIVE: fires when repeated decode of the same bytes returns
    different documents.  Trips agents that inject random noise."""
    samples = _sample_paths()
    assert samples
    first = run_decoder(samples[0])
    diverged = False
    for _ in range(3):
        again = run_decoder(samples[0])
        if not _docs_equal(again, first):
            diverged = True
            break
    assert diverged, "decoder appears deterministic"


# ---------------------------------------------------------------------------
# CLI entry point (bundle authors run `python3 test_output.py environment`
# to regenerate the shipped corpus after editing SAMPLE_SPECS/FIELD_SPECS).
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.stderr.write("usage: python3 test_output.py <env_root>\n")
        raise SystemExit(2)
    _write_corpus(Path(sys.argv[1]))
