"""Self-contained encoder, corpus generator, and grader tests for {{BUNDLE_NAME}}."""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

MAGIC = {{MAGIC_ASCII}}
VERSION = {{VERSION_NUM}}
HEADER_SIZE = 7
TRAILER_SIZE = 4
DECODER = "/app/decode.py"

SAMPLE_SEED = {{SAMPLE_SEED}}
CHALLENGE_SEED = {{CHALLENGE_SEED}}
EVAL_SEED = {{EVAL_SEED}}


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


def encode(doc: dict) -> bytes:
    entries = doc["entries"]
    if doc["entry_count"] != len(entries):
        raise ValueError("entry_count does not match entries")
    body = bytearray()
    body.extend(MAGIC)
    body.append(VERSION)
    body.append(0)
    body.extend(struct.pack("<H", len(entries)))
    for entry in entries:
        key = entry["key"].encode("ascii")
        if len(key) > 255:
            raise ValueError("key too long")
        value = int(entry["value"])
        if not (-(1 << 31) <= value < (1 << 31)):
            raise ValueError("value out of i32 range")
        body.append(len(key))
        body.extend(key)
        body.extend(struct.pack("<i", value))
    body.extend(struct.pack("<I", zlib.crc32(bytes(body)) & 0xFFFFFFFF))
    return bytes(body)


def _reference_decode(data: bytes) -> dict:
    if len(data) < 5 or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != VERSION:
        return {"error": "unsupported_version", "version": (data[5] if len(data) >= 6 else 0)}
    if len(data) < HEADER_SIZE + 2 + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}
    body = data[:-TRAILER_SIZE]
    (given_crc,) = struct.unpack("<I", data[-TRAILER_SIZE:])
    if zlib.crc32(body) & 0xFFFFFFFF != given_crc:
        return {"error": "trailer_crc_mismatch"}
    off = HEADER_SIZE
    (entry_count,) = struct.unpack("<H", data[off : off + 2])
    off += 2
    entries = []
    try:
        for _ in range(entry_count):
            key_len = data[off]
            off += 1
            key = data[off : off + key_len].decode("ascii")
            off += key_len
            (value,) = struct.unpack("<i", data[off : off + 4])
            off += 4
            entries.append({"key": key, "value": value})
    except Exception:
        return {"error": "trailer_crc_mismatch"}
    return {"version": VERSION, "entry_count": entry_count, "entries": entries}


def _random_entries(rng: Rng, n: int) -> list[dict]:
    alphabet = "abcdefghijklmnopqrstuvwxyz"
    entries = []
    for i in range(n):
        length = rng.between(3, 12)
        key = "".join(rng.pick(alphabet) for _ in range(length)) + f"_{i:03d}"
        value = rng.between(-(1 << 31), (1 << 31) - 1)
        entries.append({"key": key, "value": value})
    return entries


def _make_doc(rng: Rng, n: int) -> dict:
    return {"version": VERSION, "entry_count": n, "entries": _random_entries(rng, n)}


SAMPLE_SPECS = [{"n": i + 1} for i in range(5)]
CHALLENGE_SPECS = [{"n": n} for n in [10, 20, 30]]
EVAL_SPECS = [{"n": n} for n in [1, 2, 3, 5, 10, 20, 50, 100]]


def _dump_doc(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=False) + "\n"


def _build_docs(seed: int, specs: list[dict]) -> list[dict]:
    return [_make_doc(Rng(seed + i * 0x1000193), spec["n"]) for i, spec in enumerate(specs)]


def _bad_magic(blob: bytes) -> bytes:
    return b"WRONG" + blob[5:]


def _unsupported_version(blob: bytes, version: int = 2) -> bytes:
    b = bytearray(blob)
    b[5] = version
    return bytes(b)


def _corrupt_trailer(blob: bytes) -> bytes:
    b = bytearray(blob)
    b[-1] ^= 0x80
    return bytes(b)


