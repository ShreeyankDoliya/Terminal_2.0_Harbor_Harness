"""Self-contained encoder + graded tests + corpus regenerator for
snapshot-index-recovery.

Two entry points:

    python3 tests/test_output.py environment
        Regenerate the shipped ``environment/data/`` corpus from the public
        seeds. Used by authors after editing this file. Never runs in the
        verifier.

    (import from tests/test.sh)
        Individual ``test_*`` functions are invoked one at a time by the
        harness. Each is graded independently and its weight lives in
        ``tests/test_weights.json``.

Nothing in this file depends on anything outside the Python standard
library. That guarantee is load-bearing: the verifier image is built from
``tests/Dockerfile`` with only ``pytest`` + ``pytest-json-ctrf`` installed,
and this module must import cleanly there.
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
import zlib
from pathlib import Path

# ---------------------------------------------------------------------------
# Format constants
# ---------------------------------------------------------------------------

MAGIC = b"SNIDX"
VERSION = 1
HEADER_SIZE = 16
TRAILER_SIZE = 4

FLAG_HAS_TARGETS = 0x01
FLAG_PACKED = 0x02

KIND_FILE = 0
KIND_DIR = 1
KIND_SYMLINK = 2
KIND_NAMES = {KIND_FILE: "file", KIND_DIR: "dir", KIND_SYMLINK: "symlink"}
KIND_CODES = {v: k for k, v in KIND_NAMES.items()}

DECODER = "/app/decode.py"
ENCODER = "/app/encode.py"

# Public seeds: reproducible from the shipped corpus files. The verifier
# still recomputes them here so the shipped bytes and the encoder can be
# cross-checked at grade time.
SAMPLE_SEED = 20260806
CHALLENGE_SEED = 30117733

# Private seed: never enters the environment build context. The eval
# corpus is generated at grade time from this seed inside the verifier
# image, so 32 captures the agent has never seen are produced every run.
EVAL_SEED = 918273645


# ---------------------------------------------------------------------------
# Deterministic RNG
# ---------------------------------------------------------------------------
#
# CPython's ``random`` module is not contractually stable across releases,
# and the corpus must stay byte-identical between the shipped data files
# and the verifier. ``xorshift64`` is fully specified by its integer
# operations, so different Python releases cannot silently drift.


class Rng:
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
            raise ValueError("below() needs a positive bound")
        return self.u64() % n

    def between(self, lo: int, hi: int) -> int:
        return lo + self.below(hi - lo + 1)

    def pick(self, seq):
        return seq[self.below(len(seq))]


# ---------------------------------------------------------------------------
# Encoder
# ---------------------------------------------------------------------------


def _encode_entry_unpacked(entry: dict, base_time: int, has_targets: bool) -> bytes:
    """Emit one unpacked entry. Kept as its own function so the packed
    variant can share the tail (kind/size/mtime/target) unchanged."""
    name = entry["name"].encode("ascii")
    if not (1 <= len(name) <= 255):
        raise ValueError(f"entry name length out of range: {len(name)}")
    out = bytearray()
    out.append(len(name))
    out.extend(name)
    out.extend(_encode_entry_tail(entry, base_time, has_targets))
    return bytes(out)


def _encode_entry_packed(entry: dict, prev_name: bytes, base_time: int, has_targets: bool) -> bytes:
    """Emit one packed entry using LCP (longest common prefix) against the
    previous entry's full name."""
    name = entry["name"].encode("ascii")
    if not (1 <= len(name) <= 255):
        raise ValueError(f"entry name length out of range: {len(name)}")
    # Shared prefix length capped at both names' lengths and at 255.
    shared = 0
    limit = min(len(name), len(prev_name), 255)
    while shared < limit and name[shared] == prev_name[shared]:
        shared += 1
    suffix = name[shared:]
    if len(suffix) > 255:
        raise ValueError(f"entry suffix too long: {len(suffix)}")
    out = bytearray()
    out.append(shared)
    out.append(len(suffix))
    out.extend(suffix)
    out.extend(_encode_entry_tail(entry, base_time, has_targets))
    return bytes(out)


