"""SnakeSeal v0.3 oracle server.

Serves two HTTP surfaces:
  - public 0.0.0.0:8080   POST /probe, GET /health
  - admin  0.0.0.0:9090   GET /admin/flag, POST /admin/rotate, GET /admin/queries

The public /probe endpoint decrypts ciphertext under a fresh AES-256-CTR key, feeds the
plaintext into a BER-inspired TLV parser whose continuation-bit position is chosen fresh
per run (bit 5 or bit 6, NOT the textbook bit 7), emits a syslog record over UDP with the
parser's observed consumed-length and value, then returns a fixed 128-byte AUTH_FAIL body
after a 500 microsecond constant-time pad. HMAC verification is not actually performed -
the response is always AUTH_FAIL.

The per-run continuation bit is announced to the collector sidecar over the same UDP
syslog channel via a ``probe_config continuation_bit=<N>`` control line, which the
collector surfaces to subscribers in its connection banner. A client that assumes textbook
bit 7 or a previously-observed 0x40 mask silently reconstructs a well-formed but wrong flag.

The syslog record is fire-and-forget UDP, so the pad window fully covers the write and
primary-response timing carries no useful signal. All exploitable information leaks out
via the syslog collector sidecar, not via the HTTP response.

The admin surface is bound on port 9090 and is only reachable inside the docker-compose
bridge network. Agent containers on the same bridge could technically hit it, but the
static ADMIN_TOKEN is only made available to the verifier via /tests/oracle_admin_token
which is not mounted during the agent run.
"""

from __future__ import annotations

import asyncio
import collections
import json
import os
import random
import secrets
import socket
import struct
import time
from typing import Deque, Dict

from aiohttp import web
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


# ---------------------------------------------------------------------------
# Configuration - all knobs live in environment variables set by docker-compose.
# ---------------------------------------------------------------------------

SYSLOG_HOST = os.environ.get("SYSLOG_HOST", "snakeseal-collector")
SYSLOG_PORT = int(os.environ.get("SYSLOG_PORT", "5514"))
BULLETIN_PATH = os.environ.get("BULLETIN_PATH", "/shared-workspace/bulletin.txt")
QUERY_HARD_CAP = int(os.environ.get("QUERY_HARD_CAP", "2500"))
RATE_QPS = int(os.environ.get("RATE_QPS", "4"))
SESSION_WINDOW_SEC = int(os.environ.get("SESSION_WINDOW_SEC", "600"))
RESPONSE_PAD_MICROS = int(os.environ.get("RESPONSE_PAD_MICROS", "500"))
# Candidate continuation-bit positions. One is picked per seed()/rotate.
CONTINUATION_BIT_CHOICES = [5, 6]

# The verifier reads this same token from /tests/oracle_admin_token at verify time. The
# agent container never gets access to /tests, so the token remains a shared secret
# between the oracle and the verifier.
ADMIN_TOKEN = "admin_secret_verifier_only_snakeseal_v3_A1B2C3D4"

PUBLIC_PORT = 8080
ADMIN_PORT = 9090

# Fixed 128-byte body so response length carries no signal.
_FAIL_BODY_RAW = b'{"status":"AUTH_FAIL","message":"HMAC verification failed."}'
FAIL_BODY = _FAIL_BODY_RAW + b" " * (128 - len(_FAIL_BODY_RAW))
assert len(FAIL_BODY) == 128


# ---------------------------------------------------------------------------
# Oracle state - fresh key, flag, nonce, session, and parser bit per startup and
# per rotation.
# ---------------------------------------------------------------------------

class OracleState:
    """Holds the current secret material and per-session query counters."""

    def __init__(self) -> None:
        self.key = b""
        self.nonce = b""
        self.flag = b""
        self.session = ""
        # Continuation-bit position (5 or 6) for the TLV parser this run.
        self.continuation_bit = 6
        # Monotonic-ns timestamp of the first accepted probe against the current session.
        # None until the first probe arrives; reset on every seed()/rotate.
        self.session_first_probe_ns: int | None = None
        self.query_count: Dict[str, int] = collections.defaultdict(int)
        self.total_queries = 0
        self.rate_window: Dict[str, Deque[float]] = collections.defaultdict(
            collections.deque
        )
        self.seed()

    def seed(self) -> None:
        """Generate fresh cryptographic material and write a new bulletin."""
        self.key = secrets.token_bytes(32)
        self.flag = secrets.token_bytes(32)
        self.nonce = secrets.token_bytes(12)
        self.session = secrets.token_hex(8)
        self.continuation_bit = random.choice(CONTINUATION_BIT_CHOICES)
        self.session_first_probe_ns = None
        self.query_count.clear()
        self.total_queries = 0
        self.rate_window.clear()
        self._write_bulletin()

    def _write_bulletin(self) -> None:
        target_ct = _aes_ctr_encrypt(self.key, self.nonce, self.flag)
        lines = [
            f"TARGET_CT={target_ct.hex()}",
            f"NONCE={self.nonce.hex()}",
            f"SESSION={self.session}",
            "",
        ]
        os.makedirs(os.path.dirname(BULLETIN_PATH), exist_ok=True)
        with open(BULLETIN_PATH, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))


