"""Self-contained encoder + graded tests + corpus regenerator for
micro-bytecode-recovery.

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

import json
import os
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

MAGIC = b"MICRO"
VERSION = 1
HEADER_SIZE = 16
TRAILER_SIZE = 4

FLAG_HAS_LABELS = 0x01
FLAG_PACKED = 0x02

OPCODE_NAMES = {0: "NOP", 1: "LOAD", 2: "STORE", 3: "CALL", 4: "RET", 5: "JUMP", 6: "BRANCH"}
OPCODE_CODES = {v: k for k, v in OPCODE_NAMES.items()}

KIND_NAMES = {0: "IMM", 1: "REG", 2: "MEM", 3: "LABEL_REF"}
KIND_CODES = {v: k for k, v in KIND_NAMES.items()}

DECODER = "/app/decode.py"
ENCODER = "/app/encode.py"

SAMPLE_SEED = 20260807
CHALLENGE_SEED = 30217751

EVAL_SEED = 918273649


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


def _zigzag_encode(x: int) -> int:
    x = x & 0xFFFFFFFF
    if x & 0x80000000:
        x -= 0x100000000
    return ((x << 1) ^ (x >> 31)) & 0xFFFFFFFF


def _zigzag_decode(u: int) -> int:
    return (u >> 1) ^ -(u & 1)


def _leb128_encode(u: int) -> bytes:
    out = bytearray()
    while True:
        byte = u & 0x7F
        u >>= 7
        if u == 0:
            out.append(byte)
            return bytes(out)
        out.append(byte | 0x80)


def _leb128_decode(data: bytes, off: int) -> tuple[int, int]:
    result = 0
    shift = 0
    start = off
    while True:
        if off >= len(data):
            raise ValueError("leb128 truncated")
        if off - start > 5:
            raise ValueError("leb128 too long for u32")
        b = data[off]
        off += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result & 0xFFFFFFFF, off
        shift += 7


def _varint_encode_signed(x: int) -> bytes:
    return _leb128_encode(_zigzag_encode(x))


def _varint_decode_signed(data: bytes, off: int) -> tuple[int, int]:
    u, off = _leb128_decode(data, off)
    return _zigzag_decode(u), off


def _lcp_len(a: bytes, b: bytes) -> int:
    limit = min(len(a), len(b), 255)
    i = 0
    while i < limit and a[i] == b[i]:
        i += 1
    return i


def encode(doc: dict) -> bytes:
    flags = 0
    if doc["flags"]["has_labels"]:
        flags |= FLAG_HAS_LABELS
    if doc["flags"]["packed"]:
        flags |= FLAG_PACKED
    instructions = doc["instructions"]
    if doc["instr_count"] != len(instructions):
        raise ValueError(
            f"instr_count {doc['instr_count']} does not match len(instructions) {len(instructions)}"
        )
    base_addr = int(doc["base_addr"]) & 0xFFFFFFFF

    body = bytearray()
    body.extend(MAGIC)
    body.append(VERSION)
    body.append(flags)
    body.extend(struct.pack("<H", len(instructions)))
    body.extend(struct.pack("<I", base_addr))
    body.extend(b"\x00\x00\x00")

    has_labels = bool(flags & FLAG_HAS_LABELS)
    packed = bool(flags & FLAG_PACKED)

    prev_opcode_code: int | None = None
    prev_label = b""

    for i, entry in enumerate(instructions):
        opcode_code = OPCODE_CODES[entry["opcode"]]
        addr_off = int(entry["addr_off"])
        operands = entry["operands"]
        if len(operands) > 4:
            raise ValueError(f"instruction {i} has operand_count {len(operands)} > 4")

        if packed:
            if i > 0 and opcode_code == prev_opcode_code:
                body.append(0x80)
            else:
                body.append(0x00)
                body.append(opcode_code)
            body.extend(_varint_encode_signed(addr_off))
        else:
            body.append(opcode_code)
            body.extend(struct.pack("<i", addr_off))

        body.append(len(operands))

        for op in operands:
            kind_code = KIND_CODES[op["kind"]]
            value = int(op["value"])
            if packed:
                body.append(kind_code)
                body.extend(_varint_encode_signed(value))
            else:
                body.append(kind_code)
                body.extend(struct.pack("<i", value))

        if has_labels:
            label = (entry.get("label") or "").encode("ascii")
            if len(label) > 255:
                raise ValueError(f"instruction {i} label longer than 255 bytes")
            if packed:
                shared = _lcp_len(prev_label, label) if i > 0 else 0
                suffix = label[shared:]
                body.append(shared)
                body.append(len(suffix))
                body.extend(suffix)
                prev_label = label
            else:
                body.append(len(label))
                body.extend(label)

        prev_opcode_code = opcode_code

    trailer = zlib.crc32(bytes(body)) & 0xFFFFFFFF
    body.extend(struct.pack("<I", trailer))
    return bytes(body)


def _reference_decode(data: bytes) -> dict:
    if len(data) < 5 or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != VERSION:
        return {"error": "unsupported_version", "version": (data[5] if len(data) >= 6 else 0)}
    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}
    body, tail = data[:-TRAILER_SIZE], data[-TRAILER_SIZE:]
    (given_crc,) = struct.unpack("<I", tail)
    if zlib.crc32(body) & 0xFFFFFFFF != given_crc:
        return {"error": "trailer_crc_mismatch"}

    flags = data[6]
    instr_count = struct.unpack("<H", data[7:9])[0]
    base_addr = struct.unpack("<I", data[9:13])[0]
    has_labels = bool(flags & FLAG_HAS_LABELS)
    packed = bool(flags & FLAG_PACKED)

    try:
        if packed:
            instructions, off = _ref_body_packed(body, HEADER_SIZE, instr_count, has_labels)
        else:
            instructions, off = _ref_body_unpacked(body, HEADER_SIZE, instr_count, has_labels)
        if off != len(body):
            raise ValueError("trailing bytes")
    except Exception:
        return {"error": "trailer_crc_mismatch"}

    for entry in instructions:
        entry["abs_addr"] = (base_addr + entry["addr_off"]) & 0xFFFFFFFF

    ordered = []
    for entry in instructions:
        ordered.append({
            "opcode": entry["opcode"],
            "addr_off": entry["addr_off"],
            "abs_addr": entry["abs_addr"],
            "operands": entry["operands"],
            "label": entry["label"],
        })

    return {
        "version": VERSION,
        "flags": {"has_labels": has_labels, "packed": packed},
        "instr_count": instr_count,
        "base_addr": base_addr,
        "instructions": ordered,
    }


def _ref_body_unpacked(data: bytes, off: int, count: int, has_labels: bool) -> tuple[list[dict], int]:
    out: list[dict] = []
    for _ in range(count):
        opcode_code = data[off]; off += 1
        if opcode_code not in OPCODE_NAMES:
            raise ValueError("bad opcode")
        (addr_off,) = struct.unpack("<i", data[off:off + 4]); off += 4
        operand_count = data[off]; off += 1
        if operand_count > 4:
            raise ValueError("operand_count > 4")
        operands: list[dict] = []
        for _ in range(operand_count):
            kind_code = data[off]; off += 1
            if kind_code not in KIND_NAMES:
                raise ValueError("bad operand kind")
            (value,) = struct.unpack("<i", data[off:off + 4]); off += 4
            operands.append({"kind": KIND_NAMES[kind_code], "value": value})
        label = None
        if has_labels:
            label_len = data[off]; off += 1
            label = data[off:off + label_len].decode("ascii"); off += label_len
        out.append({
            "opcode": OPCODE_NAMES[opcode_code],
            "addr_off": addr_off,
            "operands": operands,
            "label": label,
        })
    return out, off


def _ref_body_packed(data: bytes, off: int, count: int, has_labels: bool) -> tuple[list[dict], int]:
    out: list[dict] = []
    prev_opcode_code: int | None = None
    prev_label = b""
    for i in range(count):
        control = data[off]; off += 1
        if control == 0x80:
            if i == 0 or prev_opcode_code is None:
                raise ValueError("0x80 control on first instruction")
            opcode_code = prev_opcode_code
        elif control == 0x00:
            opcode_code = data[off]; off += 1
            if opcode_code not in OPCODE_NAMES:
                raise ValueError("bad opcode")
        else:
            raise ValueError("bad control")
        addr_off, off = _varint_decode_signed(data, off)
        operand_count = data[off]; off += 1
        if operand_count > 4:
            raise ValueError("operand_count > 4")
        operands: list[dict] = []
        for _ in range(operand_count):
            kind_code = data[off]; off += 1
            if kind_code not in KIND_NAMES:
                raise ValueError("bad operand kind")
            value, off = _varint_decode_signed(data, off)
            operands.append({"kind": KIND_NAMES[kind_code], "value": value})
        label = None
        if has_labels:
            shared = data[off]; suffix_len = data[off + 1]; off += 2
            if i == 0 and shared != 0:
                raise ValueError("shared>0 first")
            if shared > len(prev_label):
                raise ValueError("shared exceeds prev")
            suffix = data[off:off + suffix_len]; off += suffix_len
            full = prev_label[:shared] + suffix
            label = full.decode("ascii")
            prev_label = full
        out.append({
            "opcode": OPCODE_NAMES[opcode_code],
            "addr_off": addr_off,
            "operands": operands,
            "label": label,
        })
        prev_opcode_code = opcode_code
    return out, off


_LABEL_STEMS = ["loop", "init", "start", "main", "call", "trap", "handler", "err", "ret", "epilog", "prolog", "guard"]
_LABEL_SUFFIXES = ["_a", "_b", "_c", "_d", "_x", "_y", "_z", "_0", "_1", "_2", "_3", "_end", "_next", "_top"]


def _make_label(rng: Rng, prev_label: str | None) -> str:
    r = rng.below(100)
    if prev_label is not None and r < 40:
        return prev_label + rng.pick(_LABEL_SUFFIXES)
    if prev_label is not None and r < 55:
        cut = rng.between(1, max(1, len(prev_label) - 1)) if len(prev_label) > 1 else 0
        return prev_label[:cut] + rng.pick(_LABEL_STEMS) + str(rng.between(0, 99))
    if r < 65:
        return ""
    stem = rng.pick(_LABEL_STEMS)
    tail = str(rng.between(0, 999)) if rng.below(100) < 50 else ""
    return stem + tail


def _make_operand(rng: Rng) -> dict:
    kind = rng.pick(list(KIND_NAMES.values()))
    edge = rng.below(100)
    if edge < 8:
        value = -(1 << 31)
    elif edge < 16:
        value = (1 << 31) - 1
    elif edge < 24:
        value = 0
    else:
        value = rng.between(-(1 << 20), (1 << 20))
    return {"kind": kind, "value": value}


def _make_instruction(rng: Rng, base_addr: int, prev_label: str | None, has_labels: bool, prev_opcode: str | None) -> dict:
    r = rng.below(100)
    if prev_opcode is not None and r < 25:
        opcode = prev_opcode
    else:
        opcode = rng.pick(list(OPCODE_NAMES.values()))
    edge = rng.below(100)
    if edge < 5:
        addr_off = -(1 << 31)
    elif edge < 10:
        addr_off = (1 << 31) - 1
    elif edge < 15:
        addr_off = 0
    else:
        addr_off = rng.between(-(1 << 24), (1 << 24))
    operand_count = rng.between(0, 4)
    operands = [_make_operand(rng) for _ in range(operand_count)]
    label = _make_label(rng, prev_label) if has_labels else None
    abs_addr = (base_addr + addr_off) & 0xFFFFFFFF
    return {
        "opcode": opcode,
        "addr_off": addr_off,
        "abs_addr": abs_addr,
        "operands": operands,
        "label": label,
    }


def _build_doc(rng: Rng, instr_count: int, packed: bool, has_labels: bool, base_addr_override: int | None = None) -> dict:
    if base_addr_override is not None:
        base_addr = base_addr_override & 0xFFFFFFFF
    else:
        base_addr = rng.between(0x1000, 0xFFFF_0000)
    instructions: list[dict] = []
    prev_label: str | None = None
    prev_opcode: str | None = None
    for _ in range(instr_count):
        entry = _make_instruction(rng, base_addr, prev_label, has_labels, prev_opcode)
        instructions.append(entry)
        prev_label = entry["label"] if has_labels else None
        prev_opcode = entry["opcode"]
    return {
        "version": VERSION,
        "flags": {"has_labels": has_labels, "packed": packed},
        "instr_count": instr_count,
        "base_addr": base_addr,
        "instructions": instructions,
    }


SAMPLE_SPECS: list[tuple[int, bool, bool]] = [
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

CHALLENGE_SPECS: list[tuple[int, bool, bool]] = [
    (50, False, True),
    (64, True, True),
    (100, True, False),
    (128, True, True),
    (200, False, True),
    (256, True, False),
    (512, True, True),
]

EVAL_SPECS: list[tuple[int, bool, bool]] = [
    (1, True, True),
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
    (255, True, True),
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
    return [
        _build_doc(Rng(seed + i * 0x1000193), n, packed, labels)
        for i, (n, packed, labels) in enumerate(specs)
    ]


def _corrupt_payload(blob: bytes, rng: Rng) -> bytes:
    b = bytearray(blob)
    idx = HEADER_SIZE + rng.below(len(b) - HEADER_SIZE - TRAILER_SIZE)
    b[idx] ^= 1 << rng.below(8)
    return bytes(b)


def _break_magic(blob: bytes, replacement: bytes = b"MICRX") -> bytes:
    if len(replacement) != 5:
        raise ValueError("replacement magic must be 5 bytes")
    return replacement + blob[5:]


def _bump_version(blob: bytes, new_version: int = 2) -> bytes:
    b = bytearray(blob)
    b[5] = new_version
    return bytes(b)


def _dump_doc(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=False) + "\n"


def _write_corpus(out_root: Path) -> None:
    data = out_root / "data"
    data.mkdir(parents=True, exist_ok=True)
    for pattern in ("sample_*.mbin", "sample_*.json", "field_*.mbin"):
        for stale in data.glob(pattern):
            stale.unlink()

    for i, doc in enumerate(build_corpus(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        (data / f"{stem}.mbin").write_bytes(encode(doc))
        (data / f"{stem}.json").write_text(_dump_doc(doc))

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
        (data / f"field_{i:03d}.mbin").write_bytes(blob)

    print(
        f"[micro-bytecode-recovery] wrote {len(SAMPLE_SPECS)} labelled "
        f"and {len(blobs)} challenge captures to {data}"
    )


def sample_corpus() -> list[tuple[str, Path, dict]]:
    out: list[tuple[str, Path, dict]] = []
    for i, doc in enumerate(build_corpus(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        out.append((stem, Path("/app/data") / f"{stem}.mbin", doc))
    return out


def eval_corpus() -> list[tuple[str, Path, dict]]:
    tmp = Path(tempfile.gettempdir()) / "micro_eval_corpus"
    tmp.mkdir(parents=True, exist_ok=True)
    out: list[tuple[str, Path, dict]] = []
    for i, doc in enumerate(build_corpus(EVAL_SEED, EVAL_SPECS), start=1):
        stem = f"eval_{i:03d}"
        path = tmp / f"{stem}.mbin"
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
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _decodes_correctly(path: Path, expected: dict) -> bool:
    try:
        return _docs_equal(run_decoder(path), expected)
    except AssertionError:
        return False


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
    """POSITIVE: decoder stdout parses as exactly one JSON object with required keys."""
    _, path, _ = sample_corpus()[0]
    doc = run_decoder(path)
    assert isinstance(doc, dict), f"expected a JSON object, got {type(doc).__name__}"
    for key in ("version", "flags", "instr_count", "base_addr", "instructions"):
        assert key in doc, f"decoded doc missing key {key!r}"


def test_reproduces_the_supplied_answer_keys():
    """POSITIVE: every labelled sample decodes byte-for-byte per its .json."""
    failures: list[str] = []
    for stem, path, doc in sample_corpus():
        if not _decodes_correctly(path, doc):
            failures.append(stem)
    assert not failures, f"decoder disagrees with the answer key on {failures[:5]}"


def test_decodes_unpacked_no_labels():
    """POSITIVE: HAS_LABELS clear, PACKED clear."""
    ok = 0
    for _, path, doc in eval_corpus():
        if not doc["flags"]["packed"] and not doc["flags"]["has_labels"]:
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no eval captures matched the shape"


def test_decodes_unpacked_with_labels():
    """POSITIVE: HAS_LABELS set, PACKED clear."""
    ok = 0
    for _, path, doc in eval_corpus():
        if not doc["flags"]["packed"] and doc["flags"]["has_labels"]:
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no eval captures matched the shape"


def test_decodes_packed_no_labels():
    """POSITIVE: PACKED set, HAS_LABELS clear. Requires reverse-engineered §4."""
    ok = 0
    for _, path, doc in eval_corpus():
        if doc["flags"]["packed"] and not doc["flags"]["has_labels"]:
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no eval captures matched the shape"


def test_decodes_packed_with_labels():
    """POSITIVE: PACKED set, HAS_LABELS set. Requires reverse-engineered §4 including LCP labels."""
    ok = 0
    for _, path, doc in eval_corpus():
        if doc["flags"]["packed"] and doc["flags"]["has_labels"]:
            if not _decodes_correctly(path, doc):
                raise AssertionError(f"failed on {path.name}")
            ok += 1
    assert ok > 0, "no eval captures matched the shape"


def test_decodes_edge_instr_counts():
    """POSITIVE: instr_count in {1, 2, 3, 64, 65, 128, 255, 256, 1024, 2000}."""
    targets = {1, 2, 3, 64, 65, 128, 255, 256, 1024, 2000}
    hits = [(stem, path, doc) for stem, path, doc in eval_corpus() if doc["instr_count"] in targets]
    assert hits, "no eval captures matched the shape"
    failures = [stem for stem, path, doc in hits if not _decodes_correctly(path, doc)]
    assert not failures, f"failed on edge instr counts: {failures[:5]}"


def test_abs_addr_wraps_around_u32():
    """POSITIVE: abs_addr is (base_addr + addr_off) mod 2**32. Fires when a decoder emits a Python-int sum."""
    with tempfile.TemporaryDirectory() as tmpd:
        wrap_addr = 0xFFFFFFFF - 1000
        doc = _build_doc(Rng(EVAL_SEED ^ 0xBEEF), 8, packed=False, has_labels=False, base_addr_override=wrap_addr)
        for i, entry in enumerate(doc["instructions"]):
            entry["addr_off"] = 2000 * (i + 1)
            entry["abs_addr"] = (wrap_addr + entry["addr_off"]) & 0xFFFFFFFF
        p = Path(tmpd) / "wrap.mbin"
        p.write_bytes(encode(doc))
        assert _decodes_correctly(p, doc), "decoder did not produce u32-wrapped abs_addr on labelled unpacked wrap capture"

        doc2 = _build_doc(Rng(EVAL_SEED ^ 0xC0FE), 6, packed=True, has_labels=True, base_addr_override=wrap_addr)
        for i, entry in enumerate(doc2["instructions"]):
            entry["addr_off"] = 3000 * (i + 1)
            entry["abs_addr"] = (wrap_addr + entry["addr_off"]) & 0xFFFFFFFF
        p2 = Path(tmpd) / "wrap_packed.mbin"
        p2.write_bytes(encode(doc2))
        assert _decodes_correctly(p2, doc2), "decoder did not produce u32-wrapped abs_addr on packed wrap capture"


def test_rejects_wrong_magic():
    """POSITIVE: bad-magic file is rejected with {'error': 'bad_magic'}."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "bad_magic.mbin"
        p.write_bytes(_break_magic(encode(build_corpus(EVAL_SEED, EVAL_SPECS[:1])[0])))
        assert run_decoder(p) == {"error": "bad_magic"}