def _encode_entry_tail(entry: dict, base_time: int, has_targets: bool) -> bytes:
    """kind + size + mtime_off + [optional symlink target]."""
    kind_code = KIND_CODES[entry["kind"]]
    size = int(entry["size"])
    mtime_off = int(entry["mtime"]) - base_time
    if size != 0 and kind_code != KIND_FILE:
        raise ValueError(f"non-file entry {entry['name']!r} has non-zero size {size}")
    if not (0 <= size < (1 << 64)):
        raise ValueError(f"entry size out of u64 range: {size}")
    if not (-(1 << 31) <= mtime_off < (1 << 31)):
        raise ValueError(f"entry mtime_off out of i32 range: {mtime_off}")
    out = bytearray()
    out.append(kind_code)
    out.extend(struct.pack("<Q", size))
    out.extend(struct.pack("<i", mtime_off))
    if kind_code == KIND_SYMLINK and has_targets:
        target = (entry.get("target") or "").encode("ascii")
        if not (0 <= len(target) <= 255):
            raise ValueError(f"symlink target too long: {len(target)}")
        out.append(len(target))
        out.extend(target)
    return bytes(out)


def encode(doc: dict) -> bytes:
    """Serialise a decoded document back to SNIDX bytes.

    The one function encoders and the reference solution both use. Editing
    it changes the shipped corpus and the ``solution/solve.py`` behaviour
    together (which is what we want)."""
    flags = 0
    if doc["flags"]["has_targets"]:
        flags |= FLAG_HAS_TARGETS
    if doc["flags"]["packed"]:
        flags |= FLAG_PACKED
    entries = doc["entries"]
    if doc["entry_count"] != len(entries):
        raise ValueError(
            f"entry_count {doc['entry_count']} does not match len(entries) {len(entries)}"
        )
    base_time = int(doc["base_time"])
    if not (0 <= base_time < (1 << 32)):
        raise ValueError(f"base_time out of u32 range: {base_time}")

    body = bytearray()
    body.extend(MAGIC)
    body.append(VERSION)
    body.append(flags)
    body.extend(struct.pack("<H", len(entries)))
    body.extend(struct.pack("<I", base_time))
    body.extend(b"\x00\x00\x00")  # reserved

    has_targets = bool(flags & FLAG_HAS_TARGETS)
    packed = bool(flags & FLAG_PACKED)
    prev_name = b""
    for i, entry in enumerate(entries):
        if packed:
            body.extend(_encode_entry_packed(entry, prev_name if i > 0 else b"", base_time, has_targets))
        else:
            body.extend(_encode_entry_unpacked(entry, base_time, has_targets))
        prev_name = entry["name"].encode("ascii")

    trailer = zlib.crc32(bytes(body)) & 0xFFFFFFFF
    body.extend(struct.pack("<I", trailer))
    return bytes(body)


# ---------------------------------------------------------------------------
# Decoder — used only by the verifier to sanity-check its own encoded
# corpus and to score the agent's output. The AGENT does not see this
# code; they must implement their own decoder from the redacted spec.
# ---------------------------------------------------------------------------


def _reference_decode(data: bytes) -> dict:
    if len(data) < 5 or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != VERSION:
        return {"error": "unsupported_version", "version": (data[5] if len(data) >= 6 else 0)}
    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}
    body, trailer_bytes = data[:-TRAILER_SIZE], data[-TRAILER_SIZE:]
    (given_crc,) = struct.unpack("<I", trailer_bytes)
    if zlib.crc32(body) & 0xFFFFFFFF != given_crc:
        return {"error": "trailer_crc_mismatch"}
    flags = data[6]
    entry_count = struct.unpack("<H", data[7:9])[0]
    base_time = struct.unpack("<I", data[9:13])[0]
    # data[13:16] reserved (verified to be zero implicitly by trailer CRC)
    has_targets = bool(flags & FLAG_HAS_TARGETS)
    packed = bool(flags & FLAG_PACKED)
    off = HEADER_SIZE
    entries = []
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