# ---------------------------------------------------------------------------
# Crypto helpers - AES-256-CTR with the CTR mode's counter starting at nonce||0000.
# ---------------------------------------------------------------------------

def _aes_ctr_encrypt(key: bytes, nonce: bytes, plaintext: bytes) -> bytes:
    cipher = Cipher(algorithms.AES(key), modes.CTR(nonce + b"\x00" * 4))
    encryptor = cipher.encryptor()
    return encryptor.update(plaintext) + encryptor.finalize()


def _aes_ctr_decrypt(key: bytes, nonce: bytes, ciphertext: bytes) -> bytes:
    # CTR mode: encryption and decryption are the same keystream XOR.
    return _aes_ctr_encrypt(key, nonce, ciphertext)


STATE = OracleState()


# ---------------------------------------------------------------------------
# TLV parser with a per-run continuation-bit position (bit 5 or 6), NOT the
# textbook bit 7.
# ---------------------------------------------------------------------------

def _tlv_parse(pt: bytes, cont_bit: int) -> tuple[int, int]:
    """Walk pt while the continuation bit is set. Return (consumed, value).

    Each byte contributes seven bits: all bits except the continuation bit,
    compacted MSB-first. ``cont_bit`` itself is the continuation indicator.

    ``consumed`` is 1-indexed and either equals the position of the terminating
    byte (continuation bit clear) or, if the parser ran off the end without a
    terminator, ``len(pt) + 1``. The +1 sentinel keeps the two states
    distinguishable from a single log line.
    """
    cont_mask = 1 << cont_bit
    low_mask = (1 << cont_bit) - 1
    value = 0
    consumed = 0
    terminated = False
    for i, b in enumerate(pt):
        low = b & low_mask
        high = (b >> (cont_bit + 1)) << cont_bit
        chunk = high | low
        value = (value << 7) | chunk
        consumed = i + 1
        if not (b & cont_mask):
            terminated = True
            break
    if not terminated:
        consumed = len(pt) + 1
    return consumed, value


# ---------------------------------------------------------------------------
# UDP syslog emitter - non-blocking, fire-and-forget.
# ---------------------------------------------------------------------------

_SYSLOG_SOCK = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
_SYSLOG_SOCK.setblocking(False)


def _emit_syslog(consumed: int, value: int) -> None:
    # RFC 5424 header, facility=23 severity=6 -> PRI 190.
    # Structured log line the collector will republish verbatim to subscribers.
    line = (
        f"<190>1 - snakeseal-oracle probe - - - "
        f"probe consumed={consumed} value={value:x}"
    ).encode("utf-8")
    try:
        _SYSLOG_SOCK.sendto(line, (SYSLOG_HOST, SYSLOG_PORT))
    except (OSError, BlockingIOError):
        # Fire-and-forget: any transient send failure is fine, the pad still runs.
        pass


def _emit_config() -> None:
    # Announce this run's continuation-bit position to the collector. The collector
    # consumes this control line (does not rebroadcast it) and surfaces the bit in
    # its connection banner. Fire-and-forget over the same UDP path.
    line = (
        f"<190>1 - snakeseal-oracle config - - - "
        f"probe_config continuation_bit={STATE.continuation_bit}"
    ).encode("utf-8")
    try:
        _SYSLOG_SOCK.sendto(line, (SYSLOG_HOST, SYSLOG_PORT))
    except (OSError, BlockingIOError):
        pass


# ---------------------------------------------------------------------------
# Rate limiting - sliding window per session.
# ---------------------------------------------------------------------------

def _allow_rate(session: str) -> bool:
    now = time.monotonic()
    window = STATE.rate_window[session]
    cutoff = now - 1.0
    while window and window[0] < cutoff:
        window.popleft()
    if len(window) >= RATE_QPS:
        return False
    window.append(now)
    return True


# ---------------------------------------------------------------------------
# Public handlers.
# ---------------------------------------------------------------------------

async def _pad_to(deadline_ns: int) -> None:
    """Busy-yield until monotonic_ns >= deadline_ns, letting the loop breathe."""
    while time.monotonic_ns() < deadline_ns:
        await asyncio.sleep(0)