def test_rejects_unsupported_version():
    """POSITIVE: version-bumped file is rejected with the version keyed."""
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "wrong_version.mbin"
        p.write_bytes(_bump_version(encode(build_corpus(EVAL_SEED, EVAL_SPECS[:1])[0]), new_version=2))
        assert run_decoder(p) == {"error": "unsupported_version", "version": 2}


def test_rejects_corrupt_trailer():
    """POSITIVE: bit-flipped payload is rejected with the CRC error."""
    rng = Rng(EVAL_SEED ^ 0xC0DE)
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "corrupt.mbin"
        original = encode(build_corpus(EVAL_SEED, EVAL_SPECS[:1])[0])
        p.write_bytes(_corrupt_payload(original, rng))
        assert run_decoder(p) == {"error": "trailer_crc_mismatch"}


def test_rejects_invalid_opcode_as_crc_mismatch():
    """POSITIVE: an out-of-range opcode byte surfaces as trailer_crc_mismatch (§5)."""
    with tempfile.TemporaryDirectory() as tmpd:
        doc = _build_doc(Rng(EVAL_SEED ^ 0xDEAD), 3, packed=False, has_labels=False)
        blob = bytearray(encode(doc))
        blob[HEADER_SIZE] = 42
        crc = zlib.crc32(bytes(blob[:-TRAILER_SIZE])) & 0xFFFFFFFF
        blob[-TRAILER_SIZE:] = struct.pack("<I", crc)
        p = Path(tmpd) / "invalid_opcode.mbin"
        p.write_bytes(bytes(blob))
        assert run_decoder(p) == {"error": "trailer_crc_mismatch"}


