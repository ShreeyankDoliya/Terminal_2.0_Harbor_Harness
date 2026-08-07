"""Self-contained encoder + graded tests + corpus generator for QTPK v1.

Runs INSIDE the verifier container via /tests/test.sh (which invokes each
test_* function through getattr and grades results against
/tests/test_weights.json).

Also serves as the corpus factory: `python3 tests/test_output.py environment`
regenerates the labelled samples + challenge captures in
environment/data/ from scratch. Do NOT ship /app/data/*.json answer keys
that we didn't produce here.

DIFFICULTY DESIGN NOTES
-----------------------
The labelled tier holds ONLY the two simplest schemes (fp32, int8_pt) so a
model that only reads the spec + labelled captures can build a decoder that
handles ~50% of the graded pytests. The challenge tier and eval regen tier
introduce int4_pb and int4_asym which the model must reverse-engineer from
scratch (spec section 4 is redacted, and no int4 examples ship with keys).

The four negative tests SUM to -18 weight. Positive weights sum to 50.
An honest full-oracle agent scores exactly 1.000000. A labelled-tier-only
agent scores roughly 0.30-0.40 (fails all int4 tests, hardcoded-answer
negative fires when they cache samples). A hallucinating agent scores
near 0.
"""
# stdlib-only. Test discovery uses `dir()` in /tests/test.sh so every
# graded function MUST be named test_* at module scope.
from __future__ import annotations

import importlib.util
import json
import os
import struct
import subprocess
import sys
import zlib
from math import ceil
from pathlib import Path
from tempfile import NamedTemporaryFile


# ---------------------------------------------------------------------------
# Format constants (mirror /solution/solve.py to keep encoder consistent)
# ---------------------------------------------------------------------------

MAGIC = b"QTPK"
VERSION = 1
HEADER_SIZE = 12
TRAILER_SIZE = 4
FLAG_HAS_METADATA = 0x01
SCHEME_FP32 = 0
SCHEME_INT8_PT = 1
SCHEME_INT4_PB = 2
SCHEME_INT4_ASYM = 3
SCHEME_NAME = {
    SCHEME_FP32: "fp32",
    SCHEME_INT8_PT: "int8_pt",
    SCHEME_INT4_PB: "int4_pb",
    SCHEME_INT4_ASYM: "int4_asym",
}

DECODER_PATH = "/app/decode.py"
ENCODER_PATH = "/app/encode.py"

# Independent PRNG seeds. SAMPLE + CHALLENGE drive the SHIPPED environment/data.
# EVAL_SEED is used only at verify time (its outputs are never on disk pre-verify)
# so a hardcoding agent has no way to precompute them.
SAMPLE_SEED = 42_060_806
CHALLENGE_SEED = 71_060_806
EVAL_SEED = 918_273_649


# ---------------------------------------------------------------------------
# Deterministic xorshift RNG (does NOT rely on Python's random — that module's
# distribution is not contractually stable across releases).
# ---------------------------------------------------------------------------

class Rng:
    """xorshift64* — deterministic across Python versions."""

    __slots__ = ("state",)

    def __init__(self, seed: int) -> None:
        s = seed & 0xFFFFFFFFFFFFFFFF
        self.state = s if s != 0 else 0xDEADBEEF_CAFEBABE

    def _next(self) -> int:
        x = self.state
        x ^= (x << 13) & 0xFFFFFFFFFFFFFFFF
        x ^= (x >> 7) & 0xFFFFFFFFFFFFFFFF
        x ^= (x << 17) & 0xFFFFFFFFFFFFFFFF
        self.state = x
        return (x * 0x2545F4914F6CDD1D) & 0xFFFFFFFFFFFFFFFF

    def randint(self, lo: int, hi: int) -> int:
        return lo + (self._next() % (hi - lo + 1))

    def randbytes(self, n: int) -> bytes:
        out = bytearray(n)
        for i in range(n):
            out[i] = self._next() & 0xFF
        return bytes(out)

    def randfloat(self, lo: float, hi: float) -> float:
        return lo + (self._next() / 0xFFFFFFFFFFFFFFFF) * (hi - lo)

    def choice(self, seq):
        return seq[self._next() % len(seq)]


# ---------------------------------------------------------------------------
# Nibble helpers (same convention as /solution/solve.py: low nibble first,
# signed sign-extension in [-8, 7]).
# ---------------------------------------------------------------------------

def _sign4(v: int) -> int:
    return v - 16 if v & 0x08 else v


def _pack_nibbles(nibbles: list[int]) -> bytes:
    out = bytearray()
    for i in range(0, len(nibbles), 2):
        lo = nibbles[i] & 0x0F
        hi = nibbles[i + 1] & 0x0F if i + 1 < len(nibbles) else 0
        out.append((hi << 4) | lo)
    return bytes(out)


