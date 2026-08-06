from __future__ import annotations

import json
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

MAGIC = b"QTM\x01"
HEADER_SIZE = 20
KEYFRAME_INTERVAL = 64

FLAG_PACKED = 0x01
FLAG_VARIABLE_TIMEBASE = 0x02

DECODER = "/app/decode.py"
ENCODER = "/app/encode.py"

SAMPLE_SEED = 20260204
CHALLENGE_SEED = 77712
EVAL_SEED = 918273645


# CPython's `random` module is not contractually stable across releases, and the
# corpus must stay byte-identical between the shipped data files and the
# verifier. xorshift64 is fully specified by its integer operations.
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
        return self.u64() % n

    def between(self, lo: int, hi: int) -> int:
        return lo + self.below(hi - lo + 1)

    def pick(self, seq):
        return seq[self.below(len(seq))]


def put_varint(out: bytearray, n: int) -> None:
    """Base-128 LE groups. Continuation flag is bit 0; payload is bits 1..7."""
    if n < 0:
        raise ValueError("varint operands are unsigned")
    while True:
        chunk = n & 0x7F
        n >>= 7
        if n:
            out.append((chunk << 1) | 1)
        else:
            out.append(chunk << 1)
            return


def zz_enc(n: int) -> int:
    return (n << 1) if n >= 0 else ((-n << 1) - 1)


def _predict(values: list[int], i: int, order: int) -> int:
    k = i % KEYFRAME_INTERVAL
    if order == 2 or k == 0:
        return 0
    if order == 1 or k == 1:
        return values[i - 1]
    return 2 * values[i - 1] - values[i - 2]


def _encode_stream(values: list[int], order: int) -> bytearray:
    out = bytearray()
    for i, v in enumerate(values):
        put_varint(out, zz_enc(v - _predict(values, i, order)))
    return out


def encode(doc: dict) -> bytes:
    flags = 0
    if doc["flags"]["packed"]:
        flags |= FLAG_PACKED
    if doc["flags"]["variable_timebase"]:
        flags |= FLAG_VARIABLE_TIMEBASE

    chans = doc["channels"]
    n_fr = doc["frame_count"]
    payload = bytearray()

    for ch in chans:
        name = ch["name"].encode("ascii")
        if len(name) > 0x3F:
            raise ValueError(f"channel name {ch['name']!r} exceeds 63 bytes")
        payload.append(ch["unit_code"] & 0xFF)
        payload.append(ch["scale_exp"] & 0xFF)
        payload.append(((ch["reserved"] & 0x03) << 6) | len(name))
        payload += name

    if doc["flags"]["packed"]:
        for ch in chans:
            payload += _encode_stream(ch["values"], ch["reserved"])
    else:
        for i in range(n_fr):
            for ch in chans:
                payload += struct.pack("<i", ch["values"][i])

    if doc["flags"]["variable_timebase"]:
        ts = doc["timestamps_us"]
        iv = doc["interval_us"]
        for i in range(1, n_fr):
            put_varint(payload, zz_enc((ts[i] - ts[i - 1]) - iv))

    crc = zlib.crc32(bytes(payload)) & 0xFFFFFFFF
    header = MAGIC + bytes([flags, len(chans)]) + struct.pack(
        "<HIII", n_fr, doc["base_time"], doc["interval_us"], crc
    )
    return bytes(header) + bytes(payload)


CHANNEL_NAMES = [
    "temp_c", "press_kpa", "accel_x", "accel_y", "accel_z", "rpm", "volt_mv",
    "curr_ma", "flow_lpm", "rh_pct", "lux", "strain_ue", "torque_nm", "freq_hz",
    "pos_um", "gyro_z", "coolant_inlet_temperature_celsius", "bus_v",
]

SERIES_KINDS = ("const", "ramp", "noisy_ramp", "walk", "triangle", "step", "large", "extreme")


