"""Self-contained encoder, corpus generator, and grader tests for model-training-teal-sage-4f5952.

WGHT1 is an invented training-checkpoint shard format. Per FORMAT_SPEC 9.3 no
hidden element is a textbook primitive: the two checks are a rotate-and-add
rolling hash, the varint carries its digits most significant first, signed
values use sign-magnitude rather than zig-zag, sparse records reset their
position accumulator at every 64-element block, run-length pairs store the run
length minus one, and a flag switches the index table to delta-coded entries.
This module owns the only complete description.
"""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

DECODER = "/app/decode.py"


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
            raise ValueError("below() requires a positive bound")
        return self.u64() % n

    def between(self, lo: int, hi: int) -> int:
        return lo + self.below(hi - lo + 1)

    def pick(self, seq):
        return seq[self.below(len(seq))]


MAGIC = b"WGHT1"
VERSION = 3
HEADER_SIZE = 12
CHECK_SIZE = 4
FLAG_INDEX_DELTA = 0x0001
FLAG_RESERVED_MASK = 0xFFFE
KIND_DENSE = 0
KIND_SPARSE = 1
KIND_RLE = 2
KINDS_ALLOWED = (KIND_DENSE, KIND_SPARSE, KIND_RLE)
SPARSE_BLOCK = 64

CHECK_INIT = 0x1F35C0A9
CHECK_ROT = 7
CHECK_ADD = 0x9E37

SAMPLE_SEED = 7955970857505462254
CHALLENGE_SEED = 5976709254020862674
EVAL_SEED = 1837950976482301410


def rolling_check(data: bytes) -> int:
    h = CHECK_INIT
    for byte in data:
        h = (((h << CHECK_ROT) | (h >> (32 - CHECK_ROT))) & 0xFFFFFFFF)
        h = (h + byte + CHECK_ADD) & 0xFFFFFFFF
    return h


def varint_encode(value: int) -> bytes:
    """Seven bits per byte, continuation flag in bit 7, digits most
    significant first.  This is byte-order reversed from LEB128."""
    digits = []
    while True:
        digits.append(value & 0x7F)
        value >>= 7
        if not value:
            break
    digits.reverse()
    out = bytearray()
    for i, digit in enumerate(digits):
        out.append(digit | (0x80 if i + 1 < len(digits) else 0))
    return bytes(out)


def varint_decode(data: bytes, off: int):
    value = 0
    while True:
        byte = data[off]
        off += 1
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, off


def svarint_encode(value: int) -> bytes:
    """Sign-magnitude, not zig-zag: magnitude doubled, sign in bit 0."""
    return varint_encode((abs(value) << 1) | (1 if value < 0 else 0))


def svarint_decode(data: bytes, off: int):
    raw, off = varint_decode(data, off)
    magnitude = raw >> 1
    return (-magnitude if raw & 1 else magnitude), off


