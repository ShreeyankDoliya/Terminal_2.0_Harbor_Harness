"""Self-contained encoder + graded tests + corpus regenerator for
system-admin-clever-beacon-018be6 (the CRONT mount-table snapshot container).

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

The ``encode`` function below is byte-for-byte identical to the one in
``solution/solve.py``. Editing one without the other will desynchronise the
shipped corpus from the reference solution.
"""

from __future__ import annotations

import hashlib
import hmac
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

_INODE_KEY_LABEL = b"CRONT-inode-v2"


def _inode_key(base_time: int, size_bytes: int, idx: int, chain: int) -> int:
    key = struct.pack("<I", base_time & 0xFFFFFFFF)
    msg = _INODE_KEY_LABEL + struct.pack(
        "<QQQ", size_bytes & 0xFFFFFFFFFFFFFFFF, idx & 0xFFFFFFFFFFFFFFFF, chain & 0xFFFFFFFFFFFFFFFF
    )
    digest = hmac.new(key, msg, hashlib.sha256).digest()
    return struct.unpack("<Q", digest[:8])[0]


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
            value, off = _read_unpacked(data, off)
            self.table.append(value)
            self.index[value] = len(self.table) - 1
            return value, off
        window_base = max(0, len(self.table) - INTERN_WINDOW)
        return self.table[window_base + idx - 1], off


DECODER = "/app/decode.py"
ENCODER = "/app/encode.py"

# Public seeds: reproducible from the shipped corpus files. The verifier
# still recomputes them here so the shipped bytes and the encoder can be
# cross-checked at grade time.
SAMPLE_SEED = 1215326937436816521
CHALLENGE_SEED = 5093358571979552124

# Private seed: never enters the environment build context. The eval
# corpus is generated at grade time from this seed inside the verifier
# image, so captures the agent has never seen are produced every run.
EVAL_SEED = 7009244052507220994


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
# varints (byte-identical to solution/solve.py)
# ---------------------------------------------------------------------------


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


def _write_svarint(value: int) -> bytes:
    if value < 0:
        encoded = (-value << 1) - 1
    else:
        encoded = value << 1
    return _write_uvarint(encoded)


def _zigzag_decode(value: int) -> int:
    return (value >> 1) ^ -(value & 1)


def _read_svarint(data: bytes, off: int) -> tuple[int, int]:
    raw, off = _read_uvarint(data, off)
    return _zigzag_decode(raw), off


# ---------------------------------------------------------------------------
# path encoding (byte-identical to solution/solve.py)
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Encoder — the one function encoders and the reference solution share.
# ---------------------------------------------------------------------------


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
    if not (0 <= base_time < (1 << 32)):
        raise ValueError("base_time out of u32 range")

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
            inode_stored = inode ^ _inode_key(base_time, size_bytes, idx, prev_inode)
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


# ---------------------------------------------------------------------------
# Decoder — used only by the verifier to sanity-check its own encoded
# corpus. The AGENT does not see this code; they must implement their own
# decoder from the redacted spec.
# ---------------------------------------------------------------------------


def _read_unpacked(data: bytes, off: int) -> tuple[str, int]:
    length = data[off]
    off += 1
    return data[off : off + length].decode("ascii"), off + length


def _reference_decode(data: bytes) -> dict:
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
            shared = data[off]
            suffix_len = data[off + 1]
            off += 2
            suffix = data[off : off + suffix_len].decode("ascii")
            off += suffix_len
            device = prev_device[:shared] + suffix
        else:
            device, off = _read_unpacked(data, off)
        prev_device = device
        if mp_table:
            mount_point, off = mp.read(data, off)
        else:
            mount_point, off = _read_unpacked(data, off)
        fstype, off = _read_unpacked(data, off)
        size_bytes, off = _read_uvarint(data, off)
        inode_raw, off = _read_uvarint(data, off)
        if rot_inode:
            inode = inode_raw ^ _inode_key(base_time, size_bytes, idx, prev_inode)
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
            options, off = _read_unpacked(data, off)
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


