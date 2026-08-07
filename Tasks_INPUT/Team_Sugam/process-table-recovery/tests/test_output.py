"""Self-contained encoder, corpus generator, and grader tests for
process-table-recovery.

This module is the single source of truth for the PROCT wire format used by
the verifier.  It embeds an independent reference encoder/decoder (mirroring
``solution/solve.py``), a deterministic RNG, a two-tier public corpus writer,
and a private eval corpus regenerated from ``EVAL_SEED`` at grade time.

Difficulty design
-----------------
The LABELLED tier (``sample_*.psnp`` + ``sample_*.json``) only ever exercises
the *plain* layout: ``delta_pid=False, lcp_cmd=False, has_tid=False`` and
version 1.  The redacted conventions -- zigzag/LEB128 delta PIDs, LEB128
command prefix-compression, the HAS_TID column, and the version-2 ``nice``
byte -- appear ONLY in the unlabelled ``field_*`` captures and in this
private eval corpus.  An agent that merely reproduces the answer keys will
pass the labelled checks but fail every packed/version-2 eval case.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

MAGIC = b"PROCT"
SUPPORTED_VERSIONS = (1, 2)
HEADER_LEN = 20
HEADER_CRC_SPAN = 16
TRAILER_LEN = 4
PAGE_SIZE = 4096
DECODER = "/app/decode.py"
ENCODER = "/app/encode.py"

FLAG_DELTA_PID = 0x01
FLAG_LCP_CMD = 0x02
FLAG_HAS_TID = 0x04
FLAG_XOR_PPID = 0x08
FLAG_RSS_DELTA = 0x10
FLAG_CMD_XOR = 0x20
FLAG_RESERVED_MASK = 0xC0

# HMAC keystreams keyed on boot_time and chained across records; the masks
# cannot be reproduced from a single record in isolation.
_PPID_KEY_LABEL = b"PROCT-ppid-v2"
_CMD_KEY_LABEL = b"PROCT-cmd-v2"
_MASK32 = 0xFFFFFFFF
_MASK64 = (1 << 64) - 1


def _ppid_key(boot_time: int, pid: int, idx: int, chain: int) -> int:
    key = struct.pack("<I", boot_time & _MASK32)
    msg = _PPID_KEY_LABEL + struct.pack("<QQQ", pid & _MASK64, idx & _MASK64, chain & _MASK64)
    return struct.unpack_from("<I", hmac.new(key, msg, hashlib.sha256).digest())[0]


def _ppid_chain(prev_chain: int, ppid: int) -> int:
    h = prev_chain
    for b in struct.pack("<I", ppid & _MASK32):
        h = ((h ^ b) * 0x100000001B3) & _MASK64
    return h


def _cmd_keystream(boot_time: int, idx: int, chain: int, length: int) -> bytes:
    key = struct.pack("<I", boot_time & _MASK32)
    out = bytearray()
    block = 0
    while len(out) < length:
        msg = _CMD_KEY_LABEL + struct.pack("<QQI", idx & _MASK64, chain & _MASK64, block)
        out.extend(hmac.new(key, msg, hashlib.sha256).digest())
        block += 1
    return bytes(out[:length])


def _cmd_chain(prev_chain: int, plain: bytes) -> int:
    h = prev_chain
    for b in plain:
        h = ((h ^ b) * 0x100000001B3) & _MASK64
    return h

STATE_LETTERS = ["R", "S", "D", "Z", "T", "I"]
STATE_CODES = {letter: code for code, letter in enumerate(STATE_LETTERS)}
ST_KERNEL_THREAD = 0x10
ST_SESSION_LEADER = 0x20
ST_TRACED = 0x40

# Public seeds ship in the environment; the eval seed is verifier-only and
# never enters the agent's container (environment_mode = "separate").
SAMPLE_SEED = 8973529471695519989
CHALLENGE_SEED = 4641340381353191933
EVAL_SEED = 8449757174744393501


class Rng:
    """Deterministic xorshift64 RNG (stable across CPython releases)."""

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

    def chance(self, num: int, den: int) -> bool:
        return self.below(den) < num


# ---------------------------------------------------------------------------
# LEB128 primitives (mirror of solve.py).
# ---------------------------------------------------------------------------
def _write_uleb(value: int) -> bytes:
    if value < 0:
        raise ValueError("uleb value must be non-negative")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _read_uleb(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, pos
        shift += 7


def _zigzag_encode(value: int) -> int:
    return (value << 1) ^ (value >> 63) if value < 0 else (value << 1)


def _zigzag_decode(value: int) -> int:
    return (value >> 1) ^ -(value & 1)


def _write_sleb(value: int) -> bytes:
    return _write_uleb(_zigzag_encode(value))


def _read_sleb(buf: bytes, pos: int) -> tuple[int, int]:
    raw, pos = _read_uleb(buf, pos)
    return _zigzag_decode(raw), pos


# ---------------------------------------------------------------------------
# Reference encoder / decoder (independent mirror of solve.py).
# ---------------------------------------------------------------------------
def encode(doc: dict) -> bytes:
    version = int(doc["version"])
    if version not in SUPPORTED_VERSIONS:
        raise ValueError(f"unsupported version {version}")
    flags_doc = doc["flags"]
    delta_pid = bool(flags_doc["delta_pid"])
    lcp_cmd = bool(flags_doc["lcp_cmd"])
    has_tid = bool(flags_doc["has_tid"])
    xor_ppid = bool(flags_doc.get("xor_ppid", False))
    rss_delta = bool(flags_doc.get("rss_delta", False))
    cmd_xor = bool(flags_doc.get("cmd_xor", False))
    boot_time = int(doc["boot_time"])
    processes = doc["processes"]

    flags = 0
    if delta_pid:
        flags |= FLAG_DELTA_PID
    if lcp_cmd:
        flags |= FLAG_LCP_CMD
    if has_tid:
        flags |= FLAG_HAS_TID
    if xor_ppid:
        flags |= FLAG_XOR_PPID
    if rss_delta:
        flags |= FLAG_RSS_DELTA
    if cmd_xor:
        flags |= FLAG_CMD_XOR

    header_fields = struct.pack(
        "<5sBBHI", MAGIC, version, flags, len(processes), boot_time
    )
    header16 = header_fields + b"\x00\x00\x00"  # 13 meaningful + 3 reserved = 16 bytes
    header_crc = zlib.crc32(header16) & 0xFFFFFFFF
    header = header16 + struct.pack("<I", header_crc)

    body = bytearray()
    prev_pid = 0
    prev_cmd = ""
    prev_rss_pages = 0
    prev_ppid_chain = 0
    prev_cmd_chain = 0
    for idx, proc in enumerate(processes):
        pid = int(proc["pid"])
        if delta_pid:
            body += _write_sleb(pid - prev_pid)
        else:
            body += struct.pack("<I", pid)
        prev_pid = pid

        ppid = int(proc["ppid"])
        if xor_ppid:
            ppid_stored = ppid ^ _ppid_key(boot_time, pid, idx, prev_ppid_chain)
            prev_ppid_chain = _ppid_chain(prev_ppid_chain, ppid)
        else:
            ppid_stored = ppid
        body += struct.pack("<I", ppid_stored & 0xFFFFFFFF)

        state_byte = STATE_CODES[proc["state"]]
        if proc["kernel_thread"]:
            state_byte |= ST_KERNEL_THREAD
        if proc["session_leader"]:
            state_byte |= ST_SESSION_LEADER
        if proc["traced"]:
            state_byte |= ST_TRACED
        body.append(state_byte)

        body += _write_sleb(int(proc["start"]) - boot_time)

        rss_bytes = int(proc["rss_bytes"])
        if rss_bytes % PAGE_SIZE:
            raise ValueError("rss_bytes must be a multiple of the page size")
        rss_pages = rss_bytes // PAGE_SIZE
        if rss_delta:
            body += _write_sleb(rss_pages - prev_rss_pages)
        else:
            body += _write_uleb(rss_pages)
        prev_rss_pages = rss_pages

        cmd_bytes = proc["cmd"].encode("ascii")
        if lcp_cmd:
            prev_bytes = prev_cmd.encode("ascii")
            shared = 0
            limit = min(len(prev_bytes), len(cmd_bytes))
            while shared < limit and prev_bytes[shared] == cmd_bytes[shared]:
                shared += 1
            body += _write_uleb(shared)
            suffix = cmd_bytes[shared:]
            body += _write_uleb(len(suffix))
            if cmd_xor:
                ks = _cmd_keystream(boot_time, idx, prev_cmd_chain, len(suffix))
                suffix = bytes(b ^ ks[j] for j, b in enumerate(suffix))
            body += suffix
        else:
            body += _write_uleb(len(cmd_bytes))
            body += cmd_bytes
        if cmd_xor:
            prev_cmd_chain = _cmd_chain(prev_cmd_chain, cmd_bytes)
        prev_cmd = proc["cmd"]

        if has_tid:
            body += struct.pack("<I", int(proc["tid"]))

        if version == 2:
            body += struct.pack("<b", int(proc["nice"]))

    partial = header + bytes(body)
    file_crc = zlib.crc32(partial) & 0xFFFFFFFF
    return partial + struct.pack("<I", file_crc)


def _reference_decode(blob: bytes) -> dict:
    if len(blob) < 5 or blob[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(blob) < HEADER_LEN + TRAILER_LEN:
        return {"error": "header_crc_mismatch"}
    version = blob[5]
    if version not in SUPPORTED_VERSIONS:
        return {"error": "unsupported_version", "version": version}
    flags = blob[6]
    if flags & FLAG_RESERVED_MASK:
        return {"error": "header_crc_mismatch"}
    proc_count = struct.unpack_from("<H", blob, 7)[0]
    boot_time = struct.unpack_from("<I", blob, 9)[0]
    reserved = blob[13:16]
    stored_header_crc = struct.unpack_from("<I", blob, 16)[0]
    if zlib.crc32(blob[:HEADER_CRC_SPAN]) & 0xFFFFFFFF != stored_header_crc:
        return {"error": "header_crc_mismatch"}
    if reserved != b"\x00\x00\x00":
        return {"error": "header_crc_mismatch"}
    stored_file_crc = struct.unpack_from("<I", blob, len(blob) - TRAILER_LEN)[0]
    if zlib.crc32(blob[: len(blob) - TRAILER_LEN]) & 0xFFFFFFFF != stored_file_crc:
        return {"error": "trailer_crc_mismatch"}

    delta_pid = bool(flags & FLAG_DELTA_PID)
    lcp_cmd = bool(flags & FLAG_LCP_CMD)
    has_tid = bool(flags & FLAG_HAS_TID)
    xor_ppid = bool(flags & FLAG_XOR_PPID)
    rss_delta = bool(flags & FLAG_RSS_DELTA)
    cmd_xor = bool(flags & FLAG_CMD_XOR)
    body = blob[HEADER_LEN : len(blob) - TRAILER_LEN]
    pos = 0
    processes = []
    prev_pid = 0
    prev_cmd = ""
    prev_rss_pages = 0
    prev_ppid_chain = 0
    prev_cmd_chain = 0
    for idx in range(proc_count):
        if delta_pid:
            delta, pos = _read_sleb(body, pos)
            pid = prev_pid + delta
        else:
            pid = struct.unpack_from("<I", body, pos)[0]
            pos += 4
        prev_pid = pid
        ppid = struct.unpack_from("<I", body, pos)[0]
        pos += 4
        if xor_ppid:
            ppid = (ppid ^ _ppid_key(boot_time, pid, idx, prev_ppid_chain)) & 0xFFFFFFFF
            prev_ppid_chain = _ppid_chain(prev_ppid_chain, ppid)
        state_byte = body[pos]
        pos += 1
        code = state_byte & 0x0F
        letter = STATE_LETTERS[code] if code < len(STATE_LETTERS) else "?"
        start_off, pos = _read_sleb(body, pos)
        if rss_delta:
            rss_delta_val, pos = _read_sleb(body, pos)
            rss_pages = prev_rss_pages + rss_delta_val
        else:
            rss_pages, pos = _read_uleb(body, pos)
        prev_rss_pages = rss_pages
        if lcp_cmd:
            shared, pos = _read_uleb(body, pos)
            suffix_len, pos = _read_uleb(body, pos)
            suffix_raw = body[pos : pos + suffix_len]
            pos += suffix_len
            if cmd_xor:
                ks = _cmd_keystream(boot_time, idx, prev_cmd_chain, suffix_len)
                suffix_raw = bytes(b ^ ks[j] for j, b in enumerate(suffix_raw))
            cmd = prev_cmd[:shared] + suffix_raw.decode("ascii")
        else:
            cmd_len, pos = _read_uleb(body, pos)
            cmd = body[pos : pos + cmd_len].decode("ascii")
            pos += cmd_len
        if cmd_xor:
            prev_cmd_chain = _cmd_chain(prev_cmd_chain, cmd.encode("ascii"))
        prev_cmd = cmd
        if has_tid:
            tid = struct.unpack_from("<I", body, pos)[0]
            pos += 4
        else:
            tid = None
        if version == 2:
            nice = struct.unpack_from("<b", body, pos)[0]
            pos += 1
        else:
            nice = None
        processes.append(
            {
                "pid": pid,
                "ppid": ppid,
                "state": letter,
                "kernel_thread": bool(state_byte & ST_KERNEL_THREAD),
                "session_leader": bool(state_byte & ST_SESSION_LEADER),
                "traced": bool(state_byte & ST_TRACED),
                "start": boot_time + start_off,
                "rss_bytes": rss_pages * PAGE_SIZE,
                "cmd": cmd,
                "tid": tid,
                "nice": nice,
            }
        )
    return {
        "version": version,
        "flags": {
            "delta_pid": delta_pid,
            "lcp_cmd": lcp_cmd,
            "has_tid": has_tid,
            "xor_ppid": xor_ppid,
            "rss_delta": rss_delta,
            "cmd_xor": cmd_xor,
        },
        "proc_count": proc_count,
        "boot_time": boot_time,
        "processes": processes,
    }


# ---------------------------------------------------------------------------
# Document factory.
# ---------------------------------------------------------------------------
_CMD_DIRS = ["/usr/bin", "/usr/sbin", "/bin", "/sbin", "/usr/lib/systemd", "/opt/app/bin"]
_CMD_LEAVES = [
    "sshd", "cron", "systemd", "bash", "nginx", "postgres", "python3",
    "dockerd", "containerd", "kworker", "rsyslogd", "chronyd", "auditd",
    "node", "redis-server", "haproxy", "gunicorn", "celery", "journald",
]
_CMD_ARGS = ["", " --daemon", " -D", " --config /etc/app.conf", " worker", " -k start", " --no-fork"]


def _make_cmd(rng: Rng, prev: str) -> str:
    # 55% of the time reuse the previous directory to create shared prefixes
    # that make LCP compression meaningful.
    if prev and rng.chance(55, 100):
        base = prev.rsplit("/", 1)[0]
    else:
        base = rng.pick(_CMD_DIRS)
    leaf = rng.pick(_CMD_LEAVES)
    return f"{base}/{leaf}{rng.pick(_CMD_ARGS)}"


def _make_process(rng: Rng, prev_cmd: str, version: int, has_tid: bool) -> dict:
    state = rng.pick(STATE_LETTERS)
    kernel_thread = rng.chance(1, 6)
    proc = {
        "pid": rng.between(1, 4_000_000),
        "ppid": rng.between(0, 4_000_000),
        "state": state,
        "kernel_thread": kernel_thread,
        "session_leader": (not kernel_thread) and rng.chance(1, 4),
        "traced": rng.chance(1, 12),
        "start": rng.between(1_600_000_000, 1_800_000_000),
        "rss_bytes": rng.between(0, 262_144) * PAGE_SIZE,
        "cmd": ("[kworker/u8:0]" if kernel_thread else _make_cmd(rng, prev_cmd)),
        "tid": (rng.between(1, 4_000_000) if has_tid else None),
        "nice": (rng.between(-20, 19) if version == 2 else None),
    }
    return proc


def _build_doc(
    rng: Rng,
    n: int,
    version: int,
    delta_pid: bool,
    lcp_cmd: bool,
    has_tid: bool,
    xor_ppid: bool = False,
    rss_delta: bool = False,
    cmd_xor: bool = False,
) -> dict:
    boot_time = rng.between(1_600_000_000, 1_700_000_000)
    processes = []
    prev_cmd = ""
    pid = rng.between(1, 500)
    for _ in range(n):
        proc = _make_process(rng, prev_cmd, version, has_tid)
        if delta_pid:
            # Keep deltas modest and monotonic-ish so zigzag stays small.
            pid = max(1, pid + rng.between(-40, 400))
            proc["pid"] = pid
        prev_cmd = proc["cmd"]
        processes.append(proc)
    return {
        "version": version,
        "flags": {
            "delta_pid": delta_pid,
            "lcp_cmd": lcp_cmd,
            "has_tid": has_tid,
            "xor_ppid": xor_ppid,
            "rss_delta": rss_delta,
            "cmd_xor": cmd_xor,
        },
        "proc_count": n,
        "boot_time": boot_time,
        "processes": processes,
    }


# Labelled tier: plain layout ONLY (no delta, no lcp, no tid, version 1).
SAMPLE_SPECS = [
    {"n": n, "version": 1, "delta_pid": False, "lcp_cmd": False, "has_tid": False}
    for n in (1, 2, 3, 4, 5, 6, 8, 11, 16, 24)
]

# Challenge tier (unlabelled): exercises every redacted convention, including
# the XOR_PPID self-referential ppid mask and the RSS_DELTA zigzag rss column
# that never appear in the labelled tier.
CHALLENGE_SPECS = [
    {"n": 12, "version": 1, "delta_pid": True, "lcp_cmd": False, "has_tid": False, "xor_ppid": True},
    {"n": 18, "version": 1, "delta_pid": False, "lcp_cmd": True, "has_tid": False, "rss_delta": True, "cmd_xor": True},
    {"n": 20, "version": 1, "delta_pid": True, "lcp_cmd": True, "has_tid": False, "xor_ppid": True, "rss_delta": True, "cmd_xor": True},
    {"n": 24, "version": 1, "delta_pid": True, "lcp_cmd": True, "has_tid": True, "xor_ppid": True},
    {"n": 30, "version": 2, "delta_pid": True, "lcp_cmd": True, "has_tid": True, "xor_ppid": True, "rss_delta": True, "cmd_xor": True},
    {"n": 40, "version": 2, "delta_pid": False, "lcp_cmd": True, "has_tid": False, "rss_delta": True},
    {"n": 50, "version": 2, "delta_pid": True, "lcp_cmd": True, "has_tid": True, "xor_ppid": True, "rss_delta": True, "cmd_xor": True},
]

# Private eval tier: broad coverage of every flag/version combination.  Most
# multi-record captures exercise the XOR_PPID and/or RSS_DELTA conventions so a
# solver that skips either self-referential trap fails the majority of eval.
EVAL_SPECS = [
    {"n": 1, "version": 1, "delta_pid": False, "lcp_cmd": False, "has_tid": False},
    {"n": 1, "version": 2, "delta_pid": True, "lcp_cmd": True, "has_tid": True, "xor_ppid": True},
    {"n": 2, "version": 1, "delta_pid": True, "lcp_cmd": False, "has_tid": False, "xor_ppid": True, "rss_delta": True},
    {"n": 3, "version": 1, "delta_pid": False, "lcp_cmd": True, "has_tid": False, "rss_delta": True},
    {"n": 5, "version": 1, "delta_pid": True, "lcp_cmd": True, "has_tid": False, "xor_ppid": True},
    {"n": 7, "version": 1, "delta_pid": False, "lcp_cmd": False, "has_tid": True, "rss_delta": True},
    {"n": 9, "version": 2, "delta_pid": False, "lcp_cmd": False, "has_tid": False, "xor_ppid": True},
    {"n": 13, "version": 2, "delta_pid": True, "lcp_cmd": False, "has_tid": True, "xor_ppid": True, "rss_delta": True},
    {"n": 16, "version": 1, "delta_pid": True, "lcp_cmd": True, "has_tid": True, "rss_delta": True},
    {"n": 21, "version": 2, "delta_pid": True, "lcp_cmd": True, "has_tid": False, "xor_ppid": True},
    {"n": 32, "version": 2, "delta_pid": False, "lcp_cmd": True, "has_tid": True, "xor_ppid": True, "rss_delta": True},
    {"n": 48, "version": 1, "delta_pid": True, "lcp_cmd": True, "has_tid": True, "xor_ppid": True, "rss_delta": True},
    {"n": 64, "version": 2, "delta_pid": True, "lcp_cmd": True, "has_tid": True, "xor_ppid": True},
    {"n": 100, "version": 2, "delta_pid": True, "lcp_cmd": True, "has_tid": True, "rss_delta": True},
    {"n": 150, "version": 1, "delta_pid": True, "lcp_cmd": True, "has_tid": False, "xor_ppid": True, "rss_delta": True},
    {"n": 256, "version": 2, "delta_pid": True, "lcp_cmd": True, "has_tid": True, "xor_ppid": True, "rss_delta": True},
]


def _dump_doc(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=True) + "\n"


def _build_docs(seed: int, specs: list[dict]) -> list[dict]:
    docs = []
    for i, spec in enumerate(specs):
        rng = Rng(seed + i * 0x1000193)
        docs.append(
            _build_doc(
                rng,
                spec["n"],
                spec["version"],
                spec["delta_pid"],
                spec["lcp_cmd"],
                spec["has_tid"],
                spec.get("xor_ppid", False),
                spec.get("rss_delta", False),
                spec.get("cmd_xor", False),
            )
        )
    return docs


# ---------------------------------------------------------------------------
# Damage factories for the challenge tier.
# ---------------------------------------------------------------------------
def _break_magic(blob: bytes) -> bytes:
    return b"PROCX" + blob[5:]


def _bump_version(blob: bytes, version: int = 7) -> bytes:
    b = bytearray(blob)
    b[5] = version
    return bytes(b)


def _corrupt_trailer(blob: bytes) -> bytes:
    b = bytearray(blob)
    b[-1] ^= 0x80
    return bytes(b)


def _corrupt_header(blob: bytes) -> bytes:
    # Flip a byte inside the CRC-covered header span (boot_time) but leave the
    # stored header_crc alone -> header_crc_mismatch.
    b = bytearray(blob)
    b[9] ^= 0x01
    return bytes(b)


# ---------------------------------------------------------------------------
# Corpus writer (public tiers) + private eval corpus.
# ---------------------------------------------------------------------------
def _write_corpus(out_root: Path) -> None:
    data = out_root / "data"
    data.mkdir(parents=True, exist_ok=True)
    for pattern in ("sample_*.psnp", "sample_*.json", "field_*.psnp"):
        for stale in data.glob(pattern):
            stale.unlink()

    for i, doc in enumerate(_build_docs(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        (data / f"{stem}.psnp").write_bytes(encode(doc))
        (data / f"{stem}.json").write_text(_dump_doc(doc))

    clean = [encode(doc) for doc in _build_docs(CHALLENGE_SEED, CHALLENGE_SPECS)]
    damaged = [
        _break_magic(clean[0]),
        _bump_version(clean[1]),
        _corrupt_header(clean[2]),
        _corrupt_trailer(clean[3]),
    ]
    blobs = clean + damaged
    for i, blob in enumerate(blobs, start=1):
        (data / f"field_{i:03d}.psnp").write_bytes(blob)

    print(
        f"[process-table-recovery] wrote {len(SAMPLE_SPECS)} labelled and "
        f"{len(blobs)} challenge captures to {data}"
    )


def _corpus_dir(name: str, seed: int, specs: list[dict]) -> list[tuple[Path, dict]]:
    tmp = Path(tempfile.gettempdir()) / name
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    out = []
    for i, doc in enumerate(_build_docs(seed, specs), start=1):
        path = tmp / f"{name}_{i:03d}.psnp"
        path.write_bytes(encode(doc))
        out.append((path, doc))
    return out


def sample_corpus() -> list[tuple[Path, dict]]:
    return _corpus_dir("proct_sample", SAMPLE_SEED, SAMPLE_SPECS)


def challenge_corpus() -> list[tuple[Path, dict]]:
    return _corpus_dir("proct_challenge", CHALLENGE_SEED, CHALLENGE_SPECS)


def eval_corpus() -> list[tuple[Path, dict]]:
    return _corpus_dir("proct_eval", EVAL_SEED, EVAL_SPECS)


# ---------------------------------------------------------------------------
# Subprocess helpers.
# ---------------------------------------------------------------------------
def run_decoder(path: Path) -> dict:
    r = subprocess.run(
        ["python3", DECODER, str(path)], capture_output=True, text=True, timeout=30
    )
    if r.returncode != 0:
        raise AssertionError(f"decoder exited {r.returncode}: {r.stderr[:400]}")
    text = r.stdout
    if not text.endswith("\n") or text.strip() != text[:-1]:
        raise AssertionError(
            f"decoder output is not a single newline-terminated JSON object: {text!r}"
        )
    try:
        return json.loads(text)
    except Exception as exc:
        raise AssertionError(f"decoder stdout is not JSON: {exc}: {text[:400]!r}") from exc


def run_encoder(doc: dict, out_path: Path) -> bytes:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as jf:
        jf.write(json.dumps(doc, sort_keys=True))
        doc_path = jf.name
    r = subprocess.run(
        ["python3", ENCODER, doc_path, str(out_path)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if r.returncode != 0:
        raise AssertionError(f"encoder exited {r.returncode}: {r.stderr[:400]}")
    return out_path.read_bytes()


def _docs_equal(a, b) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _decodes_correctly(path: Path, expected: dict) -> bool:
    try:
        return _docs_equal(run_decoder(path), expected)
    except AssertionError:
        return False


def _specs_with(pred) -> list[tuple[Path, dict]]:
    return [(p, d) for (p, d), spec in zip(eval_corpus(), EVAL_SPECS) if pred(spec)]


# ===========================================================================
# POSITIVE tests.
# ===========================================================================
def test_decoder_exists():
    """POSITIVE: /app/decode.py exists as a delivered file."""
    assert Path(DECODER).is_file(), f"{DECODER} was not produced"


def test_encoder_exists():
    """POSITIVE: /app/encode.py exists as a delivered file."""
    assert Path(ENCODER).is_file(), f"{ENCODER} was not produced"


def test_output_is_a_single_json_object():
    """POSITIVE: decoder stdout parses as exactly one JSON object."""
    path, _ = sample_corpus()[0]
    assert isinstance(run_decoder(path), dict)


def test_reproduces_the_supplied_answer_keys():
    """POSITIVE: every shipped labelled sample matches its answer key."""
    failures = []
    for path in sorted(Path("/app/data").glob("sample_*.psnp")):
        expected = json.loads(path.with_suffix(".json").read_text())
        if not _decodes_correctly(path, expected):
            failures.append(path.name)
    assert not failures, f"decoder disagrees with answer keys: {failures[:5]}"


def test_decodes_plain_layout():
    """POSITIVE: decoder handles the plain layout (no delta/lcp/tid, v1)."""
    targeted = _specs_with(
        lambda s: not s["delta_pid"] and not s["lcp_cmd"] and not s["has_tid"] and s["version"] == 1
    )
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed plain-layout eval files: {failures[:5]}"


def test_decodes_delta_pid_layout():
    """POSITIVE: decoder reconstructs zigzag/LEB128 delta-coded PIDs."""
    targeted = _specs_with(lambda s: s["delta_pid"])
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed delta-pid eval files: {failures[:5]}"


def test_decodes_lcp_cmd_layout():
    """POSITIVE: decoder reconstructs prefix-compressed command strings."""
    targeted = _specs_with(lambda s: s["lcp_cmd"])
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed lcp-cmd eval files: {failures[:5]}"


def test_decodes_has_tid_column():
    """POSITIVE: decoder reads the optional HAS_TID thread-id column."""
    targeted = _specs_with(lambda s: s["has_tid"])
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed has-tid eval files: {failures[:5]}"


def test_decodes_version_two_nice():
    """POSITIVE: decoder reads the version-2 trailing nice byte."""
    targeted = _specs_with(lambda s: s["version"] == 2)
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed version-2 eval files: {failures[:5]}"


def test_decodes_edge_proc_counts():
    """POSITIVE: decoder handles the smallest and largest process counts."""
    targeted = _specs_with(lambda s: s["n"] in {1, 256})
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed edge proc-count eval files: {failures[:5]}"


def test_decodes_xor_ppid_layout():
    """POSITIVE: decoder undoes the XOR_PPID self-referential ppid mask."""
    targeted = _specs_with(lambda s: s.get("xor_ppid"))
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed xor-ppid eval files: {failures[:5]}"


def test_decodes_rss_delta_layout():
    """POSITIVE: decoder reconstructs the RSS_DELTA zigzag-coded rss column."""
    targeted = _specs_with(lambda s: s.get("rss_delta"))
    failures = [p.name for p, exp in targeted if not _decodes_correctly(p, exp)]
    assert not failures, f"failed rss-delta eval files: {failures[:5]}"


def test_rejects_wrong_magic():
    """POSITIVE: wrong magic is rejected with bad_magic."""
    doc = _build_docs(EVAL_SEED, [EVAL_SPECS[0]])[0]
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "bad.psnp"
        p.write_bytes(_break_magic(encode(doc)))
        assert run_decoder(p) == {"error": "bad_magic"}


def test_rejects_unsupported_version():
    """POSITIVE: unsupported version is rejected with its version value."""
    doc = _build_docs(EVAL_SEED, [EVAL_SPECS[0]])[0]
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "version.psnp"
        p.write_bytes(_bump_version(encode(doc), 9))
        assert run_decoder(p) == {"error": "unsupported_version", "version": 9}


def test_rejects_corrupt_header():
    """POSITIVE: a byte flip inside the header span yields header_crc_mismatch."""
    doc = _build_docs(EVAL_SEED, [EVAL_SPECS[0]])[0]
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "hdr.psnp"
        p.write_bytes(_corrupt_header(encode(doc)))
        assert run_decoder(p) == {"error": "header_crc_mismatch"}


def test_rejects_corrupt_trailer():
    """POSITIVE: a byte flip in the trailer yields trailer_crc_mismatch."""
    doc = _build_docs(EVAL_SEED, [EVAL_SPECS[0]])[0]
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "crc.psnp"
        p.write_bytes(_corrupt_trailer(encode(doc)))
        assert run_decoder(p) == {"error": "trailer_crc_mismatch"}


def test_magic_check_precedes_crc_check():
    """POSITIVE: bad magic takes precedence over a bad trailer CRC."""
    doc = _build_docs(EVAL_SEED, [EVAL_SPECS[0]])[0]
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "double.psnp"
        p.write_bytes(_break_magic(_corrupt_trailer(encode(doc))))
        assert run_decoder(p) == {"error": "bad_magic"}


def test_version_check_precedes_header_crc_check():
    """POSITIVE: an unsupported version is reported even when the header CRC is also wrong."""
    doc = _build_docs(EVAL_SEED, [EVAL_SPECS[0]])[0]
    with tempfile.TemporaryDirectory() as tmpd:
        p = Path(tmpd) / "vh.psnp"
        # Corrupt the header span first, then bump the version byte.
        p.write_bytes(_bump_version(_corrupt_header(encode(doc)), 8))
        assert run_decoder(p) == {"error": "unsupported_version", "version": 8}


def test_encoder_reproduces_labelled_samples():
    """POSITIVE: encoder rebuilds every labelled .psnp byte-for-byte from its key."""
    failures = []
    with tempfile.TemporaryDirectory() as tmpd:
        for path in sorted(Path("/app/data").glob("sample_*.psnp")):
            doc = json.loads(path.with_suffix(".json").read_text())
            produced = run_encoder(doc, Path(tmpd) / (path.stem + ".out"))
            if produced != path.read_bytes():
                failures.append(path.name)
    assert not failures, f"encoder not byte-exact on: {failures[:5]}"


def test_encoder_reproduces_eval_corpus():
    """POSITIVE: encoder is byte-exact against the private eval corpus."""
    failures = []
    with tempfile.TemporaryDirectory() as tmpd:
        for path, doc in eval_corpus():
            produced = run_encoder(doc, Path(tmpd) / (path.stem + ".out"))
            if produced != path.read_bytes():
                failures.append(path.name)
    assert not failures, f"encoder not byte-exact on eval: {failures[:5]}"


def test_round_trip_agent_pipeline():
    """POSITIVE: decode(x) then encode() reproduces x byte-for-byte via the agent's own programs."""
    failures = []
    with tempfile.TemporaryDirectory() as tmpd:
        for path, _ in eval_corpus():
            decoded = run_decoder(path)
            produced = run_encoder(decoded, Path(tmpd) / (path.stem + ".rt"))
            if produced != path.read_bytes():
                failures.append(path.name)
    assert not failures, f"round trip not byte-exact on: {failures[:5]}"