def test_magic_check_precedes_crc_check():
    """POSITIVE: a doubly damaged file (bad magic AND bad CRC) reports bad_magic."""
    rng = Rng(EVAL_SEED ^ 0xFEED)
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "double_broken.mbin"
        original = encode(build_corpus(EVAL_SEED, EVAL_SPECS[:1])[0])
        p.write_bytes(_break_magic(_corrupt_payload(original, rng)))
        assert run_decoder(p) == {"error": "bad_magic"}


def test_encoder_reproduces_labelled_samples():
    """POSITIVE: agent's encoder byte-for-byte reproduces every labelled sample."""
    with tempfile.TemporaryDirectory() as tmpd:
        rebuild = Path(tmpd) / "rebuilt.mbin"
        failures: list[str] = []
        for stem, path, doc in sample_corpus():
            run_encoder(doc, rebuild)
            if rebuild.read_bytes() != path.read_bytes():
                failures.append(stem)
        assert not failures, f"encoder produced non-matching bytes on {failures[:5]}"


def test_encoder_reproduces_eval_corpus():
    """POSITIVE: encoder round-trips every eval capture. Requires PACKED encode (varint + LCP + control byte)."""
    with tempfile.TemporaryDirectory() as tmpd:
        rebuild = Path(tmpd) / "rebuilt.mbin"
        failures: list[str] = []
        for stem, path, doc in eval_corpus():
            run_encoder(doc, rebuild)
            if rebuild.read_bytes() != path.read_bytes():
                failures.append(stem)
        assert not failures, f"encoder produced non-matching bytes on {failures[:5]}"


def test_round_trip_agent_pipeline():
    """POSITIVE: decode(encode(decode(x))) == decode(x) for every eval capture."""
    with tempfile.TemporaryDirectory() as tmpd:
        rebuild = Path(tmpd) / "rebuilt.mbin"
        for stem, path, _ in eval_corpus():
            first = run_decoder(path)
            if "error" in first:
                continue
            run_encoder(first, rebuild)
            second = run_decoder(rebuild)
            assert _docs_equal(first, second), f"round trip diverged on {stem}"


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
        with tempfile.TemporaryDirectory(prefix="micro-name-") as tmp:
            labelled = Path(tmp) / "sample_001.mbin"
            unlabelled = Path(tmp) / "field_001.mbin"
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


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_output.py <environment-dir>")
    _write_corpus(Path(sys.argv[1]))