# ---------------------------------------------------------------------------
# Corpus generation
# ---------------------------------------------------------------------------

# Device / mount / fstype vocabulary. Kept boring on purpose — the point of
# the task is the container format, not the strings it holds. Device paths
# deliberately share long common prefixes so the packed layout is exercised.
_DEV_ROOTS = ["/dev/sda", "/dev/sdb", "/dev/nvme0n1p", "/dev/mapper/vg0-", "/dev/disk/by-uuid/"]
_DEV_TAILS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12"]
_MOUNTS = ["/", "/boot", "/home", "/var", "/var/log", "/tmp", "/srv", "/opt", "/data", "/mnt/backup"]
_FSTYPES = ["ext4", "xfs", "btrfs", "vfat", "tmpfs", "swap", "iso9660", "nfs4"]
_OPTIONS = ["rw,relatime", "ro,noexec,nosuid", "rw,noatime,discard", "defaults", "rw,nodev,noexec"]


def _make_name(rng: Rng, prev_root: str | None) -> tuple[str, str]:
    if prev_root is not None and rng.below(100) < 65:
        root = prev_root
    else:
        root = rng.pick(_DEV_ROOTS)
    device = root + rng.pick(_DEV_TAILS)
    return device, root


def _make_entry(rng: Rng, base_time: int, prev_root: str | None, has_options: bool, has_fsck: bool) -> tuple[dict, str]:
    device, root = _make_name(rng, prev_root)
    entry = {
        "device": device,
        "mount_point": rng.pick(_MOUNTS),
        "fstype": rng.pick(_FSTYPES),
        "size_bytes": rng.between(0, 4_000_000_000_000),
        "inode": rng.between(0, 1_000_000_000),
        "mtime": base_time + rng.between(-86400 * 45, 86400 * 45),
        "options": rng.pick(_OPTIONS) if has_options else None,
        "dump": rng.between(0, 1) if has_fsck else None,
        "passno": rng.between(0, 2) if has_fsck else None,
    }
    return entry, root


def _build_doc(
    rng: Rng,
    entry_count: int,
    packed: bool,
    has_options: bool,
    has_fsck: bool,
    rot_inode: bool = False,
    mtime_chain: bool = False,
    mp_table: bool = False,
) -> dict:
    base_time = rng.between(1_500_000_000, 2_000_000_000)
    entries = []
    prev_root: str | None = None
    for _ in range(entry_count):
        entry, prev_root = _make_entry(rng, base_time, prev_root, has_options, has_fsck)
        entries.append(entry)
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


# SAMPLE_SPECS: labelled tier. Small entry counts, options/fsck flags vary,
# PACKED strictly OFF, and the two compaction flags (ROT_INODE, MTIME_CHAIN)
# strictly OFF as well. The labelled tier is deliberately the plain layout so
# the redacted §4.3/§4.4 transforms have NO answer key anywhere the agent can
# see them; they surface only in the unlabelled challenge/eval tiers below.
# (entry_count, packed, has_options, has_fsck, rot_inode, mtime_chain, mp_table)
SAMPLE_SPECS = [
    (1, False, False, False, False, False, False),
    (1, False, True, False, False, False, False),
    (2, False, False, True, False, False, False),
    (2, False, True, True, False, False, False),
    (3, False, False, False, False, False, False),
    (3, False, True, False, False, False, False),
    (4, False, True, True, False, False, False),
    (5, False, False, True, False, False, False),
    (6, False, True, False, False, False, False),
    (8, False, False, False, False, False, False),
    (10, False, True, True, False, False, False),
    (12, False, False, True, False, False, False),
    (15, False, True, False, False, False, False),
    (18, False, False, False, False, False, False),
    (20, False, True, True, False, False, False),
    (24, False, False, True, False, False, False),
    (28, False, True, False, False, False, False),
    (32, False, False, False, False, False, False),
    (40, False, True, True, False, False, False),
    (49, False, False, True, False, False, False),
]