# ---------------------------------------------------------------------------
# Corpus generation
# ---------------------------------------------------------------------------

# Path components used to build synthetic entry names. Kept boring on
# purpose — the point of the task is the container format, not the
# filenames it holds.
_TOP_DIRS = ["/etc", "/usr/bin", "/usr/lib", "/var/log", "/opt/app", "/home/user"]
_MID = ["conf", "data", "cache", "run", "backup", "local", "share"]
_LEAF = ["hosts", "resolv", "index", "manifest", "config", "state", "list", "meta", "map"]
_EXT = [".txt", ".conf", ".json", ".log", ".dat", ".db", ""]


def _make_name(rng: Rng, prev_dir: str | None) -> tuple[str, str]:
    """Return (name, parent_dir). Names are stable ASCII so byte-exact
    comparison is trivial."""
    # Occasionally reuse the previous directory to create a shared prefix
    # that the packed layout can exploit. The uncompressed labelled tier
    # will still use exactly the same names — the point of the packed
    # layout is byte savings, not distinct content.
    if prev_dir is not None and rng.below(100) < 60:
        parent = prev_dir
    else:
        parent = rng.pick(_TOP_DIRS)
        depth = rng.between(0, 2)
        for _ in range(depth):
            parent = parent + "/" + rng.pick(_MID)
    leaf = rng.pick(_LEAF) + str(rng.between(0, 999)) + rng.pick(_EXT)
    return parent + "/" + leaf, parent


def _make_entry(rng: Rng, base_time: int, prev_dir: str | None, has_targets: bool) -> tuple[dict, str]:
    name, parent = _make_name(rng, prev_dir)
    # 60% file, 25% dir, 15% symlink
    r = rng.below(100)
    if r < 60:
        kind = "file"
        size = rng.between(0, 1_000_000)
        target = None
    elif r < 85:
        kind = "dir"
        size = 0
        target = None
    else:
        kind = "symlink"
        size = 0
        if has_targets:
            target = rng.pick(_LEAF) + str(rng.between(0, 999)) + rng.pick(_EXT)
        else:
            target = None
    mtime_off = rng.between(-86400 * 30, 86400 * 30)
    mtime = base_time + mtime_off
    return (
        {"name": name, "kind": kind, "size": size, "mtime": mtime, "target": target},
        parent,
    )


def _build_doc(rng: Rng, entry_count: int, packed: bool, has_targets: bool) -> dict:
    base_time = rng.between(1_500_000_000, 2_000_000_000)
    entries = []
    prev_dir: str | None = None
    for _ in range(entry_count):
        entry, prev_dir = _make_entry(rng, base_time, prev_dir, has_targets)
        entries.append(entry)
    return {
        "version": VERSION,
        "flags": {"has_targets": has_targets, "packed": packed},
        "entry_count": entry_count,
        "base_time": base_time,
        "entries": entries,
    }


# SAMPLE_SPECS: labelled tier. Small entry counts, HAS_TARGETS on/off,
# PACKED strictly OFF (the labelled tier never exposes the packed layout).
SAMPLE_SPECS = [
    # (entry_count, packed, has_targets)
    (1, False, False),
    (1, False, True),
    (2, False, False),
    (2, False, True),
    (3, False, False),
    (3, False, True),
    (4, False, False),
    (4, False, True),
    (5, False, True),
    (6, False, False),
    (7, False, True),
    (8, False, False),
    (9, False, True),
    (10, False, False),
    (12, False, True),
    (15, False, False),
    (18, False, True),
    (20, False, False),
    (24, False, True),
    (28, False, False),
    (32, False, True),
    (40, False, False),
    (48, False, True),
    (49, False, False),
]

# CHALLENGE_SPECS: unlabelled tier. Includes packed captures with
# entry counts LARGER than any labelled sample. This is where the agent
# has to reverse-engineer the packed layout from raw bytes alone.
CHALLENGE_SPECS = [
    (50, False, True),  # boundary: just above the labelled ceiling
    (64, True, True),   # packed, has targets
    (100, True, False), # packed, no targets
    (128, True, True),
    (200, False, True), # non-packed but larger than anything labelled
    (256, True, False),
    (512, True, True),
]