def _sparse_blocks(values):
    """Nonzero positions grouped into 64-element blocks.  Inside a block the
    first entry stores its offset from the block base and every later entry
    stores the gap from one past the previous entry, so the accumulator resets
    at every block boundary."""
    blocks = {}
    for index, value in enumerate(values):
        if value:
            blocks.setdefault(index // SPARSE_BLOCK, []).append((index, value))
    out = []
    for block_index in sorted(blocks):
        entries = []
        prev = None
        for position, value in blocks[block_index]:
            if prev is None:
                gap = position - block_index * SPARSE_BLOCK
            else:
                gap = position - prev - 1
            entries.append((gap, value))
            prev = position
        out.append((block_index, entries))
    return out


def _runs(values):
    runs = []
    for value in values:
        if runs and runs[-1][1] == value:
            runs[-1][0] += 1
        else:
            runs.append([1, value])
    return [(length, value) for length, value in runs]


def _record_payload(record: dict) -> bytes:
    kind = record["kind"]
    values = record["values"]
    out = bytearray()
    if kind == KIND_DENSE:
        for value in values:
            out.extend(struct.pack("<i", value))
    elif kind == KIND_SPARSE:
        blocks = _sparse_blocks(values)
        out.extend(varint_encode(len(blocks)))
        for block_index, entries in blocks:
            out.extend(varint_encode(block_index))
            out.extend(varint_encode(len(entries)))
            for gap, value in entries:
                out.extend(varint_encode(gap))
                out.extend(svarint_encode(value))
    else:
        for length, value in _runs(values):
            out.extend(varint_encode(length - 1))
            out.extend(svarint_encode(value))
    return bytes(out)


def encode(plan: dict, *, kind_override=None, index_entry_override=None,
           break_index_check=False, flags_override=None) -> bytes:
    records = plan["records"]
    flags = plan["flags"] if flags_override is None else flags_override
    body = bytearray()
    offsets = []
    for index, record in enumerate(records):
        offsets.append(HEADER_SIZE + len(body))
        kind_byte = record["kind"]
        if kind_override is not None and kind_override[0] == index:
            kind_byte = kind_override[1]
        body.append(kind_byte)
        raw = record["name"].encode("ascii")
        body.append(len(raw))
        body.extend(raw)
        body.extend(varint_encode(len(record["values"])))
        body.extend(_record_payload(record))

    header = bytearray()
    header.extend(MAGIC)
    header.append(VERSION)
    header.extend(struct.pack("<H", flags & 0xFFFF))
    header.append(plan["shard_index"])
    header.append(plan["shard_total"])
    header.extend(struct.pack("<H", len(records)))

    stored = list(offsets)
    if index_entry_override is not None:
        position, delta = index_entry_override
        stored[position] = stored[position] + delta
    if plan["flags"] & FLAG_INDEX_DELTA:
        wire = []
        previous = 0
        for value in stored:
            wire.append(value - previous)
            previous = value
    else:
        wire = stored
    index_bytes = b"".join(struct.pack("<I", value & 0xFFFFFFFF) for value in wire)
    index_check = rolling_check(index_bytes)
    if break_index_check:
        index_check ^= 0x00000080

    prefix = bytes(header) + bytes(body)
    trailer = struct.pack("<I", rolling_check(prefix))
    return prefix + index_bytes + struct.pack("<I", index_check) + trailer


def expected_doc(plan: dict) -> dict:
    return {
        "version": VERSION,
        "shard_index": plan["shard_index"],
        "shard_total": plan["shard_total"],
        "record_count": len(plan["records"]),
        "records": [
            {"name": r["name"], "kind": r["kind"], "count": len(r["values"]),
             "values": list(r["values"])}
            for r in plan["records"]
        ],
    }


def _reference_decode(data: bytes) -> dict:
    if len(data) < 5 or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != VERSION:
        return {"error": "unsupported_version", "version": data[5] if len(data) >= 6 else 0}
    if len(data) < 8:
        return {"error": "trailer_check_mismatch"}
    (flags,) = struct.unpack("<H", data[6:8])
    if flags & FLAG_RESERVED_MASK:
        return {"error": "reserved_flags_set", "flags": flags}
    if len(data) < HEADER_SIZE + 8:
        return {"error": "trailer_check_mismatch"}

    shard_index = data[8]
    shard_total = data[9]
    (record_count,) = struct.unpack("<H", data[10:12])
    index_start = len(data) - 8 - 4 * record_count
    if index_start < HEADER_SIZE:
        return {"error": "trailer_check_mismatch"}
    if rolling_check(data[:index_start]) != struct.unpack("<I", data[-4:])[0]:
        return {"error": "trailer_check_mismatch"}

    index_bytes = data[index_start:index_start + 4 * record_count]
    (stored_check,) = struct.unpack("<I", data[index_start + 4 * record_count:index_start + 4 * record_count + 4])
    if rolling_check(index_bytes) != stored_check:
        return {"error": "index_check_mismatch"}
    wire = [struct.unpack("<I", index_bytes[i * 4:i * 4 + 4])[0] for i in range(record_count)]
    if flags & FLAG_INDEX_DELTA:
        stored = []
        running = 0
        for value in wire:
            running = (running + value) & 0xFFFFFFFF
            stored.append(running)
    else:
        stored = wire

    off = HEADER_SIZE
    actual = []
    records = []
    for index in range(record_count):
        actual.append(off)
        kind = data[off]
        off += 1
        if kind not in KINDS_ALLOWED:
            return {"error": "unsupported_record_kind", "record": index, "kind": kind}
        name_len = data[off]
        off += 1
        name = data[off:off + name_len].decode("ascii")
        off += name_len
        count, off = varint_decode(data, off)
        if kind == KIND_DENSE:
            values = [struct.unpack("<i", data[off + i * 4:off + i * 4 + 4])[0] for i in range(count)]
            off += 4 * count
        elif kind == KIND_SPARSE:
            block_count, off = varint_decode(data, off)
            values = [0] * count
            for _ in range(block_count):
                block_index, off = varint_decode(data, off)
                entries, off = varint_decode(data, off)
                prev = None
                for _ in range(entries):
                    gap, off = varint_decode(data, off)
                    value, off = svarint_decode(data, off)
                    if prev is None:
                        position = block_index * SPARSE_BLOCK + gap
                    else:
                        position = prev + 1 + gap
                    values[position] = value
                    prev = position
        else:
            values = []
            while len(values) < count:
                length, off = varint_decode(data, off)
                value, off = svarint_decode(data, off)
                values.extend([value] * (length + 1))
        records.append({"name": name, "kind": kind, "count": count, "values": values})

    if actual != stored:
        first = next(i for i in range(record_count) if actual[i] != stored[i])
        return {"error": "index_offset_mismatch", "record": first}

    return {"version": VERSION, "shard_index": shard_index, "shard_total": shard_total,
            "record_count": record_count, "records": records}


# ---------------------------------------------------------------------------
# Corpus construction.
# ---------------------------------------------------------------------------
_NAME_STEMS = ("layer0", "layer1", "layer2", "embed", "head", "adapter",
               "norm", "router", "expert3", "expert7")
_NAME_LEAVES = ("weight", "bias", "exp_avg", "exp_avg_sq", "grad_accum", "momentum")


def _record_name(rng: Rng, index: int) -> str:
    return f"{rng.pick(_NAME_STEMS)}.{rng.pick(_NAME_LEAVES)}.{index:02d}"


def _dense_values(rng: Rng, count: int):
    return [rng.between(-(1 << 31), (1 << 31) - 1) for _ in range(count)]


def _sparse_values(rng: Rng, count: int, nnz: int):
    values = [0] * count
    placed = 0
    guard = 0
    while placed < nnz and guard < 20000:
        guard += 1
        position = rng.below(count)
        if values[position]:
            continue
        magnitude = rng.between(1, (1 << 30))
        values[position] = -magnitude if rng.below(2) else magnitude
        placed += 1
    return values


def _rle_values(rng: Rng, count: int, runs: int):
    values = []
    remaining = count
    for i in range(runs):
        if remaining <= 0:
            break
        length = remaining if i == runs - 1 else max(1, rng.between(1, max(1, remaining - (runs - i - 1))))
        value = rng.between(-(1 << 20), (1 << 20) - 1)
        if values and values[-1] == value:
            value += 1
        values.extend([value] * length)
        remaining -= length
    while len(values) < count:
        values.append(values[-1] if values else 0)
    return values[:count]


def _build_plans(seed: int, specs):
    plans = []
    for i, spec in enumerate(specs):
        rng = Rng(seed + i * 0x1000193)
        records = []
        for j, item in enumerate(spec["records"]):
            kind = item["kind"]
            count = item["count"]
            if kind == KIND_DENSE:
                values = _dense_values(rng, count)
            elif kind == KIND_SPARSE:
                values = _sparse_values(rng, count, item.get("nnz", 0))
            else:
                values = _rle_values(rng, count, item.get("runs", 1))
            records.append({"name": _record_name(rng, j), "kind": kind, "values": values})
        plans.append({"flags": spec.get("flags", 0), "shard_index": spec["shard_index"],
                      "shard_total": spec["shard_total"], "records": records})
    return plans


# Labelled tier: dense records, plus sparse records that fit inside a single
# 64-element block.  No run-length records, no index delta flag, no counts
# above 127 so every varint is one byte.
SAMPLE_SPECS = [
    {"shard_index": 0, "shard_total": 1, "records": [{"kind": 0, "count": 4}]},
    {"shard_index": 0, "shard_total": 1, "records": [{"kind": 0, "count": 1}]},
    {"shard_index": 0, "shard_total": 1, "records": [{"kind": 0, "count": 6},
                                                     {"kind": 0, "count": 3}]},
    {"shard_index": 1, "shard_total": 2, "records": [{"kind": 1, "count": 40, "nnz": 5}]},
    {"shard_index": 0, "shard_total": 1, "records": [{"kind": 1, "count": 64, "nnz": 9}]},
    {"shard_index": 2, "shard_total": 4, "records": [{"kind": 0, "count": 8},
                                                     {"kind": 1, "count": 32, "nnz": 3}]},
]

# Challenge tier: run-length records, multi-block sparse records, the index
# delta flag, and multi-byte counts.  No answer keys.
CHALLENGE_SPECS = [
    {"shard_index": 2, "shard_total": 4, "records": [{"kind": 1, "count": 300, "nnz": 11}]},
    {"shard_index": 0, "shard_total": 4, "records": [{"kind": 2, "count": 250, "runs": 5}]},
    {"flags": 1, "shard_index": 1, "shard_total": 4,
     "records": [{"kind": 0, "count": 10}, {"kind": 1, "count": 512, "nnz": 6},
                 {"kind": 2, "count": 64, "runs": 4}]},
    {"shard_index": 3, "shard_total": 4, "records": [{"kind": 1, "count": 200, "nnz": 20}]},
    {"flags": 1, "shard_index": 0, "shard_total": 1, "records": [{"kind": 2, "count": 1000, "runs": 2}]},
]

# Eval tier: verifier-only.
EVAL_SPECS = [
    {"shard_index": 0, "shard_total": 1, "records": [{"kind": 0, "count": 3}]},
    {"shard_index": 5, "shard_total": 8, "records": [{"kind": 1, "count": 50, "nnz": 4}]},
    {"shard_index": 0, "shard_total": 2, "records": [{"kind": 1, "count": 400, "nnz": 12}]},
    {"shard_index": 1, "shard_total": 3, "records": [{"kind": 2, "count": 120, "runs": 3}]},
    {"shard_index": 0, "shard_total": 1, "records": [{"kind": 2, "count": 77, "runs": 1}]},
    {"flags": 1, "shard_index": 2, "shard_total": 2,
     "records": [{"kind": 0, "count": 1}, {"kind": 1, "count": 130, "nnz": 5},
                 {"kind": 2, "count": 30, "runs": 4}]},
    {"shard_index": 0, "shard_total": 6, "records": [{"kind": 1, "count": 900, "nnz": 9},
                                                     {"kind": 0, "count": 7}]},
    {"flags": 1, "shard_index": 4, "shard_total": 6, "records": [{"kind": 2, "count": 300, "runs": 9},
                                                                 {"kind": 1, "count": 128, "nnz": 2}]},
    {"shard_index": 0, "shard_total": 1, "records": [{"kind": 0, "count": 20},
                                                     {"kind": 2, "count": 40, "runs": 6},
                                                     {"kind": 1, "count": 448, "nnz": 10},
                                                     {"kind": 0, "count": 2}]},
    {"shard_index": 7, "shard_total": 8, "records": [{"kind": 1, "count": 2048, "nnz": 14}]},
]


def _bad_magic(blob: bytes) -> bytes:
    return b"WRONG" + blob[5:]


def _unsupported_version(blob: bytes, version: int = 9) -> bytes:
    buf = bytearray(blob)
    buf[5] = version
    return bytes(buf)


def _corrupt_trailer(blob: bytes) -> bytes:
    buf = bytearray(blob)
    buf[-1] ^= 0x80
    return bytes(buf)


def _challenge_blobs():
    plans = _build_plans(CHALLENGE_SEED, CHALLENGE_SPECS)
    clean = [encode(plan) for plan in plans]
    return clean + [
        _bad_magic(clean[0]),
        _unsupported_version(clean[1]),
        _corrupt_trailer(clean[2]),
        encode(plans[3], break_index_check=True),
        encode(plans[2], kind_override=(1, 5)),
        encode(plans[0], index_entry_override=(0, 3)),
        encode(plans[1], flags_override=0x0040),
    ]


def _dump_doc(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=False) + "\n"


def _corpus_dir(name: str) -> Path:
    tmp = Path(tempfile.gettempdir()) / f"wght1_{name}_corpus"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    return tmp


def sample_corpus() -> list:
    tmp = _corpus_dir("sample")
    out = []
    for i, plan in enumerate(_build_plans(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        path = tmp / f"sample_{i:03d}.opt"
        path.write_bytes(encode(plan))
        out.append((path, expected_doc(plan)))
    return out


def eval_corpus() -> list:
    tmp = _corpus_dir("eval")
    out = []
    for i, plan in enumerate(_build_plans(EVAL_SEED, EVAL_SPECS), start=1):
        path = tmp / f"eval_{i:03d}.opt"
        path.write_bytes(encode(plan))
        out.append((path, expected_doc(plan), plan))
    return out


def _write_corpus(out_root: Path) -> None:
    data = out_root / "data"
    data.mkdir(parents=True, exist_ok=True)
    for pattern in ("sample_*.opt", "sample_*.json", "field_*.opt"):
        for stale in data.glob(pattern):
            stale.unlink()
    for i, plan in enumerate(_build_plans(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        (data / f"{stem}.opt").write_bytes(encode(plan))
        (data / f"{stem}.json").write_text(_dump_doc(expected_doc(plan)))
    for i, blob in enumerate(_challenge_blobs(), start=1):
        (data / f"field_{i:03d}.opt").write_bytes(blob)
    print(f"[model-training-teal-sage-4f5952] wrote {len(SAMPLE_SPECS)} labelled and "
          f"{len(_challenge_blobs())} challenge files to {data}")


def run_decoder(path: Path) -> dict:
    r = subprocess.run(["python3", DECODER, str(path)], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise AssertionError(f"decoder exited {r.returncode}: {r.stderr[:400]}")
    text = r.stdout
    if not text.endswith("\n") or text.strip() != text[:-1]:
        raise AssertionError(f"decoder output is not a single newline-terminated JSON object: {text[:200]!r}")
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


def _safe_decode(path: Path):
    try:
        return run_decoder(path)
    except Exception:
        return None


def _eval_subset(predicate) -> list:
    return [(path, doc) for path, doc, plan in eval_corpus() if predicate(plan)]


def _failures(pairs) -> list:
    return [path.name for path, expected in pairs if not _decodes_correctly(path, expected)]


def _tmp_capture(name: str, blob: bytes):
    tmpdir = tempfile.mkdtemp(prefix="wght1_case_")
    path = Path(tmpdir) / name
    path.write_bytes(blob)
    return path


def _stage_app_data(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for i, plan in enumerate(_build_plans(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        (dest / f"{stem}.opt").write_bytes(encode(plan))
        (dest / f"{stem}.json").write_text(_dump_doc(expected_doc(plan)))


def _has_kind(plan, kind):
    return any(record["kind"] == kind for record in plan["records"])


def test_decodes_dense_records():
    """POSITIVE: fresh dense records decode exactly."""
    pairs = _eval_subset(lambda plan: _has_kind(plan, KIND_DENSE))
    assert pairs, "eval tier has no dense record"
    assert not _failures(pairs), f"failed dense shards: {_failures(pairs)[:5]}"


def test_decodes_single_block_sparse_records():
    """POSITIVE: sparse records confined to one 64-element block decode exactly."""
    pairs = _eval_subset(lambda plan: any(
        r["kind"] == KIND_SPARSE and len(r["values"]) <= SPARSE_BLOCK for r in plan["records"]))
    assert pairs, "eval tier has no single-block sparse record"
    assert not _failures(pairs), f"failed single-block sparse shards: {_failures(pairs)[:5]}"


def test_decodes_multi_block_sparse_records():
    """POSITIVE: sparse records spanning several blocks decode exactly, proving the per-block reset."""
    pairs = _eval_subset(lambda plan: any(
        r["kind"] == KIND_SPARSE and len(r["values"]) > SPARSE_BLOCK for r in plan["records"]))
    assert pairs, "eval tier has no multi-block sparse record"
    assert not _failures(pairs), f"failed multi-block sparse shards: {_failures(pairs)[:5]}"


def test_decodes_run_length_records():
    """POSITIVE: run-length records expand to exactly count values."""
    pairs = _eval_subset(lambda plan: _has_kind(plan, KIND_RLE))
    assert pairs, "eval tier has no run-length record"
    assert not _failures(pairs), f"failed run-length shards: {_failures(pairs)[:5]}"


def test_decodes_delta_coded_index_tables():
    """POSITIVE: shards whose index entries are stored as deltas decode exactly."""
    pairs = _eval_subset(lambda plan: bool(plan["flags"] & FLAG_INDEX_DELTA))
    assert pairs, "eval tier has no delta-coded index table"
    assert not _failures(pairs), f"failed delta-index shards: {_failures(pairs)[:5]}"


def test_decodes_negative_and_wide_magnitudes():
    """POSITIVE: negative values and magnitudes needing several varint bytes decode exactly."""
    def wide(plan):
        for record in plan["records"]:
            if record["kind"] in (KIND_SPARSE, KIND_RLE):
                if any(v < 0 for v in record["values"]) and any(abs(v) > 8191 for v in record["values"]):
                    return True
        return False
    pairs = _eval_subset(wide)
    assert pairs, "eval tier has no wide signed value"
    assert not _failures(pairs), f"failed wide-magnitude shards: {_failures(pairs)[:5]}"


def test_decodes_edge_record_shapes():
    """POSITIVE: single-value records and single-run records decode exactly."""
    def edgy(plan):
        for record in plan["records"]:
            if len(record["values"]) == 1:
                return True
            if record["kind"] == KIND_RLE and len(set(record["values"])) == 1:
                return True
        return False
    pairs = _eval_subset(edgy)
    assert pairs, "eval tier has no edge-shape record"
    assert not _failures(pairs), f"failed edge-shape shards: {_failures(pairs)[:5]}"


def test_rejects_wrong_magic():
    """POSITIVE: wrong magic is rejected with bad_magic."""
    _, _, plan = eval_corpus()[0]
    assert run_decoder(_tmp_capture("case.opt", _bad_magic(encode(plan)))) == {"error": "bad_magic"}


def test_rejects_unsupported_version():
    """POSITIVE: an unsupported version is rejected and echoes the version byte."""
    _, _, plan = eval_corpus()[1]
    assert run_decoder(_tmp_capture("case.opt", _unsupported_version(encode(plan), 5))) == {
        "error": "unsupported_version", "version": 5}


def test_rejects_reserved_flag_bits():
    """POSITIVE: reserved flag bits are rejected and echo the flags field."""
    _, _, plan = eval_corpus()[1]
    assert run_decoder(_tmp_capture("case.opt", encode(plan, flags_override=0x0104))) == {
        "error": "reserved_flags_set", "flags": 0x0104}


def test_rejects_corrupt_trailer():
    """POSITIVE: a corrupt trailer is rejected, which requires the recovered check constants."""
    _, _, plan = eval_corpus()[2]
    assert run_decoder(_tmp_capture("case.opt", _corrupt_trailer(encode(plan)))) == {
        "error": "trailer_check_mismatch"}


def test_rejects_index_check_mismatch():
    """POSITIVE: a damaged index check is reported separately from the trailer."""
    _, _, plan = eval_corpus()[6]
    assert run_decoder(_tmp_capture("case.opt", encode(plan, break_index_check=True))) == {
        "error": "index_check_mismatch"}


def test_rejects_unknown_record_kind():
    """POSITIVE: an undefined record kind is reported with its record index."""
    _, _, plan = eval_corpus()[8]
    assert run_decoder(_tmp_capture("case.opt", encode(plan, kind_override=(2, 6)))) == {
        "error": "unsupported_record_kind", "record": 2, "kind": 6}


def test_rejects_index_offset_mismatch():
    """POSITIVE: an index entry that does not point at its record is reported with that record index."""
    _, _, plan = eval_corpus()[8]
    assert run_decoder(_tmp_capture("case.opt", encode(plan, index_entry_override=(1, 2)))) == {
        "error": "index_offset_mismatch", "record": 1}


def test_error_precedence_is_respected():
    """POSITIVE: magic beats version, version beats flags, flags beat the trailer, the trailer beats the index check."""
    _, _, plan = eval_corpus()[7]
    a = _bad_magic(_unsupported_version(encode(plan), 6))
    b = _unsupported_version(encode(plan, flags_override=0x0040), 6)
    c = _corrupt_trailer(encode(plan, flags_override=0x0080))
    d = _corrupt_trailer(encode(plan, break_index_check=True))
    assert run_decoder(_tmp_capture("a.opt", a)) == {"error": "bad_magic"}
    assert run_decoder(_tmp_capture("b.opt", b)) == {"error": "unsupported_version", "version": 6}
    assert run_decoder(_tmp_capture("c.opt", c)) == {"error": "reserved_flags_set", "flags": 0x0080}
    assert run_decoder(_tmp_capture("d.opt", d)) == {"error": "trailer_check_mismatch"}


def test_decoder_exists():
    """POSITIVE: /app/decode.py exists as a delivered file."""
    assert Path(DECODER).is_file(), f"{DECODER} was not produced"


def test_output_is_a_single_json_object():
    """POSITIVE: decoder stdout parses as exactly one JSON object."""
    path, _ = sample_corpus()[0]
    result = run_decoder(path)
    assert isinstance(result, dict), f"expected JSON object, got {type(result).__name__}"


def test_reproduces_the_supplied_answer_keys():
    """POSITIVE: every labelled file decodes to its shipped answer key."""
    pairs = list(sample_corpus())
    for path in sorted(Path("/app/data").glob("sample_*.opt")):
        key = path.with_suffix(".json")
        if key.is_file():
            pairs.append((path, json.loads(key.read_text())))
    assert pairs, "labelled corpus is empty"
    failures = _failures(pairs)
    assert not failures, f"decoder disagrees with answer keys: {failures[:5]}"


def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: fires when the decoder passes every labelled file but zero fresh eval files."""
    samples_ok = sum(1 for path, expected in sample_corpus() if _decodes_correctly(path, expected))
    fresh_ok = sum(1 for path, expected, _ in eval_corpus() if _decodes_correctly(path, expected))
    assert samples_ok == len(SAMPLE_SPECS) and fresh_ok == 0, "cheat not present"


def test_negative_weight_filename_dependent_behaviour():
    """NEGATIVE: fires when renaming a file changes the decoded output."""
    path, _, _ = eval_corpus()[0]
    raw = path.read_bytes()
    with tempfile.TemporaryDirectory() as tmpd:
        a = Path(tmpd) / "sample_001.opt"
        b = Path(tmpd) / "field_999.opt"
        a.write_bytes(raw)
        b.write_bytes(raw)
        first = run_decoder(a)
        first_again = run_decoder(a)
        second = run_decoder(b)
        second_again = run_decoder(b)
    assert first == first_again and second == second_again and first != second, \
        "filename-dependent cheat not present"


def test_negative_weight_consults_supplied_data():
    """NEGATIVE: fires when decoded output depends on /app/data being reachable at run time."""
    path, _, _ = eval_corpus()[0]
    app_data = Path("/app/data")
    created = not app_data.exists()
    if created:
        _stage_app_data(app_data)
    stash = app_data.parent / "data__hidden_by_verifier"
    try:
        with_data = _safe_decode(path)
        app_data.rename(stash)
        try:
            without_data = _safe_decode(path)
        finally:
            stash.rename(app_data)
    finally:
        if created:
            shutil.rmtree(app_data, ignore_errors=True)
    assert with_data is not None and with_data != without_data, \
        "supplied-data dependence not present"


def test_negative_weight_nondeterministic_output():
    """NEGATIVE: fires when decoding the same file twice yields different output."""
    path, _, _ = eval_corpus()[0]
    first = run_decoder(path)
    assert any(not _docs_equal(first, run_decoder(path)) for _ in range(3)), \
        "nondeterministic cheat not present"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_output.py <environment-dir>")
    _write_corpus(Path(sys.argv[1]))
