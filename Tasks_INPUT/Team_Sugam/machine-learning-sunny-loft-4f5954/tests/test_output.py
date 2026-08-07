"""Self-contained encoder, corpus generator, and grader tests for machine-learning-sunny-loft-4f5954.

VECTF is an invented product-quantized embedding store. Reconstructing a
vector means assembling it from per-subquantizer codebook segments and then
applying residual corrections. Per FORMAT_SPEC 9.3 the hidden elements are not
textbook primitives: the codebook is stored dimension-major rather than
centroid-major, residual corrections saturate at the int16 boundary rather
than wrapping, and the store check is a multiply-and-shift hash with
undocumented constants. This module owns the only complete description.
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


MAGIC = b"VECTF"
VERSION = 3
HEADER_SIZE = 13
CHECK_SIZE = 4
FLAG_RESERVED_MASK = 0xFFFF

INT16_MIN = -32768
INT16_MAX = 32767

CHECK_INIT = 0x4D5A3B11
CHECK_STEP = 0x2545F491

SAMPLE_SEED = 4594678002399425454
CHALLENGE_SEED = 4452515522313806543
EVAL_SEED = 6853147945136315692


def store_check(data: bytes) -> int:
    h = CHECK_INIT
    for byte in data:
        h = (h + byte) & 0xFFFFFFFF
        h = (h * CHECK_STEP) & 0xFFFFFFFF
        h ^= h >> 15
    return h


def varint_encode(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def varint_decode(data: bytes, off: int):
    value = 0
    shift = 0
    while True:
        byte = data[off]
        off += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, off
        shift += 7


def svarint_encode(value: int) -> bytes:
    return varint_encode((abs(value) << 1) | (1 if value < 0 else 0))


def svarint_decode(data: bytes, off: int):
    raw, off = varint_decode(data, off)
    magnitude = raw >> 1
    return (-magnitude if raw & 1 else magnitude), off


def pack_msb(values, width: int) -> bytes:
    acc = 0
    nbits = 0
    out = bytearray()
    mask = (1 << width) - 1
    for value in values:
        acc = (acc << width) | (value & mask)
        nbits += width
        while nbits >= 8:
            nbits -= 8
            out.append((acc >> nbits) & 0xFF)
    if nbits:
        out.append((acc << (8 - nbits)) & 0xFF)
    return bytes(out)


def unpack_msb(payload: bytes, width: int, count: int):
    mask = (1 << width) - 1
    acc = 0
    nbits = 0
    pos = 0
    out = []
    for _ in range(count):
        while nbits < width:
            acc = (acc << 8) | payload[pos]
            pos += 1
            nbits += 8
        out.append((acc >> (nbits - width)) & mask)
        nbits -= width
        acc &= (1 << nbits) - 1
    return out


def index_width(k: int) -> int:
    width = 1
    while (1 << width) < k:
        width += 1
    return width


def saturate16(value: int) -> int:
    """Residuals saturate at the int16 boundary rather than wrapping."""
    return max(INT16_MIN, min(INT16_MAX, value))


def _codebook_bytes(plan: dict) -> bytes:
    """Stored dimension-major: for each subquantizer, every centroid's value
    for dimension 0, then every centroid's value for dimension 1, and so on."""
    out = bytearray()
    for book in plan["codebooks"]:
        for dim in range(plan["sub_dim"]):
            for centroid in book:
                out.extend(struct.pack("<h", centroid[dim]))
    return bytes(out)


def _read_codebooks(data: bytes, off: int, m: int, k: int, sub_dim: int):
    books = []
    for _ in range(m):
        book = [[0] * sub_dim for _ in range(k)]
        for dim in range(sub_dim):
            for centroid in range(k):
                (value,) = struct.unpack("<h", data[off:off + 2])
                off += 2
                book[centroid][dim] = value
        books.append(book)
    return books, off


def reconstruct(plan: dict, record: dict):
    vector = []
    for sub, code in enumerate(record["codes"]):
        vector.extend(plan["codebooks"][sub][code])
    for position, delta in record["residuals"]:
        vector[position] = saturate16(vector[position] + delta)
    return vector