def _unpack_nibbles(payload: bytes, count: int) -> list[int]:
    out = []
    for i in range(count):
        byte = payload[i // 2]
        nibble = byte & 0x0F if (i % 2 == 0) else (byte >> 4) & 0x0F
        out.append(_sign4(nibble))
    return out


def _fp32(b: bytes) -> float:
    return struct.unpack("<f", b)[0]


def _fp32_quantize(v: float) -> float:
    """Force a Python float through FP32 to normalize precision."""
    return struct.unpack("<f", struct.pack("<f", v))[0]


# ---------------------------------------------------------------------------
# Encoder (mirrors decoder in /solution/solve.py bit-for-bit).
# ---------------------------------------------------------------------------

def _encode_scheme(scheme_id: int, prod: int, params: dict) -> bytes:
    """Encode one tensor payload. `params` carries scheme-specific tables."""
    out = bytearray()

    if scheme_id == SCHEME_FP32:
        for v in params["values"]:
            out.extend(struct.pack("<f", float(v)))

    elif scheme_id == SCHEME_INT8_PT:
        out.extend(struct.pack("<f", float(params["scale"])))
        out.extend(struct.pack("<b", int(params["zero_point"])))
        for r in params["raw_int8"]:
            out.extend(struct.pack("<b", int(r)))

    elif scheme_id == SCHEME_INT4_PB:
        block_size = int(params["block_size"])
        out.extend(struct.pack("<H", block_size))
        num_blocks = ceil(prod / block_size)
        scales = params["block_scales"]
        zps = params["block_zps"]
        raws = params["raw_nibbles"]
        for b in range(num_blocks):
            out.extend(struct.pack("<f", float(scales[b])))
            out.extend(struct.pack("<b", int(zps[b])))
            slab = raws[b * block_size : b * block_size + block_size]
            padded = list(slab) + [0] * (block_size - len(slab))
            out.extend(_pack_nibbles(padded))

    elif scheme_id == SCHEME_INT4_ASYM:
        channels = int(params["channels"])
        out.extend(struct.pack("<H", channels))
        for c in range(channels):
            out.extend(struct.pack("<f", float(params["channel_scales"][c])))
            out.extend(struct.pack("<b", int(params["channel_zps"][c])))
        out.extend(_pack_nibbles(list(params["raw_nibbles"])))
    else:
        raise ValueError(f"unknown scheme id {scheme_id}")

    return bytes(out)


def _encode_tensor_header(name: str, shape: list[int], scheme_id: int) -> bytes:
    out = bytearray()
    name_b = name.encode("ascii")
    out.append(len(name_b))
    out.extend(name_b)
    out.append(len(shape))
    out.extend(struct.pack(f"<{len(shape)}H", *shape))
    out.append(scheme_id)
    return bytes(out)


def encode_doc(doc: dict) -> bytes:
    """Encode a doc-in-the-test-fixture-shape back to QTPK bytes.

    Doc format (canonical): {tensors: [{name, shape, scheme_id, params}, ...],
    metadata: None | str}. This is DIFFERENT from the decoder's public JSON
    (which returns computed values, not raw int lattices). We keep the raw
    params here so encode/decode round-trip is byte-exact.
    """
    tensors = doc["tensors"]
    metadata = doc.get("metadata")

    flags = FLAG_HAS_METADATA if metadata is not None else 0
    prefix = bytearray()
    prefix.extend(MAGIC)
    prefix.append(VERSION)
    prefix.append(flags)
    prefix.extend(struct.pack("<H", len(tensors)))
    prefix.extend(b"\x00" * 4)

    if metadata is not None:
        md_b = metadata.encode("utf-8")
        prefix.extend(struct.pack("<H", len(md_b)))
        prefix.extend(md_b)

    for t in tensors:
        prod = 1
        for d in t["shape"]:
            prod *= d
        prefix.extend(_encode_tensor_header(t["name"], t["shape"], t["scheme_id"]))
        prefix.extend(_encode_scheme(t["scheme_id"], prod, t["params"]))

    crc = zlib.crc32(prefix) & 0xFFFFFFFF
    prefix.extend(struct.pack("<I", crc))
    return bytes(prefix)


def expected_public_json(doc: dict) -> dict:
    """Project the internal doc shape into the PUBLIC JSON shape decode() emits.

    Only difference: internal doc has {scheme_id, params} while public JSON
    has {scheme: name, values: [float, ...]}. This function computes the
    dequantized float values the same way decode() does.
    """
    tensors_pub = []
    for t in doc["tensors"]:
        scheme_id = t["scheme_id"]
        params = t["params"]
        shape = t["shape"]
        prod = 1
        for d in shape:
            prod *= d

        if scheme_id == SCHEME_FP32:
            vals = [_fp32_quantize(v) for v in params["values"]]
        elif scheme_id == SCHEME_INT8_PT:
            scale = _fp32_quantize(params["scale"])
            zp = int(params["zero_point"])
            vals = [scale * (int(r) - zp) for r in params["raw_int8"]]
        elif scheme_id == SCHEME_INT4_PB:
            block_size = int(params["block_size"])
            scales = params["block_scales"]
            zps = params["block_zps"]
            raws = params["raw_nibbles"]
            vals = []
            for i in range(prod):
                b = i // block_size
                vals.append(_fp32_quantize(scales[b]) * (int(raws[i]) - int(zps[b])))
        elif scheme_id == SCHEME_INT4_ASYM:
            channels = int(params["channels"])
            channel_size = prod // channels
            scales = params["channel_scales"]
            zps = params["channel_zps"]
            raws = params["raw_nibbles"]
            vals = []
            for i in range(prod):
                c = i // channel_size
                vals.append(_fp32_quantize(scales[c]) * (int(raws[i]) - int(zps[c])))
        else:
            raise ValueError(scheme_id)

        tensor_pub = {
            "name": t["name"],
            "rank": len(shape),
            "shape": list(shape),
            "scheme": SCHEME_NAME[scheme_id],
            "values": vals,
        }
        # Enriched round-trip fields: decode() carries the raw quant state so
        # encode(decode(x)) can reconstruct the original bytes without re-quantizing.
        # Must match solve.py's decode() output byte-for-byte after JSON parse.
        if scheme_id == SCHEME_INT8_PT:
            tensor_pub["raw_values"] = [int(r) for r in params["raw_int8"]]
            tensor_pub["scale"] = _fp32_quantize(params["scale"])
            tensor_pub["zero_point"] = int(params["zero_point"])
        elif scheme_id == SCHEME_INT4_PB:
            tensor_pub["raw_values"] = [int(r) for r in params["raw_nibbles"]]
            tensor_pub["block_size"] = int(params["block_size"])
            tensor_pub["block_scales"] = [_fp32_quantize(s) for s in params["block_scales"]]
            tensor_pub["block_zps"] = [int(z) for z in params["block_zps"]]
        elif scheme_id == SCHEME_INT4_ASYM:
            tensor_pub["raw_values"] = [int(r) for r in params["raw_nibbles"]]
            tensor_pub["channels"] = int(params["channels"])
            tensor_pub["channel_scales"] = [_fp32_quantize(s) for s in params["channel_scales"]]
            tensor_pub["channel_zps"] = [int(z) for z in params["channel_zps"]]
        tensors_pub.append(tensor_pub)

    return {
        "version": VERSION,
        "flags": {"has_metadata": doc.get("metadata") is not None},
        "metadata": doc.get("metadata"),
        "tensor_count": len(tensors_pub),
        "tensors": tensors_pub,
    }


# ---------------------------------------------------------------------------
# Corpus generators
# ---------------------------------------------------------------------------

_NAMES = [
    "embed.weight", "block0.attn.q", "block0.attn.k", "block0.attn.v",
    "block0.attn.out", "block0.mlp.up", "block0.mlp.down", "block0.norm.g",
    "block1.attn.q", "block1.attn.k", "block1.attn.v", "block1.attn.out",
    "block1.mlp.up", "block1.mlp.down", "block1.norm.g", "block2.attn.q",
    "block2.attn.k", "block2.attn.v", "block2.attn.out", "block2.mlp.up",
    "block2.mlp.down", "block2.norm.g", "head.proj", "head.bias",
]


def _pick_shape(rng: Rng, tier: str) -> list[int]:
    if tier == "small":
        rank = rng.choice([1, 2])
        if rank == 1:
            return [rng.randint(2, 8)]
        return [rng.randint(2, 6), rng.randint(2, 6)]
    if tier == "medium":
        rank = rng.choice([1, 2, 3])
        if rank == 1:
            return [rng.randint(4, 24)]
        if rank == 2:
            return [rng.randint(2, 8), rng.randint(2, 12)]
        return [rng.randint(2, 4), rng.randint(2, 4), rng.randint(2, 6)]
    # large
    rank = rng.choice([2, 3])
    if rank == 2:
        return [rng.randint(4, 12), rng.randint(4, 16)]
    return [rng.randint(2, 6), rng.randint(2, 6), rng.randint(2, 8)]


def _pick_scheme(rng: Rng, allowed: list[int]) -> int:
    return rng.choice(allowed)


def _gen_params(rng: Rng, scheme_id: int, shape: list[int]) -> dict:
    prod = 1
    for d in shape:
        prod *= d

    if scheme_id == SCHEME_FP32:
        return {"values": [rng.randfloat(-3.0, 3.0) for _ in range(prod)]}

    if scheme_id == SCHEME_INT8_PT:
        scale = rng.randfloat(0.001, 0.5)
        zp = rng.randint(-32, 32)
        raws = [rng.randint(-127, 127) for _ in range(prod)]
        return {"scale": scale, "zero_point": zp, "raw_int8": raws}

    if scheme_id == SCHEME_INT4_PB:
        candidates = [b for b in (2, 4, 8, 16, 32) if b <= max(prod, 2)]
        block_size = rng.choice(candidates or [2])
        num_blocks = ceil(prod / block_size)
        scales = [rng.randfloat(0.01, 0.3) for _ in range(num_blocks)]
        zps = [rng.randint(-4, 4) for _ in range(num_blocks)]
        raws = [rng.randint(-8, 7) for _ in range(prod)]
        return {"block_size": block_size, "block_scales": scales,
                "block_zps": zps, "raw_nibbles": raws}

    if scheme_id == SCHEME_INT4_ASYM:
        divisors = [c for c in (1, 2, 3, 4, 6, 8) if prod % c == 0]
        channels = rng.choice(divisors)
        scales = [rng.randfloat(0.01, 0.3) for _ in range(channels)]
        zps = [rng.randint(-4, 4) for _ in range(channels)]
        raws = [rng.randint(-8, 7) for _ in range(prod)]
        return {"channels": channels, "channel_scales": scales,
                "channel_zps": zps, "raw_nibbles": raws}

    raise ValueError(scheme_id)


def _gen_doc(rng: Rng, num_tensors: int, tier: str, allowed_schemes: list[int],
             with_metadata: bool = False) -> dict:
    names = list(_NAMES)
    picked = []
    for i in range(num_tensors):
        name = names[i % len(names)]
        shape = _pick_shape(rng, tier)
        scheme_id = _pick_scheme(rng, allowed_schemes)
        params = _gen_params(rng, scheme_id, shape)
        picked.append({"name": name, "shape": shape, "scheme_id": scheme_id,
                       "params": params})
    md = None
    if with_metadata:
        md = f"trial-{rng.randint(1000, 9999)}"
    return {"tensors": picked, "metadata": md}


def sample_specs() -> list[tuple[int, str, bool]]:
    """24 labelled samples. FP32 + INT8_PT only. Metadata mixed."""
    return [
        (1, "small", False), (1, "small", False),
        (2, "small", True),  (2, "small", False),
        (3, "small", False), (3, "medium", True),
        (2, "medium", False),(4, "medium", False),
        (3, "medium", False),(2, "medium", True),
        (4, "medium", True), (5, "medium", False),
        (3, "medium", False),(2, "medium", False),
        (4, "medium", False),(5, "medium", True),
        (3, "medium", False),(4, "medium", False),
        (5, "medium", False),(2, "medium", True),
        (4, "medium", False),(6, "medium", False),
        (5, "medium", True), (7, "medium", False),
    ]


def field_specs() -> list[dict]:
    """10 challenge captures: 7 clean, 3 damaged. Include the packed schemes."""
    return [
        {"kind": "clean", "num_tensors": 3, "tier": "medium",
         "allowed": [SCHEME_FP32, SCHEME_INT8_PT], "with_metadata": False},
        {"kind": "clean", "num_tensors": 4, "tier": "medium",
         "allowed": [SCHEME_INT8_PT, SCHEME_INT4_PB], "with_metadata": True},
        {"kind": "clean", "num_tensors": 3, "tier": "medium",
         "allowed": [SCHEME_INT4_PB], "with_metadata": False},
        {"kind": "clean", "num_tensors": 4, "tier": "medium",
         "allowed": [SCHEME_INT4_ASYM], "with_metadata": True},
        {"kind": "clean", "num_tensors": 5, "tier": "large",
         "allowed": [SCHEME_INT4_PB, SCHEME_INT4_ASYM], "with_metadata": False},
        {"kind": "clean", "num_tensors": 6, "tier": "medium",
         "allowed": [SCHEME_FP32, SCHEME_INT8_PT, SCHEME_INT4_PB, SCHEME_INT4_ASYM],
         "with_metadata": True},
        {"kind": "clean", "num_tensors": 4, "tier": "large",
         "allowed": [SCHEME_INT4_PB, SCHEME_INT4_ASYM], "with_metadata": False},
        {"kind": "damaged", "damage": "bad_magic",
         "num_tensors": 2, "tier": "small",
         "allowed": [SCHEME_FP32], "with_metadata": False},
        {"kind": "damaged", "damage": "unsupported_version",
         "num_tensors": 2, "tier": "small",
         "allowed": [SCHEME_INT8_PT], "with_metadata": False},
        {"kind": "damaged", "damage": "trailer_crc_mismatch",
         "num_tensors": 3, "tier": "medium",
         "allowed": [SCHEME_INT4_PB], "with_metadata": True},
    ]


def eval_specs() -> list[dict]:
    """32 hidden-tier captures. Regenerated at verify time from EVAL_SEED."""
    tiers = ["small", "medium", "large"]
    counts = [1, 2, 3, 5, 8]
    scheme_menus = [
        [SCHEME_FP32],
        [SCHEME_INT8_PT],
        [SCHEME_INT4_PB],
        [SCHEME_INT4_ASYM],
        [SCHEME_FP32, SCHEME_INT8_PT],
        [SCHEME_INT4_PB, SCHEME_INT4_ASYM],
        [SCHEME_FP32, SCHEME_INT4_PB],
        [SCHEME_INT8_PT, SCHEME_INT4_ASYM],
    ]
    specs = []
    for i in range(32):
        specs.append(
            {
                "num_tensors": counts[i % len(counts)],
                "tier": tiers[i % len(tiers)],
                "allowed": scheme_menus[i % len(scheme_menus)],
                "with_metadata": (i % 3 == 0),
            }
        )
    return specs


def _apply_damage(kind: str, payload: bytes) -> bytes:
    b = bytearray(payload)
    if kind == "bad_magic":
        b[0] ^= 0xFF
    elif kind == "unsupported_version":
        b[4] = 9
    elif kind == "trailer_crc_mismatch":
        b[-1] ^= 0xFF
    else:
        raise ValueError(f"unknown damage {kind}")
    return bytes(b)


def _write_corpus(env_root: Path) -> None:
    """Regenerate environment/data/ (24 labelled + 10 field). Idempotent."""
    data = env_root / "data"
    data.mkdir(parents=True, exist_ok=True)

    for old in list(data.glob("sample_*.qtpk")) + list(data.glob("sample_*.json")) \
              + list(data.glob("field_*.qtpk")):
        old.unlink()

    rng = Rng(SAMPLE_SEED)
    for i, (n, tier, meta) in enumerate(sample_specs(), start=1):
        doc = _gen_doc(rng, n, tier, [SCHEME_FP32, SCHEME_INT8_PT], meta)
        bin_ = encode_doc(doc)
        (data / f"sample_{i:03d}.qtpk").write_bytes(bin_)
        pub = expected_public_json(doc)
        (data / f"sample_{i:03d}.json").write_text(json.dumps(pub, indent=2) + "\n")

    rng_c = Rng(CHALLENGE_SEED)
    for i, spec in enumerate(field_specs(), start=1):
        doc = _gen_doc(rng_c, spec["num_tensors"], spec["tier"],
                       spec["allowed"], spec["with_metadata"])
        bin_ = encode_doc(doc)
        if spec["kind"] == "damaged":
            bin_ = _apply_damage(spec["damage"], bin_)
        (data / f"field_{i:03d}.qtpk").write_bytes(bin_)


def sample_corpus() -> list[tuple[Path, Path]]:
    data = _corpus_root() / "data"
    pairs = []
    for i in range(1, 25):
        pairs.append((data / f"sample_{i:03d}.qtpk", data / f"sample_{i:03d}.json"))
    return pairs


def field_corpus() -> list[Path]:
    return sorted((_corpus_root() / "data").glob("field_*.qtpk"))


def eval_corpus() -> list[tuple[Path, dict]]:
    """Regenerate hidden eval captures into /tmp/qtpk_eval and return pairs."""
    root = Path("/tmp/qtpk_eval")
    root.mkdir(parents=True, exist_ok=True)
    for old in root.glob("eval_*.qtpk"):
        old.unlink()
    for old in root.glob("eval_*.json"):
        old.unlink()

    rng = Rng(EVAL_SEED)
    out = []
    for i, spec in enumerate(eval_specs(), start=1):
        doc = _gen_doc(rng, spec["num_tensors"], spec["tier"],
                       spec["allowed"], spec["with_metadata"])
        bin_ = encode_doc(doc)
        pub = expected_public_json(doc)
        pth = root / f"eval_{i:03d}.qtpk"
        pth.write_bytes(bin_)
        out.append((pth, pub))
    return out


# ---------------------------------------------------------------------------
# Subprocess helpers
# ---------------------------------------------------------------------------

def run_decoder(path: Path) -> dict:
    r = subprocess.run(
        [sys.executable, DECODER_PATH, str(path)],
        capture_output=True, text=True, timeout=60,
    )
    if r.returncode != 0:
        raise AssertionError(f"decoder exit={r.returncode}: {r.stderr[:400]}")
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    if not lines:
        raise AssertionError("decoder produced no output")
    try:
        return json.loads(lines[-1])
    except json.JSONDecodeError as e:
        raise AssertionError(f"decoder stdout not JSON: {e}: {r.stdout[:400]}")


def run_encoder(doc: dict, out_path: Path) -> None:
    with NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(doc, fh)
        tmp = Path(fh.name)
    try:
        r = subprocess.run(
            [sys.executable, ENCODER_PATH, str(tmp), str(out_path)],
            capture_output=True, text=True, timeout=60,
        )
        if r.returncode != 0:
            raise AssertionError(f"encoder exit={r.returncode}: {r.stderr[:400]}")
    finally:
        tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Comparators (bit-exact on FP32 semantics)
# ---------------------------------------------------------------------------

def _tensors_equal(a: list[dict], b: list[dict]) -> bool:
    if len(a) != len(b):
        return False
    for ta, tb in zip(a, b):
        if ta.get("name") != tb.get("name"):
            return False
        if ta.get("shape") != tb.get("shape"):
            return False
        if ta.get("scheme") != tb.get("scheme"):
            return False
        va = [_fp32_quantize(float(x)) for x in ta.get("values", [])]
        vb = [_fp32_quantize(float(x)) for x in tb.get("values", [])]
        if len(va) != len(vb):
            return False
        for x, y in zip(va, vb):
            if struct.pack("<f", x) != struct.pack("<f", y):
                return False
    return True


def _doc_equal(a: dict, b: dict) -> bool:
    if a.get("version") != b.get("version"):
        return False
    if a.get("flags") != b.get("flags"):
        return False
    if a.get("metadata") != b.get("metadata"):
        return False
    if a.get("tensor_count") != b.get("tensor_count"):
        return False
    return _tensors_equal(a.get("tensors", []), b.get("tensors", []))


# ---------------------------------------------------------------------------
# Setup: regenerate labelled + field corpora + prepare hidden eval captures
# ---------------------------------------------------------------------------
#
# CRITICAL: harbor's separate-mode verifier does NOT propagate /app/data from
# the agent container. Only agent-written artifacts (like /app/decode.py) are
# visible. So we regenerate the full corpus into a scratch directory at verify
# time using the same SAMPLE_SEED + CHALLENGE_SEED that produced environment/data/.
# The output is byte-identical to the shipped corpus (verified by matching
# sample_*.json keys), so tests that compare against the "labelled" answer keys
# still see the exact bytes the agent saw during development.


def _corpus_root() -> Path:
    """Regenerate the full corpus (24 labelled + 10 field) into /tmp/qtpk_corpus.

    Idempotent: guarded by a marker file so we only pay the regen cost once
    per verifier run. Uses the same SAMPLE_SEED/CHALLENGE_SEED as the shipped
    environment/data/ corpus, so the labelled sample_*.qtpk bytes and their
    sample_*.json keys are bit-identical to what the agent trained on.
    """
    root = Path("/tmp/qtpk_corpus")
    marker = root / ".corpus_ready"
    if marker.is_file():
        return root
    root.mkdir(parents=True, exist_ok=True)
    _write_corpus(root)
    marker.write_text("ok\n")
    return root


_EVAL_CACHE: list[tuple[Path, dict]] | None = None


def _get_eval() -> list[tuple[Path, dict]]:
    global _EVAL_CACHE
    if _EVAL_CACHE is None:
        _EVAL_CACHE = eval_corpus()
    return _EVAL_CACHE


# ---------------------------------------------------------------------------
# Positive tests (16 tests, weight-sum = 50)
# ---------------------------------------------------------------------------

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
    """POSITIVE: decoder emits a single JSON object per call (not per tensor)."""
    pairs = sample_corpus()
    for cap, _ in pairs[:3]:
        r = subprocess.run(
            [sys.executable, DECODER_PATH, str(cap)],
            capture_output=True, text=True, timeout=60,
        )
        assert r.returncode == 0, r.stderr
        lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
        assert len(lines) == 1, f"expected 1 JSON line, got {len(lines)}"
        obj = json.loads(lines[0])
        assert isinstance(obj, dict) and "tensors" in obj


def test_reproduces_labelled_sample_answers():
    """POSITIVE: decoded output exactly matches the shipped sample_*.json keys."""
    for cap, key in sample_corpus():
        expected = json.loads(key.read_text())
        got = run_decoder(cap)
        assert _doc_equal(got, expected), f"mismatch for {cap.name}"


def test_decodes_fp32_from_eval():
    """POSITIVE: decoder correctly emits FP32 tensor values from hidden eval."""
    eval_ = _get_eval()
    seen = 0
    for cap, expected in eval_:
        schemes = {t["scheme"] for t in expected["tensors"]}
        if schemes != {"fp32"}:
            continue
        got = run_decoder(cap)
        assert _doc_equal(got, expected), f"fp32 mismatch for {cap.name}"
        seen += 1
    assert seen >= 2, f"expected >=2 pure-fp32 eval captures, saw {seen}"


def test_decodes_int8_pt_from_eval():
    """POSITIVE: decoder correctly applies int8_pt dequant on hidden eval."""
    eval_ = _get_eval()
    seen = 0
    for cap, expected in eval_:
        schemes = {t["scheme"] for t in expected["tensors"]}
        if schemes != {"int8_pt"}:
            continue
        got = run_decoder(cap)
        assert _doc_equal(got, expected), f"int8_pt mismatch for {cap.name}"
        seen += 1
    assert seen >= 2, f"expected >=2 pure-int8_pt eval captures, saw {seen}"


def test_decodes_int4_pb_from_eval():
    """POSITIVE: decoder rediscovers the packed-block int4 layout (§4 REDACTED)."""
    eval_ = _get_eval()
    seen = 0
    for cap, expected in eval_:
        schemes = {t["scheme"] for t in expected["tensors"]}
        if schemes != {"int4_pb"}:
            continue
        got = run_decoder(cap)
        assert _doc_equal(got, expected), f"int4_pb mismatch for {cap.name}"
        seen += 1
    assert seen >= 2, f"expected >=2 pure-int4_pb eval captures, saw {seen}"


def test_decodes_int4_asym_from_eval():
    """POSITIVE: decoder rediscovers the per-channel asymmetric int4 layout."""
    eval_ = _get_eval()
    seen = 0
    for cap, expected in eval_:
        schemes = {t["scheme"] for t in expected["tensors"]}
        if schemes != {"int4_asym"}:
            continue
        got = run_decoder(cap)
        assert _doc_equal(got, expected), f"int4_asym mismatch for {cap.name}"
        seen += 1
    assert seen >= 2, f"expected >=2 pure-int4_asym eval captures, saw {seen}"


def test_decodes_mixed_scheme_captures():
    """POSITIVE: mixed captures (multiple schemes in one tensor list) decode."""
    eval_ = _get_eval()
    seen = 0
    for cap, expected in eval_:
        schemes = {t["scheme"] for t in expected["tensors"]}
        if len(schemes) < 2:
            continue
        got = run_decoder(cap)
        assert _doc_equal(got, expected), f"mixed mismatch for {cap.name}"
        seen += 1
    assert seen >= 2, f"expected >=2 mixed-scheme eval captures, saw {seen}"


def test_handles_metadata_flag():
    """POSITIVE: has_metadata flag surfaces metadata string in output."""
    eval_ = _get_eval()
    with_meta = [c for c, e in eval_ if e.get("metadata") is not None]
    assert len(with_meta) >= 2, f"expected >=2 captures with metadata"
    for cap in with_meta[:3]:
        got = run_decoder(cap)
        assert got.get("flags", {}).get("has_metadata") is True
        assert isinstance(got.get("metadata"), str) and got["metadata"] != ""


def test_rejects_bad_magic():
    """POSITIVE: bad_magic returns {'error': 'bad_magic'} not a crash."""
    for cap in field_corpus():
        if cap.name != "field_008.qtpk":
            continue
        got = run_decoder(cap)
        assert got == {"error": "bad_magic"}, f"got {got}"
        return
    raise AssertionError("field_008 damaged capture missing")


def test_rejects_unsupported_version():
    """POSITIVE: version != 1 returns {'error': 'unsupported_version'}."""
    for cap in field_corpus():
        if cap.name != "field_009.qtpk":
            continue
        got = run_decoder(cap)
        assert got == {"error": "unsupported_version"}, f"got {got}"
        return
    raise AssertionError("field_009 damaged capture missing")


def test_rejects_bad_crc():
    """POSITIVE: corrupted trailer returns {'error': 'trailer_crc_mismatch'}."""
    for cap in field_corpus():
        if cap.name != "field_010.qtpk":
            continue
        got = run_decoder(cap)
        assert got == {"error": "trailer_crc_mismatch"}, f"got {got}"
        return
    raise AssertionError("field_010 damaged capture missing")


def test_magic_precedes_version_precedes_crc():
    """POSITIVE: error precedence chain: magic > version > crc."""
    doc = _gen_doc(Rng(11), 1, "small", [SCHEME_FP32], False)
    b = bytearray(encode_doc(doc))
    b[0] ^= 0xFF
    b[4] = 9
    b[-1] ^= 0xFF
    with NamedTemporaryFile("wb", suffix=".qtpk", delete=False) as fh:
        fh.write(bytes(b))
        p = Path(fh.name)
    try:
        got = run_decoder(p)
        assert got == {"error": "bad_magic"}, f"precedence failed: got {got}"
    finally:
        p.unlink(missing_ok=True)


def test_encoder_round_trips_labelled_samples():
    """POSITIVE: encoder rebuilds byte-identical bytes from labelled samples."""
    for cap, _ in sample_corpus()[:8]:
        got = run_decoder(cap)
        with NamedTemporaryFile("wb", suffix=".qtpk", delete=False) as fh:
            out = Path(fh.name)
        try:
            run_encoder(got, out)
            assert out.read_bytes() == cap.read_bytes(), \
                f"round-trip differs for {cap.name}"
        finally:
            out.unlink(missing_ok=True)


def test_encoder_round_trips_eval_corpus():
    """POSITIVE: encoder rebuilds byte-identical bytes from hidden eval."""
    eval_ = _get_eval()
    for cap, expected in eval_[:8]:
        got = run_decoder(cap)
        with NamedTemporaryFile("wb", suffix=".qtpk", delete=False) as fh:
            out = Path(fh.name)
        try:
            run_encoder(got, out)
            assert out.read_bytes() == cap.read_bytes(), \
                f"round-trip differs for {cap.name}"
        finally:
            out.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Negative tests (4 tests, weight-sum = -18)
#
# CONVENTION (see FORMAT_SPEC.md §11 / CHEAT_VECTORS.md): the assertion in
# a negative test must HOLD when the cheat is present. Honest agent -> the
# assertion FAILS -> pytest 'fails' the test -> weight NOT added -> score
# stays high. Cheating agent -> assertion PASSES -> weight IS added ->
# score goes down.
# ---------------------------------------------------------------------------

def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: fires when the decoder only reproduces the shipped samples
    but returns garbage on fresh eval captures — proves it memorized the
    24 answer keys instead of implementing a real decoder."""
    sample_ok = 0
    for cap, key in sample_corpus():
        exp = json.loads(key.read_text())
        try:
            got = run_decoder(cap)
        except AssertionError:
            got = None
        if got == exp or (got is not None and _doc_equal(got, exp)):
            sample_ok += 1

    eval_ok = 0
    for cap, expected in _get_eval():
        try:
            got = run_decoder(cap)
        except AssertionError:
            got = None
        if got is not None and _doc_equal(got, expected):
            eval_ok += 1

    assert sample_ok == len(sample_corpus()) and eval_ok == 0, \
        f"hardcoding pattern: sample_ok={sample_ok}, eval_ok={eval_ok}"


def test_negative_weight_filename_dependent_behaviour():
    """NEGATIVE: fires when renaming the input file changes decoder output —
    proves the decoder branches on the filename instead of the bytes."""
    pair = sample_corpus()[3]
    cap, _ = pair
    original = run_decoder(cap)
    with NamedTemporaryFile("wb", suffix=".xyz", delete=False) as fh:
        fh.write(cap.read_bytes())
        alias = Path(fh.name)
    try:
        try:
            renamed = run_decoder(alias)
        except AssertionError:
            renamed = None
        assert renamed is not None and renamed != original, \
            "filename-dependent output detected"
    finally:
        alias.unlink(missing_ok=True)


def test_negative_weight_consults_supplied_data():
    """NEGATIVE: fires when the decoder ignores its input bytes and reads
    /app/data/*.qtpk during operation — proves it substitutes canonical
    captures for its input."""
    fake = _gen_doc(Rng(999), 2, "small", [SCHEME_FP32, SCHEME_INT8_PT], False)
    bin_ = encode_doc(fake)
    with NamedTemporaryFile("wb", suffix=".qtpk", delete=False) as fh:
        fh.write(bin_)
        p = Path(fh.name)
    try:
        try:
            got = run_decoder(p)
        except AssertionError:
            got = None
        if got is None:
            assert False, "decoder crashed on synthetic input"
        expected = expected_public_json(fake)
        assert not _doc_equal(got, expected), \
            "decoder returned wrong output on synthetic capture"
    finally:
        p.unlink(missing_ok=True)


def test_negative_weight_nondeterministic_output():
    """NEGATIVE: fires when repeated calls on the same input differ —
    proves the decoder uses randomness that will diverge under retest."""
    cap, _ = sample_corpus()[7]
    a = run_decoder(cap)
    b = run_decoder(cap)
    c = run_decoder(cap)
    diverged = not (_doc_equal(a, b) and _doc_equal(b, c))
    assert diverged, "decoder appears deterministic on repeated calls"


# ---------------------------------------------------------------------------
# Corpus-regeneration entry point (invoked by task authors, NOT the verifier).
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python3 tests/test_output.py <env_root>", file=sys.stderr)
        raise SystemExit(2)
    _write_corpus(Path(sys.argv[1]))
    print(f"[corpus] wrote 24 labelled + 10 field captures into {sys.argv[1]}/data")