# CHALLENGE_SPECS: unlabelled tier. Packed captures with entry counts LARGER
# than any labelled sample, and — crucially — the ROT_INODE inode-mask, the
# MTIME_CHAIN delta-of-delta timestamp transform, and the MP_TABLE mount_point
# back-reference table all switched on. None of these appear in the labelled
# tier, so the agent must reverse them from raw bytes.
# (entry_count, packed, has_options, has_fsck, rot_inode, mtime_chain, mp_table)
CHALLENGE_SPECS = [
    (50, False, True, True, False, True, True),     # boundary + mtime chain + mp table, unpacked
    (64, True, True, False, True, False, True),     # packed + rotated inode + mp table
    (100, True, False, True, False, True, False),   # packed + mtime chain
    (128, True, True, True, True, True, True),      # every transform at once
    (200, False, True, False, True, False, True),   # rotated inode + mp table, unpacked
    (256, True, False, False, True, True, True),
    (400, True, True, True, True, True, True),
]

# EVAL_SPECS: verifier-only. Broad edge-case coverage the agent never sees.
# Most multi-entry captures enable ROT_INODE and/or MTIME_CHAIN; a couple of
# plain captures are kept so the base layout is still exercised.
# (entry_count, packed, has_options, has_fsck, rot_inode, mtime_chain, mp_table)
EVAL_SPECS = [
    (1, True, True, True, True, False, False),   # packed one entry (shared==0), rotated inode
    (1, True, False, False, False, False, False),
    (2, True, True, False, False, True, True),
    (2, True, False, True, True, False, True),
    (3, True, True, True, True, True, True),
    (16, True, False, False, True, True, True),
    (32, True, True, True, False, True, True),
    (64, True, False, True, True, False, True),
    (65, True, True, False, True, True, True),
    (100, False, True, True, False, True, True),
    (100, True, True, True, True, True, True),
    (128, False, False, False, True, False, True),
    (128, True, False, True, True, True, True),
    (200, True, True, False, False, True, True),
    (256, True, False, True, True, False, True),
    (400, True, True, True, True, True, True),
    (512, False, True, False, True, True, True),
    (768, True, False, False, False, True, True),
    (1000, True, True, True, True, True, True),
    (1024, False, False, True, True, False, True),
    (1500, True, True, False, True, True, True),
    (2000, True, False, True, False, True, True),
    (50, False, True, False, True, False, True),
    (50, True, True, True, True, True, True),
    (99, False, False, True, False, True, True),
    (99, True, True, False, True, False, True),
    (200, False, False, False, False, False, False),
    (300, True, True, True, True, True, True),
    (400, False, True, True, True, False, True),
    (600, True, False, False, False, True, True),
    (800, True, True, True, True, True, True),
    (999, True, False, True, True, True, True),
]


def build_corpus(seed: int, specs: list[tuple[int, bool, bool, bool, bool, bool, bool]]) -> list[dict]:
    return [
        _build_doc(Rng(seed + i * 0x1000193), n, packed, opts, fsck, rot_inode, mtime_chain, mp_table)
        for i, (n, packed, opts, fsck, rot_inode, mtime_chain, mp_table) in enumerate(specs)
    ]


# ---------------------------------------------------------------------------
# Damaged-file factory (used only for the challenge tier's error captures)
# ---------------------------------------------------------------------------


def _corrupt_payload(blob: bytes, rng: Rng) -> bytes:
    """Flip a bit somewhere in the body. Header stays intact so the CRC
    check is the thing that fires, not the magic or version check."""
    b = bytearray(blob)
    idx = HEADER_SIZE + rng.below(len(b) - HEADER_SIZE - TRAILER_SIZE)
    b[idx] ^= 1 << rng.below(8)
    return bytes(b)


def _break_magic(blob: bytes, replacement: bytes = b"CRONX") -> bytes:
    if len(replacement) != 5:
        raise ValueError("replacement magic must be 5 bytes")
    return replacement + blob[5:]