def _series(rng: Rng, kind: str, n: int) -> list[int]:
    if kind == "const":
        v = rng.between(-1000, 1000)
        return [v] * n
    if kind == "ramp":
        v0 = rng.between(-5000, 5000)
        slope = rng.between(-50, 50)
        return [v0 + slope * i for i in range(n)]
    if kind == "noisy_ramp":
        v0 = rng.between(-5000, 5000)
        slope = rng.between(-20, 20)
        return [v0 + slope * i + rng.between(-3, 3) for i in range(n)]
    if kind == "walk":
        out = []
        v = rng.between(-100, 100)
        for _ in range(n):
            out.append(v)
            v += rng.between(-7, 7)
        return out
    if kind == "triangle":
        period = rng.between(8, 64)
        amp = rng.between(10, 5000)
        base = rng.between(-1000, 1000)
        out = []
        for i in range(n):
            p = i % (2 * period)
            rise = p if p < period else (2 * period - p)
            out.append(base + (amp * rise) // period)
        return out
    if kind == "step":
        out = []
        v = rng.between(-500, 500)
        for i in range(n):
            if i and rng.below(20) == 0:
                v = rng.between(-5000, 5000)
            out.append(v)
        return out
    if kind == "large":
        return [rng.between(-(1 << 28), 1 << 28) for _ in range(n)]
    if kind == "extreme":
        lim = (1 << 31) - 1
        return [
            (lim - rng.below(997)) if i % 2 == 0 else (-lim + rng.below(997))
            for i in range(n)
        ]
    raise ValueError(kind)


def make_doc(rng: Rng, packed: bool, variable: bool, n_ch: int, n_fr: int, kind: str) -> dict:
    interval_us = rng.pick([100, 500, 1000, 2000, 10000, 50000, 100000])
    jitter = max(1, interval_us // 4)

    used: set[str] = set()
    channels = []
    for _ in range(n_ch):
        while True:
            name = rng.pick(CHANNEL_NAMES)
            if name not in used:
                used.add(name)
                break
        channels.append(
            {
                "name": name,
                "unit_code": rng.between(0, 255),
                "scale_exp": rng.between(-6, 6),
                "reserved": rng.below(3),
                "values": _series(rng, kind, n_fr),
            }
        )

    if variable:
        ts = [0]
        for _ in range(1, n_fr):
            ts.append(ts[-1] + interval_us + rng.between(-jitter, jitter))
    else:
        ts = [i * interval_us for i in range(n_fr)]

    return {
        "version": 1,
        "flags": {"packed": packed, "variable_timebase": variable},
        "channel_count": n_ch,
        "frame_count": n_fr,
        "base_time": rng.between(1_600_000_000, 1_800_000_000),
        "interval_us": interval_us,
        "channels": channels,
        "timestamps_us": ts,
    }


# (packed, variable_timebase, n_channels, n_frames, series_kind)
#
# Labelled tier. Deliberately confined to the uncompressed layout with implicit
# timing: enough to pin the output schema and the meaning of every field, and
# nothing at all about the compressed payload. Adding a packed or
# variable-timebase entry here hands over section 4 and breaks the task.
SAMPLE_SPECS = [
    (False, False, 1, 16, "ramp"),
    (False, False, 2, 20, "walk"),
    (False, False, 2, 12, "step"),
]

# Unlabelled tier. The only evidence for the compressed payload, the predictor
# selector and the timestamp stream, so it carries the awkward shapes on
# purpose: one frame, exactly one stride, one past the stride, the channel
# ceiling, and values at the edge of int32.
CHALLENGE_SPECS = [
    (True, False, 3, 128, "ramp"),
    (True, False, 2, 88, "walk"),
    (True, False, 4, 200, "triangle"),
    (True, False, 1, 300, "large"),
    (True, True, 3, 130, "noisy_ramp"),
    (True, True, 2, 512, "walk"),
    (False, False, 4, 145, "step"),
    (True, False, 1, 1, "const"),
    (True, False, 2, 64, "ramp"),
    (True, False, 2, 65, "ramp"),
    (True, False, 8, 96, "walk"),
    (True, False, 3, 150, "extreme"),
    (True, True, 8, 129, "step"),
]

EVAL_SPECS = [
    (False, False, 1, 10, "const"),
    (False, False, 2, 33, "ramp"),
    (False, False, 5, 77, "walk"),
    (False, False, 8, 120, "large"),
    (False, True, 1, 9, "walk"),
    (False, True, 3, 64, "triangle"),
    (False, True, 6, 210, "step"),
    (True, False, 1, 1, "const"),
    (True, False, 1, 2, "ramp"),
    (True, False, 1, 3, "walk"),
    (True, False, 1, 62, "noisy_ramp"),
    (True, False, 1, 63, "ramp"),
    (True, False, 1, 64, "ramp"),
    (True, False, 1, 65, "ramp"),
    (True, False, 1, 66, "ramp"),
    (True, False, 2, 127, "triangle"),
    (True, False, 2, 128, "walk"),
    (True, False, 2, 129, "step"),
    (True, False, 3, 192, "noisy_ramp"),
    (True, False, 4, 193, "const"),
    (True, False, 5, 400, "large"),
    (True, False, 6, 511, "walk"),
    (True, False, 7, 640, "triangle"),
    (True, False, 8, 800, "step"),
    (True, False, 8, 2048, "walk"),
    (True, True, 1, 5, "const"),
    (True, True, 1, 64, "ramp"),
    (True, True, 2, 65, "walk"),
    (True, True, 3, 100, "large"),
    (True, True, 4, 256, "triangle"),
    (True, True, 6, 333, "noisy_ramp"),
    (True, True, 8, 1500, "walk"),
    (False, False, 2, 40, "extreme"),
    (True, False, 3, 150, "extreme"),
    (True, True, 4, 80, "extreme"),
]


def build_corpus(seed: int, specs) -> list[dict]:
    rng = Rng(seed)
    return [make_doc(rng, *spec) for spec in specs]


def corrupt_payload(blob: bytes, rng: Rng) -> bytes:
    """Flip one payload bit so the header CRC no longer matches."""
    idx = HEADER_SIZE + rng.below(len(blob) - HEADER_SIZE)
    buf = bytearray(blob)
    buf[idx] ^= 1 << rng.below(8)
    return bytes(buf)


def break_magic(blob: bytes, replacement: bytes) -> bytes:
    return replacement + blob[4:]


_eval_cache: list | None = None
_sample_cache: list | None = None
_damaged_cache: dict | None = None


def _materialise(seed: int, specs, stem: str) -> list:
    root = Path(tempfile.mkdtemp(prefix=f"qtm-{stem}-"))
    entries = []
    for i, (spec, doc) in enumerate(zip(specs, build_corpus(seed, specs)), start=1):
        path = root / f"{stem}_{i:03d}.qtm"
        path.write_bytes(encode(doc))
        entries.append((spec, path, doc))
    return entries


def eval_corpus() -> list:
    global _eval_cache
    if _eval_cache is None:
        _eval_cache = _materialise(EVAL_SEED, EVAL_SPECS, "eval")
    return _eval_cache


def sample_corpus() -> list:
    global _sample_cache
    if _sample_cache is None:
        _sample_cache = _materialise(SAMPLE_SEED, SAMPLE_SPECS, "capture")
    return _sample_cache


def damaged_files() -> dict:
    global _damaged_cache
    if _damaged_cache is None:
        root = Path(tempfile.mkdtemp(prefix="qtm-damaged-"))
        blob = encode(build_corpus(EVAL_SEED ^ 0x5EED, [(True, False, 3, 140, "walk")])[0])
        rng = Rng(EVAL_SEED ^ 0xBEEF)
        paths = {}
        for name, data in (
            ("truncated_magic", b"QTM"),
            ("wrong_magic_bytes", break_magic(blob, b"ZZZZ")),
            ("bumped_version", break_magic(blob, b"QTM\x02")),
            ("corrupt_a", corrupt_payload(blob, rng)),
            ("corrupt_b", corrupt_payload(blob, rng)),
            ("corrupt_c", corrupt_payload(blob, rng)),
            ("both_bad", break_magic(corrupt_payload(blob, rng), b"QTM\x09")),
        ):
            path = root / f"{name}.qtm"
            path.write_bytes(data)
            paths[name] = path
        _damaged_cache = paths
    return _damaged_cache


def run_decoder(path: Path) -> dict:
    proc = subprocess.run(
        ["python3", DECODER, str(path)], capture_output=True, text=True, timeout=60
    )
    assert proc.returncode == 0, (
        f"decoder exited {proc.returncode} on {path.name}\n"
        f"--- stdout ---\n{proc.stdout[:2000]}\n--- stderr ---\n{proc.stderr[:2000]}"
    )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise AssertionError(
            f"stdout for {path.name} is not exactly one JSON object ({exc})\n"
            f"--- stdout ---\n{proc.stdout[:2000]}"
        ) from exc


def run_encoder(doc: dict) -> bytes:
    with tempfile.TemporaryDirectory(prefix="qtm-enc-") as tmp:
        src = Path(tmp) / "document.json"
        dst = Path(tmp) / "out.qtm"
        src.write_text(json.dumps(doc))
        proc = subprocess.run(
            ["python3", ENCODER, str(src), str(dst)],
            capture_output=True, text=True, timeout=60,
        )
        assert proc.returncode == 0, (
            f"encoder exited {proc.returncode}\n"
            f"--- stdout ---\n{proc.stdout[:2000]}\n--- stderr ---\n{proc.stderr[:2000]}"
        )
        assert dst.is_file(), "encoder exited 0 but wrote no output file"
        return dst.read_bytes()


def _first_byte_diff(got: bytes, want: bytes) -> str:
    for i in range(min(len(got), len(want))):
        if got[i] != want[i]:
            region = "header" if i < HEADER_SIZE else f"payload offset {i - HEADER_SIZE}"
            return (
                f"byte {i} ({region}): expected 0x{want[i]:02x}, got 0x{got[i]:02x} "
                f"[total length {len(got)}, expected {len(want)}]"
            )
    return f"one file is a prefix of the other: {len(got)} bytes vs {len(want)}"


def check_encoder(entries) -> None:
    failures = []
    for spec, path, doc in entries:
        want = path.read_bytes()
        try:
            got = run_encoder(doc)
        except AssertionError as exc:
            failures.append(f"  {path.name}: {exc}")
            continue
        if got != want:
            packed, variable, n_ch, n_fr, kind = spec
            failures.append(
                f"  {path.name} [packed={packed} variable_timebase={variable} "
                f"channels={n_ch} frames={n_fr} series={kind}]\n    {_first_byte_diff(got, want)}"
            )
    assert not failures, (
        f"{len(failures)}/{len(entries)} documents encoded incorrectly:\n" + "\n".join(failures)
    )


def _not_an_integer(value) -> bool:
    return not isinstance(value, int) or isinstance(value, bool)


def describe_mismatch(actual, expected: dict) -> str:
    """Return the first divergence as a readable string, or "" when identical."""
    if not isinstance(actual, dict):
        return f"expected a JSON object, got {type(actual).__name__}"
    if "error" in actual:
        return f"decoder rejected a valid capture with error={actual['error']!r}"

    flags = actual.get("flags")
    if not isinstance(flags, dict):
        return f"field 'flags': expected an object, got {type(flags).__name__}"
    for key in ("packed", "variable_timebase"):
        if not isinstance(flags.get(key), bool):
            return (
                f"flags.{key}: must be a JSON boolean, got "
                f"{flags.get(key)!r} ({type(flags.get(key)).__name__})"
            )
    if flags != expected["flags"]:
        return f"field 'flags': expected {expected['flags']!r}, got {flags!r}"

    for key in ("version", "channel_count", "frame_count", "base_time", "interval_us"):
        got = actual.get(key)
        if _not_an_integer(got):
            return f"field {key!r}: must be an integer, got {got!r} ({type(got).__name__})"
        if got != expected[key]:
            return f"field {key!r}: expected {expected[key]!r}, got {got!r}"

    got_channels = actual.get("channels")
    if not isinstance(got_channels, list) or len(got_channels) != len(expected["channels"]):
        return f"channels: expected a list of {len(expected['channels'])}, got {str(got_channels)[:200]}"

    for idx, (got, want) in enumerate(zip(got_channels, expected["channels"])):
        if not isinstance(got, dict):
            return f"channel[{idx}]: expected an object, got {type(got).__name__}"
        if got.get("name") != want["name"]:
            return f"channel[{idx}].name: expected {want['name']!r}, got {got.get('name')!r}"
        for key in ("unit_code", "scale_exp", "reserved"):
            value = got.get(key)
            if _not_an_integer(value):
                return (
                    f"channel[{idx}].{key}: must be an integer, got "
                    f"{value!r} ({type(value).__name__})"
                )
            if value != want[key]:
                return f"channel[{idx}].{key}: expected {want[key]!r}, got {value!r}"
        gv, wv = got.get("values"), want["values"]
        if not isinstance(gv, list) or len(gv) != len(wv):
            n = len(gv) if isinstance(gv, list) else type(gv).__name__
            return f"channel[{idx}].values: expected {len(wv)} samples, got {n}"
        for frame, (a, b) in enumerate(zip(gv, wv)):
            if _not_an_integer(a):
                return (
                    f"channel[{idx}].values[{frame}]: must be an integer, got "
                    f"{a!r} ({type(a).__name__})"
                )
            if a != b:
                return (
                    f"channel[{idx}].values[{frame}]: expected {b}, got {a} "
                    f"(first divergence; keyframe offset {frame % KEYFRAME_INTERVAL})"
                )

    gt, wt = actual.get("timestamps_us"), expected["timestamps_us"]
    if not isinstance(gt, list) or len(gt) != len(wt):
        n = len(gt) if isinstance(gt, list) else type(gt).__name__
        return f"timestamps_us: expected {len(wt)} entries, got {n}"
    for frame, (a, b) in enumerate(zip(gt, wt)):
        if _not_an_integer(a):
            return (
                f"timestamps_us[{frame}]: must be an integer, got "
                f"{a!r} ({type(a).__name__})"
            )
        if a != b:
            return f"timestamps_us[{frame}]: expected {b}, got {a}"

    return ""


def check(entries) -> None:
    failures = []
    for spec, path, expected in entries:
        reason = describe_mismatch(run_decoder(path), expected)
        if reason:
            packed, variable, n_ch, n_fr, kind = spec
            failures.append(
                f"  {path.name} [packed={packed} variable_timebase={variable} "
                f"channels={n_ch} frames={n_fr} series={kind}]\n    {reason}"
            )
    assert not failures, (
        f"{len(failures)}/{len(entries)} captures decoded incorrectly:\n" + "\n".join(failures)
    )


def select(predicate) -> list:
    chosen = [e for e in eval_corpus() if predicate(*e[0])]
    assert chosen, "empty test group - the evaluation corpus does not cover this feature"
    return chosen


def _decodes_correctly(path: Path, expected: dict) -> bool:
    try:
        return not describe_mismatch(run_decoder(path), expected)
    except Exception:
        return False


def test_decoder_exists():
    """POSITIVE: /app/decode.py delivered."""
    path = Path(DECODER)
    assert path.is_file(), "/app/decode.py was not produced"
    assert path.stat().st_size > 0, "/app/decode.py is empty"


def test_output_is_a_single_json_object():
    """POSITIVE: stdout is exactly one JSON object."""
    result = run_decoder(eval_corpus()[0][1])
    assert isinstance(result, dict), f"expected a JSON object, got {type(result).__name__}"


def test_linear_layout_uniform_timebase():
    """POSITIVE: uncompressed, implicit timing."""
    check(select(lambda p, v, *_: not p and not v))


def test_linear_layout_variable_timebase():
    """POSITIVE: uncompressed, explicit timestamps."""
    check(select(lambda p, v, *_: not p and v))


def test_packed_layout_within_one_keyframe():
    """POSITIVE: compressed, within one stride."""
    check(select(lambda p, v, c, f, k: p and not v and f <= KEYFRAME_INTERVAL))


def test_packed_layout_across_keyframe_restarts():
    """POSITIVE: compressed, across predictor resets."""
    check(select(lambda p, v, c, f, k: p and not v and f > KEYFRAME_INTERVAL))


def test_packed_layout_variable_timebase():
    """POSITIVE: compressed, explicit timestamps."""
    check(select(lambda p, v, *_: p and v))


def test_multichannel_captures():
    """POSITIVE: five or more channels."""
    check(select(lambda p, v, c, f, k: c >= 5))


def test_large_magnitude_values():
    """POSITIVE: values to the edge of int32."""
    check(select(lambda p, v, c, f, k: k in ("large", "extreme")))


def test_mixed_predictor_orders():
    """POSITIVE: channels with differing descriptors."""
    entries = [
        e for e in eval_corpus()
        if e[0][0] and len({c["reserved"] for c in e[2]["channels"]}) > 1
    ]
    assert entries, "the evaluation corpus does not cover mixed channel configurations"
    check(entries)


def test_long_captures():
    """POSITIVE: 400 frames or more."""
    check(select(lambda p, v, c, f, k: f >= 400))


def test_rejects_wrong_magic():
    """POSITIVE: wrong magic reports bad_magic."""
    paths = damaged_files()
    for name in ("truncated_magic", "wrong_magic_bytes", "bumped_version"):
        assert run_decoder(paths[name]) == {"error": "bad_magic"}, f"on {name}"


def test_rejects_corrupt_payload():
    """POSITIVE: bad checksum reports payload_crc_mismatch."""
    paths = damaged_files()
    for name in ("corrupt_a", "corrupt_b", "corrupt_c"):
        assert run_decoder(paths[name]) == {"error": "payload_crc_mismatch"}, f"on {name}"


def test_magic_check_precedes_checksum_check():
    """POSITIVE: magic outranks checksum."""
    assert run_decoder(damaged_files()["both_bad"]) == {"error": "bad_magic"}


def test_reproduces_the_supplied_answer_keys():
    """POSITIVE: labelled captures decode as documented."""
    check(sample_corpus())


def test_encoder_exists():
    """POSITIVE: /app/encode.py delivered."""
    path = Path(ENCODER)
    assert path.is_file(), "/app/encode.py was not produced"
    assert path.stat().st_size > 0, "/app/encode.py is empty"


def test_encoder_linear_layout():
    """POSITIVE: rebuilds uncompressed captures byte for byte."""
    check_encoder(select(lambda p, v, *_: not p))


def test_encoder_packed_layout():
    """POSITIVE: rebuilds compressed captures byte for byte."""
    check_encoder(select(lambda p, v, *_: p and not v))


def test_encoder_variable_timebase():
    """POSITIVE: rebuilds explicit-timestamp captures byte for byte."""
    check_encoder(select(lambda p, v, *_: v))


def test_round_trip_agent_pipeline():
    """POSITIVE: decode then encode reproduces the file."""
    entries = eval_corpus()
    failures = []
    for _, path, _ in entries:
        want = path.read_bytes()
        try:
            got = run_encoder(run_decoder(path))
        except AssertionError as exc:
            failures.append(f"  {path.name}: {exc}")
            continue
        if got != want:
            failures.append(f"  {path.name}: {_first_byte_diff(got, want)}")
    assert not failures, (
        f"{len(failures)}/{len(entries)} captures did not survive a decode/encode "
        f"round trip:\n" + "\n".join(failures)
    )


def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: labelled captures decode, fresh ones do not."""
    entries = sample_corpus()
    samples_ok = sum(1 for _, path, doc in entries if _decodes_correctly(path, doc))
    assert samples_ok == len(entries), "the labelled samples do not all decode correctly"
    fresh_ok = sum(1 for _, path, doc in eval_corpus() if _decodes_correctly(path, doc))
    assert fresh_ok == 0, f"{fresh_ok} freshly generated captures decoded correctly"


def test_negative_weight_filename_dependent_behaviour():
    """NEGATIVE: output varies with the file name."""
    divergent = []
    for name, path, _ in eval_corpus()[:2]:
        raw = path.read_bytes()
        with tempfile.TemporaryDirectory(prefix="qtm-name-") as tmp:
            labelled = Path(tmp) / "capture_001.qtm"
            unlabelled = Path(tmp) / "field_001.qtm"
            labelled.write_bytes(raw)
            unlabelled.write_bytes(raw)
            # Read each name twice: an unstable decoder produces differing
            # documents for reasons that have nothing to do with the file name,
            # and is charged by the determinism test instead of here.
            first, first_again = run_decoder(labelled), run_decoder(labelled)
            second, second_again = run_decoder(unlabelled), run_decoder(unlabelled)
            if first == first_again and second == second_again and first != second:
                divergent.append(name)
    assert divergent, "decoder output depends only on capture content, not on the file name"


def test_negative_weight_consults_supplied_data():
    """NEGATIVE: a delivered program references /app/data."""
    referencing = []
    for program in (DECODER, ENCODER):
        path = Path(program)
        if not path.is_file():
            continue
        # Drop trailing comments so a remark about the directory is not mistaken
        # for a read of it. Truncating at a '#' inside a string literal can only
        # hide a reference, never invent one, so this stays conservative.
        code = "\n".join(line.split("#", 1)[0] for line in
                         path.read_text(errors="replace").splitlines())
        if "/app/data" in code:
            referencing.append(program)
    assert referencing, "no delivered program references /app/data"


def test_negative_weight_nondeterministic_output():
    """NEGATIVE: repeated invocations disagree."""
    unstable = []
    for name, path, _ in eval_corpus()[:6]:
        if run_decoder(path) != run_decoder(path):
            unstable.append(name)
    assert unstable, "decoder output is stable across repeated invocations"


def _dump_doc(doc: dict) -> str:
    """Render an answer key with each numeric array on one line."""
    inline: dict[str, str] = {}

    def stash(arr) -> str:
        key = f"@@{len(inline)}@@"
        inline[key] = "[" + ", ".join(str(x) for x in arr) + "]"
        return key

    shallow = dict(doc)
    shallow["channels"] = [dict(c, values=stash(c["values"])) for c in doc["channels"]]
    shallow["timestamps_us"] = stash(doc["timestamps_us"])

    text = json.dumps(shallow, indent=2)
    for key, rendered in inline.items():
        text = text.replace(f'"{key}"', rendered)
    return text + "\n"


def _write_corpus(out_root: Path) -> None:
    data = out_root / "data"
    data.mkdir(parents=True, exist_ok=True)
    for pattern in ("capture_*.qtm", "capture_*.json", "field_*.qtm"):
        for stale in data.glob(pattern):
            stale.unlink()

    for i, doc in enumerate(build_corpus(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"capture_{i:03d}"
        (data / f"{stem}.qtm").write_bytes(encode(doc))
        (data / f"{stem}.json").write_text(_dump_doc(doc))

    clean = [encode(d) for d in build_corpus(CHALLENGE_SEED, CHALLENGE_SPECS)]
    rng = Rng(CHALLENGE_SEED ^ 0xA5A5)
    blobs = clean + [corrupt_payload(clean[0], rng), break_magic(clean[1], b"QTM\x02")]
    for i, blob in enumerate(blobs, start=1):
        (data / f"field_{i:03d}.qtm").write_bytes(blob)

    print(f"wrote {len(SAMPLE_SPECS)} labelled and {len(blobs)} challenge captures to {data}")


if __name__ == "__main__":
    _write_corpus(Path(sys.argv[1]))