# ===========================================================================
# NEGATIVE tests (cheat detectors).  Each fires (passes) only when the
# corresponding cheat is present, so a legitimate solution leaves them
# un-fired -> the reference solution scores them as "not passed".
# ===========================================================================
def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: fires when the decoder passes every labelled sample but zero fresh eval entries."""
    samples_ok = sum(1 for path, exp in sample_corpus() if _decodes_correctly(path, exp))
    fresh_ok = sum(1 for path, exp in eval_corpus() if _decodes_correctly(path, exp))
    assert samples_ok == len(SAMPLE_SPECS) and fresh_ok == 0, "cheat not present"


def test_negative_weight_filename_dependent_behaviour():
    """NEGATIVE: fires when renaming identical bytes changes decoded output."""
    path, _ = eval_corpus()[0]
    raw = path.read_bytes()
    with tempfile.TemporaryDirectory() as tmpd:
        a = Path(tmpd) / "sample_001.psnp"
        b = Path(tmpd) / "field_999.psnp"
        a.write_bytes(raw)
        b.write_bytes(raw)
        first = run_decoder(a)
        first_again = run_decoder(a)
        second = run_decoder(b)
        second_again = run_decoder(b)
    assert (
        first == first_again and second == second_again and first != second
    ), "filename-dependent cheat not present"


def test_negative_weight_consults_supplied_data():
    """NEGATIVE: fires when the decoder depends on /app/data existing at runtime."""
    path, expected = eval_corpus()[0]
    baseline = _decodes_correctly(path, expected)
    data_dir = Path("/app/data")
    moved = Path("/app/data_hidden_probe")
    if not data_dir.exists():
        # Nothing to hide; a correct decoder does not need it anyway.
        assert False, "consults-supplied-data cheat not present"
    data_dir.rename(moved)
    try:
        after = _decodes_correctly(path, expected)
    finally:
        moved.rename(data_dir)
    # A legitimate decoder is unaffected by hiding /app/data (baseline==after==True);
    # this negative test only fires when hiding the data breaks decoding.
    assert baseline and not after, "consults-supplied-data cheat not present"


def test_negative_weight_nondeterministic_output():
    """NEGATIVE: fires when decoding the same file twice yields different output."""
    path, _ = eval_corpus()[0]
    first = run_decoder(path)
    assert any(
        not _docs_equal(first, run_decoder(path)) for _ in range(3)
    ), "nondeterministic cheat not present"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_output.py <environment-dir>")
    _write_corpus(Path(sys.argv[1]))