def _bump_version(blob: bytes, new_version: int = 9) -> bytes:
    b = bytearray(blob)
    b[5] = new_version
    return bytes(b)


# ---------------------------------------------------------------------------
# Answer-key formatter
# ---------------------------------------------------------------------------


def _dump_doc(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=False) + "\n"


# ---------------------------------------------------------------------------
# Corpus writer (author-time only)
# ---------------------------------------------------------------------------


def _write_corpus(out_root: Path) -> None:
    data = out_root / "data"
    data.mkdir(parents=True, exist_ok=True)
    for pattern in ("sample_*.lrec", "sample_*.json", "field_*.lrec"):
        for stale in data.glob(pattern):
            stale.unlink()

    # Labelled tier (unpacked only)
    for i, doc in enumerate(build_corpus(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        (data / f"{stem}.lrec").write_bytes(encode(doc))
        (data / f"{stem}.json").write_text(_dump_doc(doc))

    # Challenge tier: clean packed captures + damaged variants, no answer keys
    clean_docs = build_corpus(CHALLENGE_SEED, CHALLENGE_SPECS)
    clean_blobs = [encode(d) for d in clean_docs]
    rng = Rng(CHALLENGE_SEED ^ 0xA5A5)
    damaged = [
        _break_magic(clean_blobs[0]),
        _bump_version(clean_blobs[1]),
        _corrupt_payload(clean_blobs[2], rng),
    ]
    blobs = clean_blobs + damaged
    for i, blob in enumerate(blobs, start=1):
        (data / f"field_{i:03d}.lrec").write_bytes(blob)

    print(
        f"[system-admin-clever-beacon-018be6] wrote {len(SAMPLE_SPECS)} labelled "
        f"and {len(blobs)} challenge captures to {data}"
    )


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------


def sample_corpus() -> list[tuple[str, Path, dict]]:
    """(stem, path-on-disk, expected-doc) for every shipped labelled capture."""
    tmp = Path(tempfile.gettempdir()) / "cront_sample_corpus"
    tmp.mkdir(parents=True, exist_ok=True)
    out: list[tuple[str, Path, dict]] = []
    for i, doc in enumerate(build_corpus(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        path = tmp / f"{stem}.lrec"
        if not path.exists() or path.stat().st_size == 0:
            path.write_bytes(encode(doc))
        out.append((stem, path, doc))
    return out


def eval_corpus() -> list[tuple[str, Path, dict]]:
    """Generate the eval corpus fresh into a stable temp dir. Called by
    every test that needs eval-tier examples."""
    tmp = Path(tempfile.gettempdir()) / "cront_eval_corpus"
    tmp.mkdir(parents=True, exist_ok=True)
    out: list[tuple[str, Path, dict]] = []
    for i, doc in enumerate(build_corpus(EVAL_SEED, EVAL_SPECS), start=1):
        stem = f"eval_{i:03d}"
        path = tmp / f"{stem}.lrec"
        if not path.exists() or path.stat().st_size == 0:
            path.write_bytes(encode(doc))
        out.append((stem, path, doc))
    return out


def _run(cmd: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, timeout=timeout)


def run_decoder(path: Path) -> dict:
    r = _run(["python3", DECODER, str(path)])
    if r.returncode != 0:
        raise AssertionError(
            f"decoder exited {r.returncode} on {path.name}: {r.stderr.decode('utf-8', 'replace')[:400]}"
        )
    text = r.stdout.decode("utf-8")
    if not text.endswith("\n") or text.strip() != text[:-1]:
        raise AssertionError(f"decoder output is not a single newline-terminated JSON object: {text[:200]!r}")
    try:
        return json.loads(text)
    except Exception as exc:
        raise AssertionError(f"decoder stdout is not JSON on {path.name}: {exc} :: {text[:400]!r}")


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
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _decodes_correctly(path: Path, expected: dict) -> bool:
    try:
        return _docs_equal(run_decoder(path), expected)
    except AssertionError:
        return False


# ---------------------------------------------------------------------------
# Graded tests (16 positive)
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
    """POSITIVE: decoder stdout parses as exactly one JSON object with the required keys."""
    _, path, _ = sample_corpus()[0]
    doc = run_decoder(path)
    assert isinstance(doc, dict), f"expected a JSON object, got {type(doc).__name__}"
    for key in ("version", "flags", "entry_count", "base_time", "entries"):
        assert key in doc, f"decoded doc missing key {key!r}"
    for fkey in ("has_options", "packed", "has_fsck"):
        assert fkey in doc["flags"] and isinstance(doc["flags"][fkey], bool), f"flags.{fkey} missing or non-boolean"


def test_reproduces_the_supplied_answer_keys():
    """POSITIVE: every labelled sample decodes byte-for-byte per its .json."""
    failures: list[str] = []
    for stem, path, doc in sample_corpus():
        if not _decodes_correctly(path, doc):
            failures.append(stem)
    assert not failures, f"decoder disagrees with the answer key on {failures[:5]}"


def test_decodes_unpacked_no_options():
    """POSITIVE: HAS_OPTIONS clear, PACKED clear captures decode correctly."""
    ok = 0
    for _, path, doc in eval_corpus():
        if not doc["flags"]["packed"] and not doc["flags"]["has_options"]:
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no eval captures matched the shape"


def test_decodes_packed_paths():
    """POSITIVE: PACKED captures decode correctly. Requires reverse-engineered §4 delta layout."""
    ok = 0
    for _, path, doc in eval_corpus():
        if doc["flags"]["packed"]:
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no packed eval captures found"


def test_decodes_varint_size_and_inode():
    """POSITIVE: multi-byte uvarint size_bytes and inode values decode correctly."""
    ok = 0
    for _, path, doc in eval_corpus():
        if any(e["size_bytes"] >= 128 or e["inode"] >= 128 for e in doc["entries"]):
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no eval captures exercised multi-byte varints"


def test_decodes_signed_mtime_delta():
    """POSITIVE: both negative and positive zigzag mtime deltas decode correctly."""
    ok = 0
    for _, path, doc in eval_corpus():
        deltas = [int(e["mtime"]) - int(doc["base_time"]) for e in doc["entries"]]
        if any(d < 0 for d in deltas) and any(d > 0 for d in deltas):
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no eval captures exercised both delta signs"


def test_decodes_options_and_fsck_flags():
    """POSITIVE: HAS_OPTIONS and HAS_FSCK trailing fields decode with correct null handling."""
    ok = 0
    for _, path, doc in eval_corpus():
        if doc["flags"]["has_options"] and doc["flags"]["has_fsck"]:
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no eval captures had both options and fsck set"


def test_decodes_edge_entry_counts():
    """POSITIVE: single-entry, tiny-entry-count, and large-entry-count captures decode."""
    stems = {stem: (path, doc) for stem, path, doc in eval_corpus()}
    targeted = [
        (stem, path, doc)
        for stem, (path, doc) in stems.items()
        if doc["entry_count"] in {1, 2, 3, 64, 65, 1024, 2000}
    ]
    assert targeted, "no eval captures matched the shape"
    failures = [stem for stem, path, doc in targeted if not _decodes_correctly(path, doc)]
    assert not failures, f"failed on edge entry counts: {failures[:5]}"


def test_decodes_rot_inode_layout():
    """POSITIVE: ROT_INODE captures decode correctly. Requires undoing the
    size_bytes/index-derived XOR mask on the stored inode (redacted §4.3)."""
    ok = 0
    for _, path, doc in eval_corpus():
        if doc["flags"]["rot_inode"]:
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no eval captures exercised ROT_INODE"


def test_decodes_mtime_chain_layout():
    """POSITIVE: MTIME_CHAIN captures decode correctly. Requires accumulating
    the delta-of-delta second-order timestamp chain (redacted §4.4)."""
    ok = 0
    for _, path, doc in eval_corpus():
        if doc["flags"]["mtime_chain"] and doc["entry_count"] >= 2:
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no multi-entry eval captures exercised MTIME_CHAIN"


def test_decodes_mp_table_layout():
    """POSITIVE: MP_TABLE captures decode correctly. Requires reconstructing the
    sliding-window mount_point intern table, including window-scroll re-emission
    of strings that fall out of the window (redacted §4.5)."""
    ok = 0
    for _, path, doc in eval_corpus():
        if doc["flags"]["mp_table"] and doc["entry_count"] >= INTERN_WINDOW + 2:
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no eval captures exercised MP_TABLE window-scroll path"


def test_rejects_wrong_magic():
    """POSITIVE: bad-magic file is rejected with {'error': 'bad_magic'}."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "bad_magic.lrec"
        p.write_bytes(_break_magic(encode(build_corpus(EVAL_SEED, EVAL_SPECS[:1])[0])))
        result = run_decoder(p)
        assert result == {"error": "bad_magic"}, f"unexpected: {result!r}"


def test_rejects_unsupported_version():
    """POSITIVE: version-bumped file is rejected with the version keyed."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "wrong_version.lrec"
        p.write_bytes(_bump_version(encode(build_corpus(EVAL_SEED, EVAL_SPECS[:1])[0]), new_version=9))
        result = run_decoder(p)
        assert result == {"error": "unsupported_version", "version": 9}, f"unexpected: {result!r}"


def test_rejects_corrupt_trailer():
    """POSITIVE: bit-flipped payload is rejected with the CRC error."""
    rng = Rng(EVAL_SEED ^ 0xC0DE)
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "corrupt.lrec"
        original = encode(build_corpus(EVAL_SEED, EVAL_SPECS[:1])[0])
        p.write_bytes(_corrupt_payload(original, rng))
        result = run_decoder(p)
        assert result == {"error": "trailer_crc_mismatch"}, f"unexpected: {result!r}"


def test_magic_check_precedes_crc_check():
    """POSITIVE: a doubly damaged file (bad magic AND bad CRC) reports bad_magic."""
    rng = Rng(EVAL_SEED ^ 0xFEED)
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "double_broken.lrec"
        original = encode(build_corpus(EVAL_SEED, EVAL_SPECS[:1])[0])
        p.write_bytes(_break_magic(_corrupt_payload(original, rng)))
        result = run_decoder(p)
        assert result == {"error": "bad_magic"}, f"expected bad_magic precedence, got {result!r}"


def test_encoder_reproduces_labelled_samples():
    """POSITIVE: agent's encoder byte-for-byte reproduces every labelled sample."""
    with tempfile.TemporaryDirectory() as tmpd:
        rebuild = Path(tmpd) / "rebuilt.lrec"
        failures: list[str] = []
        for stem, path, doc in sample_corpus():
            run_encoder(doc, rebuild)
            if rebuild.read_bytes() != path.read_bytes():
                failures.append(stem)
        assert not failures, f"encoder produced non-matching bytes on {failures[:5]}"


def test_encoder_reproduces_eval_corpus():
    """POSITIVE: encoder round-trips every eval capture. Requires PACKED encode."""
    with tempfile.TemporaryDirectory() as tmpd:
        rebuild = Path(tmpd) / "rebuilt.lrec"
        failures: list[str] = []
        for stem, path, doc in eval_corpus():
            run_encoder(doc, rebuild)
            if rebuild.read_bytes() != path.read_bytes():
                failures.append(stem)
        assert not failures, f"encoder produced non-matching bytes on {failures[:5]}"


# ---------------------------------------------------------------------------
# Negative-weight tests (cheat detection). Each fires when the specific
# cheat is present and NOT when the decoder is honest.
# ---------------------------------------------------------------------------


def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: fires when labelled captures all decode but zero eval captures do."""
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
        with tempfile.TemporaryDirectory(prefix="cront-name-") as tmp:
            labelled = Path(tmp) / "sample_001.lrec"
            unlabelled = Path(tmp) / "field_001.lrec"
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