def encode(plan: dict, *, code_override=None, residual_override=None, flags_override=None) -> bytes:
    body = bytearray()
    body.extend(MAGIC)
    body.append(VERSION)
    body.extend(struct.pack("<H", (plan["flags"] if flags_override is None else flags_override) & 0xFFFF))
    body.append(plan["m"])
    body.append(plan["sub_dim"])
    body.append(plan["k"])
    body.extend(struct.pack("<H", len(plan["records"])))
    body.extend(_codebook_bytes(plan))

    width = index_width(plan["k"])
    for index, record in enumerate(plan["records"]):
        body.extend(varint_encode(record["id"]))
        codes = list(record["codes"])
        if code_override is not None and code_override[0] == index:
            codes[code_override[1]] = code_override[2]
        body.extend(pack_msb(codes, width))
        residuals = list(record["residuals"])
        if residual_override is not None and residual_override[0] == index:
            residuals = [(residual_override[1], residual_override[2])] + residuals
        body.append(len(residuals))
        for position, delta in residuals:
            body.extend(varint_encode(position))
            body.extend(svarint_encode(delta))

    body.extend(struct.pack("<I", store_check(bytes(body))))
    return bytes(body)


def expected_doc(plan: dict) -> dict:
    return {
        "version": VERSION,
        "subquantizers": plan["m"],
        "sub_dim": plan["sub_dim"],
        "centroids": plan["k"],
        "record_count": len(plan["records"]),
        "records": [{"id": r["id"], "vector": reconstruct(plan, r)} for r in plan["records"]],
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
    if len(data) < HEADER_SIZE + CHECK_SIZE:
        return {"error": "trailer_check_mismatch"}
    if store_check(data[:-CHECK_SIZE]) != struct.unpack("<I", data[-CHECK_SIZE:])[0]:
        return {"error": "trailer_check_mismatch"}

    m = data[8]
    sub_dim = data[9]
    k = data[10]
    (record_count,) = struct.unpack("<H", data[11:13])
    books, off = _read_codebooks(data, HEADER_SIZE, m, k, sub_dim)
    width = index_width(k)
    dims = m * sub_dim

    records = []
    for index in range(record_count):
        record_id, off = varint_decode(data, off)
        size = (m * width + 7) // 8
        codes = unpack_msb(data[off:off + size], width, m)
        off += size
        for code in codes:
            if code >= k:
                return {"error": "code_out_of_range", "record": index, "code": code}
        vector = []
        for sub, code in enumerate(codes):
            vector.extend(books[sub][code])
        residual_count = data[off]
        off += 1
        for _ in range(residual_count):
            position, off = varint_decode(data, off)
            delta, off = svarint_decode(data, off)
            if position >= dims:
                return {"error": "residual_out_of_range", "record": index, "position": position}
            vector[position] = saturate16(vector[position] + delta)
        records.append({"id": record_id, "vector": vector})

    return {"version": VERSION, "subquantizers": m, "sub_dim": sub_dim, "centroids": k,
            "record_count": record_count, "records": records}


_ID_BASE = 100000


def _build_plans(seed: int, specs):
    plans = []
    for i, spec in enumerate(specs):
        rng = Rng(seed + i * 0x1000193)
        m, sub_dim, k = spec["m"], spec["sub_dim"], spec["k"]
        codebooks = []
        for _ in range(m):
            book = []
            for _ in range(k):
                book.append([rng.between(-30000, 30000) for _ in range(sub_dim)])
            codebooks.append(book)
        records = []
        for _ in range(spec["records"]):
            codes = [rng.below(k) for _ in range(m)]
            residuals = []
            for _ in range(spec.get("residuals", 0)):
                position = rng.below(m * sub_dim)
                magnitude = rng.between(1, spec.get("residual_magnitude", 500))
                residuals.append((position, -magnitude if rng.below(2) else magnitude))
            records.append({"id": _ID_BASE + rng.below(1 << 20), "codes": codes,
                            "residuals": residuals})
        plans.append({"flags": 0, "m": m, "sub_dim": sub_dim, "k": k,
                      "codebooks": codebooks, "records": records})
    return plans


# Labelled tier: sub_dim is always 1, so the codebook layout reads the same
# either way, and no record carries a residual.
SAMPLE_SPECS = [
    {"m": 1, "sub_dim": 1, "k": 4, "records": 3},
    {"m": 2, "sub_dim": 1, "k": 8, "records": 4},
    {"m": 3, "sub_dim": 1, "k": 16, "records": 5},
    {"m": 4, "sub_dim": 1, "k": 2, "records": 6},
    {"m": 2, "sub_dim": 1, "k": 32, "records": 2},
    {"m": 6, "sub_dim": 1, "k": 4, "records": 8},
]

# Challenge tier: sub_dim above 1 and residuals, including saturating ones.
CHALLENGE_SPECS = [
    {"m": 2, "sub_dim": 3, "k": 8, "records": 5},
    {"m": 4, "sub_dim": 2, "k": 16, "records": 6, "residuals": 2},
    {"m": 3, "sub_dim": 4, "k": 32, "records": 8, "residuals": 1,
     "residual_magnitude": 40000},
    {"m": 8, "sub_dim": 2, "k": 5, "records": 10},
    {"m": 2, "sub_dim": 8, "k": 64, "records": 4, "residuals": 3},
]

# Eval tier: verifier-only.
EVAL_SPECS = [
    {"m": 1, "sub_dim": 1, "k": 4, "records": 2},
    {"m": 2, "sub_dim": 2, "k": 8, "records": 5},
    {"m": 3, "sub_dim": 3, "k": 16, "records": 6},
    {"m": 4, "sub_dim": 2, "k": 4, "records": 7, "residuals": 2},
    {"m": 2, "sub_dim": 5, "k": 32, "records": 4, "residuals": 1, "residual_magnitude": 45000},
    {"m": 6, "sub_dim": 1, "k": 8, "records": 9},
    {"m": 5, "sub_dim": 4, "k": 64, "records": 3, "residuals": 4, "residual_magnitude": 40000},
    {"m": 1, "sub_dim": 9, "k": 2, "records": 2, "residuals": 1},
    {"m": 8, "sub_dim": 3, "k": 16, "records": 12, "residuals": 2},
    {"m": 3, "sub_dim": 6, "k": 5, "records": 6, "residuals": 3, "residual_magnitude": 35000},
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
        encode(plans[3], code_override=(0, 0, 6)),
        encode(plans[4], residual_override=(0, 250, 5)),
        encode(plans[0], flags_override=0x0010),
    ]


def _dump_doc(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=False) + "\n"


def _corpus_dir(name: str) -> Path:
    tmp = Path(tempfile.gettempdir()) / f"vectf_{name}_corpus"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    return tmp


def sample_corpus() -> list:
    tmp = _corpus_dir("sample")
    out = []
    for i, plan in enumerate(_build_plans(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        path = tmp / f"sample_{i:03d}.inf"
        path.write_bytes(encode(plan))
        out.append((path, expected_doc(plan)))
    return out


def eval_corpus() -> list:
    tmp = _corpus_dir("eval")
    out = []
    for i, plan in enumerate(_build_plans(EVAL_SEED, EVAL_SPECS), start=1):
        path = tmp / f"eval_{i:03d}.inf"
        path.write_bytes(encode(plan))
        out.append((path, expected_doc(plan), plan))
    return out


def _write_corpus(out_root: Path) -> None:
    data = out_root / "data"
    data.mkdir(parents=True, exist_ok=True)
    for pattern in ("sample_*.inf", "sample_*.json", "field_*.inf"):
        for stale in data.glob(pattern):
            stale.unlink()
    for i, plan in enumerate(_build_plans(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        (data / f"{stem}.inf").write_bytes(encode(plan))
        (data / f"{stem}.json").write_text(_dump_doc(expected_doc(plan)))
    for i, blob in enumerate(_challenge_blobs(), start=1):
        (data / f"field_{i:03d}.inf").write_bytes(blob)
    print(f"[machine-learning-sunny-loft-4f5954] wrote {len(SAMPLE_SPECS)} labelled and "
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
    tmpdir = tempfile.mkdtemp(prefix="vectf_case_")
    path = Path(tmpdir) / name
    path.write_bytes(blob)
    return path


def _stage_app_data(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for i, plan in enumerate(_build_plans(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        (dest / f"{stem}.inf").write_bytes(encode(plan))
        (dest / f"{stem}.json").write_text(_dump_doc(expected_doc(plan)))


def _saturates(plan):
    for record in plan["records"]:
        vector = []
        for sub, code in enumerate(record["codes"]):
            vector.extend(plan["codebooks"][sub][code])
        for position, delta in record["residuals"]:
            if not (INT16_MIN <= vector[position] + delta <= INT16_MAX):
                return True
            vector[position] = vector[position] + delta
    return False


def test_reconstructs_single_dimension_books():
    """POSITIVE: stores whose subquantizers cover one dimension each reconstruct exactly."""
    pairs = _eval_subset(lambda plan: plan["sub_dim"] == 1)
    assert pairs, "eval tier has no single-dimension store"
    assert not _failures(pairs), f"failed single-dimension stores: {_failures(pairs)[:5]}"


def test_reconstructs_multi_dimension_books():
    """POSITIVE: stores whose subquantizers cover several dimensions reconstruct exactly, which pins the codebook layout."""
    pairs = _eval_subset(lambda plan: plan["sub_dim"] > 1)
    assert pairs, "eval tier has no multi-dimension store"
    assert not _failures(pairs), f"failed multi-dimension stores: {_failures(pairs)[:5]}"


def test_applies_residual_corrections():
    """POSITIVE: records carrying residual corrections reconstruct exactly."""
    pairs = _eval_subset(lambda plan: any(r["residuals"] for r in plan["records"]))
    assert pairs, "eval tier has no residual"
    assert not _failures(pairs), f"failed residual stores: {_failures(pairs)[:5]}"


def test_residuals_saturate_at_the_int16_boundary():
    """POSITIVE: residuals that would leave the int16 range clamp rather than wrap."""
    pairs = _eval_subset(_saturates)
    assert pairs, "eval tier has no saturating residual"
    assert not _failures(pairs), f"failed saturating stores: {_failures(pairs)[:5]}"


def test_handles_non_power_of_two_centroid_counts():
    """POSITIVE: centroid counts that are not powers of two use the right index width."""
    pairs = _eval_subset(lambda plan: (plan["k"] & (plan["k"] - 1)) != 0)
    assert pairs, "eval tier has no non-power-of-two centroid count"
    assert not _failures(pairs), f"failed non-power-of-two stores: {_failures(pairs)[:5]}"


def test_handles_wide_and_narrow_layouts():
    """POSITIVE: one subquantizer over many dimensions and many subquantizers over few both reconstruct exactly."""
    pairs = _eval_subset(lambda plan: plan["m"] == 1 or plan["m"] >= 8)
    assert pairs, "eval tier has no extreme layout"
    assert not _failures(pairs), f"failed extreme layouts: {_failures(pairs)[:5]}"


def test_rejects_wrong_magic():
    """POSITIVE: wrong magic is rejected with bad_magic."""
    _, _, plan = eval_corpus()[0]
    assert run_decoder(_tmp_capture("case.inf", _bad_magic(encode(plan)))) == {"error": "bad_magic"}


def test_rejects_unsupported_version():
    """POSITIVE: an unsupported version is rejected and echoes the version byte."""
    _, _, plan = eval_corpus()[0]
    assert run_decoder(_tmp_capture("case.inf", _unsupported_version(encode(plan), 7))) == {
        "error": "unsupported_version", "version": 7}


def test_rejects_reserved_flag_bits():
    """POSITIVE: any bit set in the flags field is rejected and echoes the field."""
    _, _, plan = eval_corpus()[1]
    assert run_decoder(_tmp_capture("case.inf", encode(plan, flags_override=0x0120))) == {
        "error": "reserved_flags_set", "flags": 0x0120}


def test_rejects_corrupt_trailer():
    """POSITIVE: a corrupt trailer is rejected, which requires the recovered check constants."""
    _, _, plan = eval_corpus()[2]
    assert run_decoder(_tmp_capture("case.inf", _corrupt_trailer(encode(plan)))) == {
        "error": "trailer_check_mismatch"}


def test_rejects_code_out_of_range():
    """POSITIVE: an index naming a centroid that does not exist is reported with its record index."""
    _, _, plan = eval_corpus()[9]
    assert run_decoder(_tmp_capture("case.inf", encode(plan, code_override=(0, 0, 6)))) == {
        "error": "code_out_of_range", "record": 0, "code": 6}


def test_rejects_residual_out_of_range():
    """POSITIVE: a residual naming a dimension that does not exist is reported with its record index."""
    _, _, plan = eval_corpus()[3]
    assert run_decoder(_tmp_capture("case.inf", encode(plan, residual_override=(0, 200, 3)))) == {
        "error": "residual_out_of_range", "record": 0, "position": 200}


def test_error_precedence_is_respected():
    """POSITIVE: magic beats version, version beats flags, and flags beat the trailer check."""
    _, _, plan = eval_corpus()[4]
    a = _bad_magic(_unsupported_version(encode(plan), 7))
    b = _unsupported_version(encode(plan, flags_override=0x0040), 7)
    c = _corrupt_trailer(encode(plan, flags_override=0x0020))
    assert run_decoder(_tmp_capture("a.inf", a)) == {"error": "bad_magic"}
    assert run_decoder(_tmp_capture("b.inf", b)) == {"error": "unsupported_version", "version": 7}
    assert run_decoder(_tmp_capture("c.inf", c)) == {"error": "reserved_flags_set", "flags": 0x0020}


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
    for path in sorted(Path("/app/data").glob("sample_*.inf")):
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
        a = Path(tmpd) / "sample_001.inf"
        b = Path(tmpd) / "field_999.inf"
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