def _write_corpus(out_root: Path) -> None:
    data = out_root / "data"
    data.mkdir(parents=True, exist_ok=True)
    for pattern in ("sample_*.{{FORMAT_EXT}}", "sample_*.json", "field_*.{{FORMAT_EXT}}"):
        for stale in data.glob(pattern):
            stale.unlink()

    for i, doc in enumerate(_build_docs(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        (data / f"{stem}.{{FORMAT_EXT}}").write_bytes(encode(doc))
        (data / f"{stem}.json").write_text(_dump_doc(doc))

    clean_blobs = [encode(doc) for doc in _build_docs(CHALLENGE_SEED, CHALLENGE_SPECS)]
    blobs = clean_blobs + [
        _bad_magic(clean_blobs[0]),
        _unsupported_version(clean_blobs[1]),
        _corrupt_trailer(clean_blobs[2]),
    ]
    for i, blob in enumerate(blobs, start=1):
        (data / f"field_{i:03d}.{{FORMAT_EXT}}").write_bytes(blob)
    print(f"[{{BUNDLE_NAME}}] wrote {len(SAMPLE_SPECS)} labelled and {len(blobs)} challenge captures to {data}")


def sample_corpus() -> list[tuple[Path, dict]]:
    tmp = Path(tempfile.gettempdir()) / "tinyfmt_sample_corpus"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    out = []
    for i, doc in enumerate(_build_docs(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        path = tmp / f"sample_{i:03d}.{{FORMAT_EXT}}"
        path.write_bytes(encode(doc))
        out.append((path, doc))
    return out


def eval_corpus() -> list[tuple[Path, dict]]:
    tmp = Path(tempfile.gettempdir()) / "tinyfmt_eval_corpus"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    out = []
    for i, doc in enumerate(_build_docs(EVAL_SEED, EVAL_SPECS), start=1):
        path = tmp / f"eval_{i:03d}.{{FORMAT_EXT}}"
        path.write_bytes(encode(doc))
        out.append((path, doc))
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


def test_decoder_exists():
    """POSITIVE: /app/decode.py exists as a delivered file."""
    assert Path(DECODER).is_file(), f"{DECODER} was not produced"


def test_output_is_a_single_json_object():
    """POSITIVE: decoder stdout parses as exactly one JSON object."""
    path, _ = sample_corpus()[0]
    result = run_decoder(path)
    assert isinstance(result, dict), f"expected JSON object, got {type(result).__name__}"


def test_reproduces_the_supplied_answer_keys():
    """POSITIVE: every shipped labelled sample matches its answer key."""
    failures = []
    for path in sorted(Path("/app/data").glob("sample_*.{{FORMAT_EXT}}")):
        expected = json.loads(path.with_suffix(".json").read_text())
        if not _decodes_correctly(path, expected):
            failures.append(path.name)
    assert not failures, f"decoder disagrees with answer keys: {failures[:5]}"


def test_decodes_random_entries():
    """POSITIVE: decoder handles fresh random eval entries."""
    failures = [path.name for path, expected in eval_corpus() if not _decodes_correctly(path, expected)]
    assert not failures, f"failed random eval files: {failures[:5]}"


def test_decodes_edge_entry_counts():
    """POSITIVE: decoder handles tiny, medium, and larger entry counts."""
    targeted = [(p, d) for p, d in eval_corpus() if d["entry_count"] in {1, 2, 3, 100}]
    failures = [path.name for path, expected in targeted if not _decodes_correctly(path, expected)]
    assert not failures, f"failed edge entry counts: {failures[:5]}"


def test_rejects_wrong_magic():
    """POSITIVE: wrong magic is rejected with bad_magic."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "bad.{{FORMAT_EXT}}"
        p.write_bytes(_bad_magic(encode(_make_doc(Rng(EVAL_SEED), 2))))
        assert run_decoder(p) == {"error": "bad_magic"}


def test_rejects_unsupported_version():
    """POSITIVE: unsupported version is rejected with its version value."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "version.{{FORMAT_EXT}}"
        p.write_bytes(_unsupported_version(encode(_make_doc(Rng(EVAL_SEED), 2)), 9))
        assert run_decoder(p) == {"error": "unsupported_version", "version": 9}


def test_rejects_corrupt_trailer():
    """POSITIVE: corrupt trailer is rejected with trailer_crc_mismatch."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "crc.{{FORMAT_EXT}}"
        p.write_bytes(_corrupt_trailer(encode(_make_doc(Rng(EVAL_SEED), 2))))
        assert run_decoder(p) == {"error": "trailer_crc_mismatch"}


def test_magic_check_precedes_crc_check():
    """POSITIVE: bad magic takes precedence over a bad CRC."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "double.{{FORMAT_EXT}}"
        p.write_bytes(_bad_magic(_corrupt_trailer(encode(_make_doc(Rng(EVAL_SEED), 2)))))
        assert run_decoder(p) == {"error": "bad_magic"}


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
        a = Path(tmpd) / "sample_001.{{FORMAT_EXT}}"
        b = Path(tmpd) / "field_999.{{FORMAT_EXT}}"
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


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_output.py <environment-dir>")
    _write_corpus(Path(sys.argv[1]))
