"""Verifier for the Halyard key-recovery task.

Checks the single required artifact, /app/flag.txt, against the relay's true root
attestation private key. The ground truth lives only in tests/ (overlaid at /tests at
verify time) and is never present in the agent's image. Grading is a byte-exact compare:
any correct recovery, by any method, produces this exact value, and nothing else passes.
"""
import re
from pathlib import Path

FLAG = Path("/app/flag.txt")
EXPECTED = Path("/tests/expected_root.txt")

# Exactly 64 lowercase hex characters followed by a single trailing newline. fullmatch is
# used deliberately: Python's `$` also matches just before a trailing newline, so a regex
# anchored with `$` would wrongly accept a value with a second newline.
HEX64_LINE = re.compile(r"[0-9a-f]{64}\n")


def _expected_root_hex():
    return EXPECTED.read_text().strip()


def test_flag_exists():
    """The recovered root attestation key must be written to /app/flag.txt."""
    assert FLAG.is_file(), "expected /app/flag.txt to exist"


def test_flag_format():
    """/app/flag.txt must be exactly 64 lowercase hex chars + a single trailing newline."""
    raw = FLAG.read_text()
    assert HEX64_LINE.fullmatch(raw), (
        "flag must be exactly 64 lowercase hex characters plus a single trailing "
        "newline, got {!r}".format(raw)
    )


def test_flag_matches_root_key():
    """The value in /app/flag.txt must equal Halyard's root attestation private key."""
    raw = FLAG.read_text()
    assert HEX64_LINE.fullmatch(raw), "bad flag format: {!r}".format(raw)
    assert raw[:64] == _expected_root_hex(), (
        "recovered key does not match the root attestation private key"
    )