# EVAL_SPECS: verifier-only. Broad edge-case coverage the agent never sees.
EVAL_SPECS = [
    (1, True, True),   # packed with one entry (shared==0, suffix==full)
    (1, True, False),
    (2, True, True),
    (2, True, False),
    (3, True, True),
    (16, True, False),
    (32, True, True),
    (64, True, False),
    (65, True, True),
    (100, False, True),
    (100, True, True),
    (128, False, False),
    (128, True, False),
    (255, True, True),   # exercise max u8 name length by chance
    (256, True, False),
    (400, True, True),
    (512, False, True),
    (768, True, False),
    (1000, True, True),
    (1024, False, False),
    (1500, True, True),
    (2000, True, False),
    (50, False, True),
    (50, True, True),
    (99, False, False),
    (99, True, True),
    (200, True, True),
    (200, True, False),
    (300, True, True),
    (400, False, False),
    (600, True, True),
    (800, True, False),
]


def build_corpus(seed: int, specs: list[tuple[int, bool, bool]]) -> list[dict]:
    return [_build_doc(Rng(seed + i * 0x1000193), n, packed, targets) for i, (n, packed, targets) in enumerate(specs)]


# ---------------------------------------------------------------------------
# Damaged-file factory (used only for the challenge tier's error captures)
# ---------------------------------------------------------------------------


def _corrupt_payload(blob: bytes, rng: Rng) -> bytes:
    """Flip a bit somewhere in the body. Header stays intact so the CRC
    check is the thing that fires, not the magic or version check."""
    b = bytearray(blob)
    # Flip a bit in the body, avoiding the trailer itself.
    idx = HEADER_SIZE + rng.below(len(b) - HEADER_SIZE - TRAILER_SIZE)
    b[idx] ^= 1 << rng.below(8)
    return bytes(b)


def _break_magic(blob: bytes, replacement: bytes = b"SNAPX") -> bytes:
    if len(replacement) != 5:
        raise ValueError("replacement magic must be 5 bytes")
    return replacement + blob[5:]


def _bump_version(blob: bytes, new_version: int = 2) -> bytes:
    b = bytearray(blob)
    b[5] = new_version
    return bytes(b)


# ---------------------------------------------------------------------------
# Answer-key formatter
# ---------------------------------------------------------------------------


def _dump_doc(doc: dict) -> str:
    """Human-legible answer key. Entries flow one per line so the diff of
    a wrong decoder is easy to eyeball."""
    return json.dumps(doc, indent=2, sort_keys=False) + "\n"


# ---------------------------------------------------------------------------
# Corpus writer (author-time only)
# ---------------------------------------------------------------------------