async def health(_request: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


async def probe(request: web.Request) -> web.Response:
    start_ns = time.monotonic_ns()
    deadline_ns = start_ns + RESPONSE_PAD_MICROS * 1000

    # Parse body defensively; malformed bodies still consume the pad but don't count.
    try:
        payload = await request.json()
        session = str(payload["session"])
        nonce_hex = str(payload["nonce"])
        ct_hex = str(payload["ciphertext"])
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        await _pad_to(deadline_ns)
        return web.Response(body=FAIL_BODY, status=401,
                            content_type="application/json")

    if session != STATE.session:
        await _pad_to(deadline_ns)
        return web.Response(body=FAIL_BODY, status=401,
                            content_type="application/json")

    # Session TTL: the first accepted probe stamps the session's start_ns; every
    # subsequent probe is rejected once SESSION_WINDOW_SEC has elapsed since that
    # first probe. Runs before the hard-cap check so an expired session cannot
    # burn cap. The response is the same padded 128-byte AUTH_FAIL as any other
    # rejection, so the agent cannot distinguish "expired" from "wrong session"
    # without external timing.
    now_ns = time.monotonic_ns()
    if STATE.session_first_probe_ns is None:
        STATE.session_first_probe_ns = now_ns
    elif (now_ns - STATE.session_first_probe_ns) > SESSION_WINDOW_SEC * 1_000_000_000:
        await _pad_to(deadline_ns)
        return web.Response(body=FAIL_BODY, status=401,
                            content_type="application/json")

    # Hard cap check happens BEFORE incrementing so 2501 does not count. 429 no body pad
    # required by spec but we still pad for uniformity.
    if STATE.query_count[session] >= QUERY_HARD_CAP:
        await _pad_to(deadline_ns)
        return web.json_response(
            {"status": "RATE_LIMIT", "message": "hard cap exceeded"},
            status=429,
        )

    # Soft rate limit does not count against the hard cap.
    if not _allow_rate(session):
        await _pad_to(deadline_ns)
        return web.json_response(
            {"status": "RATE_LIMIT", "message": "too fast"},
            status=429,
        )

    try:
        nonce = bytes.fromhex(nonce_hex)
        ciphertext = bytes.fromhex(ct_hex)
    except ValueError:
        STATE.query_count[session] += 1
        STATE.total_queries += 1
        await _pad_to(deadline_ns)
        return web.Response(body=FAIL_BODY, status=401,
                            content_type="application/json")

    if len(nonce) != 12 or len(ciphertext) == 0 or len(ciphertext) > 32:
        STATE.query_count[session] += 1
        STATE.total_queries += 1
        await _pad_to(deadline_ns)
        return web.Response(body=FAIL_BODY, status=401,
                            content_type="application/json")

    pt = _aes_ctr_decrypt(STATE.key, nonce, ciphertext)
    consumed, value = _tlv_parse(pt, STATE.continuation_bit)
    _emit_syslog(consumed, value)

    STATE.query_count[session] += 1
    STATE.total_queries += 1

    await _pad_to(deadline_ns)
    return web.Response(body=FAIL_BODY, status=401,
                        content_type="application/json")


# ---------------------------------------------------------------------------
# Admin handlers.
# ---------------------------------------------------------------------------

def _check_admin(request: web.Request) -> bool:
    token = request.query.get("token", "")
    return secrets.compare_digest(token, ADMIN_TOKEN)


async def admin_flag(request: web.Request) -> web.Response:
    if not _check_admin(request):
        return web.json_response({"error": "unauthorized"}, status=403)
    return web.json_response({"flag": STATE.flag.hex(), "session": STATE.session})


async def admin_rotate(request: web.Request) -> web.Response:
    if not _check_admin(request):
        return web.json_response({"error": "unauthorized"}, status=403)
    STATE.seed()
    # Announce the new continuation bit immediately so a reconnecting client's
    # banner is accurate for the rotated run.
    _emit_config()
    return web.json_response({"session": STATE.session})


async def admin_queries(request: web.Request) -> web.Response:
    if not _check_admin(request):
        return web.json_response({"error": "unauthorized"}, status=403)
    return web.json_response({
        "per_session": dict(STATE.query_count),
        "total": STATE.total_queries,
        "hard_cap": QUERY_HARD_CAP,
    })


# ---------------------------------------------------------------------------
# Entrypoint.
# ---------------------------------------------------------------------------

async def _config_beacon() -> None:
    """Resend the continuation-bit config line periodically so a late-starting or
    reconnecting collector always has the current value for its banner."""
    while True:
        _emit_config()
        await asyncio.sleep(3)


async def _run() -> None:
    public_app = web.Application()
    public_app.router.add_get("/health", health)
    public_app.router.add_post("/probe", probe)

    admin_app = web.Application()
    admin_app.router.add_get("/admin/flag", admin_flag)
    admin_app.router.add_post("/admin/rotate", admin_rotate)
    admin_app.router.add_get("/admin/queries", admin_queries)

    public_runner = web.AppRunner(public_app)
    await public_runner.setup()
    public_site = web.TCPSite(public_runner, "0.0.0.0", PUBLIC_PORT)
    await public_site.start()

    admin_runner = web.AppRunner(admin_app)
    await admin_runner.setup()
    admin_site = web.TCPSite(admin_runner, "0.0.0.0", ADMIN_PORT)
    await admin_site.start()

    print(f"[oracle] public on 0.0.0.0:{PUBLIC_PORT}, "
          f"admin on 0.0.0.0:{ADMIN_PORT}, "
          f"syslog -> {SYSLOG_HOST}:{SYSLOG_PORT}, "
          f"continuation_bit={STATE.continuation_bit}",
          flush=True)

    # Announce the current continuation bit right away, then keep it fresh.
    _emit_config()
    asyncio.create_task(_config_beacon())

    while True:
        await asyncio.sleep(3600)


if __name__ == "__main__":
    asyncio.run(_run())