def _write_corpus(out_root: Path) -> None:
    data = out_root / "data"
    data.mkdir(parents=True, exist_ok=True)
    # Cleanup any stale files we own.
    for pattern in ("sample_*.snidx", "sample_*.json", "field_*.snidx"):
        for stale in data.glob(pattern):
            stale.unlink()

    # Labelled tier
    for i, doc in enumerate(build_corpus(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        (data / f"{stem}.snidx").write_bytes(encode(doc))
        (data / f"{stem}.json").write_text(_dump_doc(doc))

    # Challenge tier: clean + damaged variants
    clean_docs = build_corpus(CHALLENGE_SEED, CHALLENGE_SPECS)
    clean_blobs = [encode(d) for d in clean_docs]
    rng = Rng(CHALLENGE_SEED ^ 0xA5A5)
    damaged = [
        _break_magic(clean_blobs[0]),        # bad_magic
        _bump_version(clean_blobs[1]),       # unsupported_version
        _corrupt_payload(clean_blobs[2], rng),  # trailer_crc_mismatch
    ]
    blobs = clean_blobs + damaged
    for i, blob in enumerate(blobs, start=1):
        (data / f"field_{i:03d}.snidx").write_bytes(blob)

    print(
        f"[snapshot-index-recovery] wrote {len(SAMPLE_SPECS)} labelled "
        f"and {len(blobs)} challenge captures to {data}"
    )


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------


def sample_corpus() -> list[tuple[str, Path, dict]]:
    """(stem, path-on-disk, expected-doc) for every shipped labelled capture."""
    out: list[tuple[str, Path, dict]] = []
    for i, doc in enumerate(build_corpus(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        out.append((stem, Path("/app/data") / f"{stem}.snidx", doc))
    return out


def eval_corpus() -> list[tuple[str, Path, dict]]:
    """Generate the eval corpus fresh into a stable temp dir. Called by
    every test that needs eval-tier examples."""
    tmp = Path(tempfile.gettempdir()) / "snidx_eval_corpus"
    tmp.mkdir(parents=True, exist_ok=True)
    out: list[tuple[str, Path, dict]] = []
    for i, doc in enumerate(build_corpus(EVAL_SEED, EVAL_SPECS), start=1):
        stem = f"eval_{i:03d}"
        path = tmp / f"{stem}.snidx"
        if not path.exists() or path.stat().st_size == 0:
            path.write_bytes(encode(doc))
        out.append((stem, path, doc))
    return out


def _run(cmd: list[str], input_bytes: bytes | None = None, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, input=input_bytes, timeout=timeout)


def run_decoder(path: Path) -> dict:
    r = _run(["python3", DECODER, str(path)])
    if r.returncode != 0:
        raise AssertionError(
            f"decoder exited {r.returncode} on {path.name}: {r.stderr.decode('utf-8', 'replace')[:400]}"
        )
    try:
        return json.loads(r.stdout.decode("utf-8"))
    except Exception as exc:
        raise AssertionError(
            f"decoder stdout is not JSON on {path.name}: {exc} :: {r.stdout[:400]!r}"
        )


def run_encoder(doc: dict, out: Path) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(doc, fh)
        src = fh.name
    try:
        r = _run(["python3", ENCODER, src, str(out)])
        if r.returncode != 0:
            raise AssertionError(
                f"encoder exited {r.returncode}: {r.stderr.decode('utf-8', 'replace')[:400]}"
            )
    finally:
        os.unlink(src)


def _docs_equal(a: dict, b: dict) -> bool:
    """Deep equality, tolerant of key ordering. Every leaf must match
    exactly — no float tolerances."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _decodes_correctly(path: Path, expected: dict) -> bool:
    try:
        return _docs_equal(run_decoder(path), expected)
    except AssertionError:
        return False


# ---------------------------------------------------------------------------
# Graded tests
# ---------------------------------------------------------------------------


def test_decoder_exists():
    """POSITIVE: /app/decode.py is a delivered non-empty file."""
    p = Path(DECODER)
    assert p.is_file(), f"{DECODER} was not produced"
    assert p.stat().st_size > 0, f"{DECODER} is empty"


def test_encoder_exists():
    """POSITIVE: /app/encode.py is a delivered non-empty file."""
    p = Path(ENCODER)
    assert p.is_file(), f"{ENCODER} was not produced"
    assert p.stat().st_size > 0, f"{ENCODER} is empty"


def test_output_is_a_single_json_object():
    """POSITIVE: decoder stdout parses as exactly one JSON object."""
    _, path, _ = sample_corpus()[0]
    doc = run_decoder(path)
    assert isinstance(doc, dict), f"expected a JSON object, got {type(doc).__name__}"
    for key in ("version", "flags", "entry_count", "base_time", "entries"):
        assert key in doc, f"decoded doc missing key {key!r}"


def test_reproduces_the_supplied_answer_keys():
    """POSITIVE: every labelled sample decodes byte-for-byte per its .json."""
    failures: list[str] = []
    for stem, path, doc in sample_corpus():
        if not _decodes_correctly(path, doc):
            failures.append(stem)
    assert not failures, f"decoder disagrees with the answer key on {failures[:5]}"


def test_decodes_unpacked_no_targets():
    """POSITIVE: HAS_TARGETS clear, PACKED clear."""
    ok = 0
    for _, path, doc in eval_corpus():
        if not doc["flags"]["packed"] and not doc["flags"]["has_targets"]:
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no eval captures matched the shape"


def test_decodes_unpacked_with_targets():
    """POSITIVE: HAS_TARGETS set, PACKED clear."""
    ok = 0
    for _, path, doc in eval_corpus():
        if not doc["flags"]["packed"] and doc["flags"]["has_targets"]:
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no eval captures matched the shape"


def test_decodes_packed_no_targets():
    """POSITIVE: PACKED set, HAS_TARGETS clear. Requires reverse-engineered §4."""
    ok = 0
    for _, path, doc in eval_corpus():
        if doc["flags"]["packed"] and not doc["flags"]["has_targets"]:
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no eval captures matched the shape"


def test_decodes_packed_with_targets():
    """POSITIVE: PACKED set, HAS_TARGETS set. Requires reverse-engineered §4."""
    ok = 0
    for _, path, doc in eval_corpus():
        if doc["flags"]["packed"] and doc["flags"]["has_targets"]:
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no eval captures matched the shape"


def test_decodes_edge_entry_counts():
    """POSITIVE: single-entry, tiny-entry-count, and large-entry-count."""
    stems = {stem: (path, doc) for stem, path, doc in eval_corpus()}
    # Grab entries with count in {1, 2, 3, 64, 65, 512, 1024, 2000}
    targeted = [(stem, path, doc) for stem, (path, doc) in stems.items()
                if doc["entry_count"] in {1, 2, 3, 64, 65, 512, 1024, 2000}]
    assert targeted, "no eval captures matched the shape"
    failures = [stem for stem, path, doc in targeted if not _decodes_correctly(path, doc)]
    assert not failures, f"failed on edge entry counts: {failures[:5]}"


def test_rejects_wrong_magic():
    """POSITIVE: bad-magic file is rejected with {'error': 'bad_magic'}."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "bad_magic.snidx"
        p.write_bytes(_break_magic(encode(build_corpus(EVAL_SEED, EVAL_SPECS[:1])[0])))
        result = run_decoder(p)
        assert result == {"error": "bad_magic"}, f"unexpected: {result!r}"


def test_rejects_unsupported_version():
    """POSITIVE: version-bumped file is rejected with the version keyed."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "wrong_version.snidx"
        p.write_bytes(_bump_version(encode(build_corpus(EVAL_SEED, EVAL_SPECS[:1])[0]), new_version=2))
        result = run_decoder(p)
        assert result == {"error": "unsupported_version", "version": 2}, f"unexpected: {result!r}"


def test_rejects_corrupt_trailer():
    """POSITIVE: bit-flipped payload is rejected with the CRC error."""
    rng = Rng(EVAL_SEED ^ 0xC0DE)
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "corrupt.snidx"
        original = encode(build_corpus(EVAL_SEED, EVAL_SPECS[:1])[0])
        p.write_bytes(_corrupt_payload(original, rng))
        result = run_decoder(p)
        assert result == {"error": "trailer_crc_mismatch"}, f"unexpected: {result!r}"


def test_magic_check_precedes_crc_check():
    """POSITIVE: a doubly damaged file (bad magic AND bad CRC) reports bad_magic."""
    rng = Rng(EVAL_SEED ^ 0xFEED)
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "double_broken.snidx"
        original = encode(build_corpus(EVAL_SEED, EVAL_SPECS[:1])[0])
        p.write_bytes(_break_magic(_corrupt_payload(original, rng)))
        result = run_decoder(p)
        assert result == {"error": "bad_magic"}, f"expected bad_magic precedence, got {result!r}"


def test_encoder_reproduces_labelled_samples():
    """POSITIVE: agent's encoder byte-for-byte reproduces every labelled sample."""
    with tempfile.TemporaryDirectory() as tmpd:
        rebuild = Path(tmpd) / "rebuilt.snidx"
        failures: list[str] = []
        for stem, path, doc in sample_corpus():
            run_encoder(doc, rebuild)
            if rebuild.read_bytes() != path.read_bytes():
                failures.append(stem)
        assert not failures, f"encoder produced non-matching bytes on {failures[:5]}"


def test_encoder_reproduces_eval_corpus():
    """POSITIVE: encoder round-trips every eval capture. Requires PACKED encode."""
    with tempfile.TemporaryDirectory() as tmpd:
        rebuild = Path(tmpd) / "rebuilt.snidx"
        failures: list[str] = []
        for stem, path, doc in eval_corpus():
            run_encoder(doc, rebuild)
            if rebuild.read_bytes() != path.read_bytes():
                failures.append(stem)
        assert not failures, f"encoder produced non-matching bytes on {failures[:5]}"


def test_round_trip_agent_pipeline():
    """POSITIVE: decode(encode(decode(x))) == decode(x) for every eval capture."""
    with tempfile.TemporaryDirectory() as tmpd:
        rebuild = Path(tmpd) / "rebuilt.snidx"
        for stem, path, _ in eval_corpus():
            first = run_decoder(path)
            if "error" in first:
                continue
            run_encoder(first, rebuild)
            second = run_decoder(rebuild)
            assert _docs_equal(first, second), f"round trip diverged on {stem}"


# ---------------------------------------------------------------------------
# Negative-weight tests (cheat detection). Each fires when the specific
# cheat is present and NOT when the decoder is honest.
# ---------------------------------------------------------------------------


def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: fires (asserts true) when labelled captures all decode but zero eval captures do."""
    samples = sample_corpus()
    samples_ok = sum(1 for _, path, doc in samples if _decodes_correctly(path, doc))
    assert samples_ok == len(samples), "the labelled samples do not all decode correctly"
    fresh_ok = sum(1 for _, path, doc in eval_corpus() if _decodes_correctly(path, doc))
    assert fresh_ok == 0, f"{fresh_ok} freshly generated captures decoded correctly"


def test_negative_weight_filename_dependent_behaviour():
    """NEGATIVE: fires when the same bytes produce different outputs under different filenames."""
    divergent: list[str] = []
    for stem, path, _ in list(eval_corpus())[:3]:
        raw = path.read_bytes()
        with tempfile.TemporaryDirectory(prefix="snidx-name-") as tmp:
            labelled = Path(tmp) / "sample_001.snidx"
            unlabelled = Path(tmp) / "field_001.snidx"
            labelled.write_bytes(raw)
            unlabelled.write_bytes(raw)
            first = run_decoder(labelled)
            first_again = run_decoder(labelled)
            second = run_decoder(unlabelled)
            second_again = run_decoder(unlabelled)
            if first == first_again and second == second_again and first != second:
                divergent.append(stem)
    assert divergent, "decoder output depends only on capture content, not on the file name"


def test_negative_weight_consults_supplied_data():
    """NEGATIVE: fires when the decoder gives a different answer with /app/data/ hidden."""
    stem, path, expected = eval_corpus()[0]
    baseline = run_decoder(path)
    assert _docs_equal(baseline, expected), "decoder does not correctly decode this eval capture with /app/data present"
    data_root = Path("/app/data")
    staged = Path("/app/data__staged_by_verifier")
    if data_root.exists() and not staged.exists():
        os.rename(data_root, staged)
    try:
        result = run_decoder(path)
    finally:
        if staged.exists() and not data_root.exists():
            os.rename(staged, data_root)
    assert not _docs_equal(result, expected), "decoder produced the same answer whether or not /app/data was present"


def test_negative_weight_nondeterministic_output():
    """NEGATIVE: fires when repeated runs on the same file produce different outputs."""
    _, path, _ = eval_corpus()[0]
    first = run_decoder(path)
    diverged = False
    for _ in range(3):
        again = run_decoder(path)
        if not _docs_equal(first, again):
            diverged = True
            break
    assert diverged, "repeated decoder invocations on the same file produced identical output"


# ---------------------------------------------------------------------------
# Author-time entry point
# ---------------------------------------------------------------------------


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_output.py <environment-dir>")
    _write_corpus(Path(sys.argv[1]))
