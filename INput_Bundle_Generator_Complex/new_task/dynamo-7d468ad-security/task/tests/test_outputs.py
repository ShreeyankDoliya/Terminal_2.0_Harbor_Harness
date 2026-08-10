"""Verifier: grade the agent's recovered AES-128 key at /app/flag.txt.

Ground truth (tests/expected_key.txt) is overlaid at /tests only at verify time, so it
is never visible to the agent. Each test checks one requirement stated in instruction.md.
"""
import os
import re

FLAG = "/app/flag.txt"
EXPECTED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "expected_key.txt")


def _read_flag():
    with open(FLAG) as f:
        return f.read()


def test_flag_file_exists():
    """The agent must produce the output file /app/flag.txt."""
    assert os.path.isfile(FLAG), f"{FLAG} does not exist"


def test_flag_format_is_32_lowercase_hex():
    """The file must contain exactly 32 lowercase hex characters (the 16 key bytes)."""
    content = _read_flag()
    assert re.fullmatch(r"[0-9a-f]{32}\n?", content), (
        f"expected 32 lowercase hex chars + optional newline, got {content!r}"
    )


def test_recovered_key_matches_ground_truth():
    """The recovered key must byte-for-byte equal the true key (exact, no tolerance)."""
    recovered = bytes.fromhex(_read_flag().strip())
    with open(EXPECTED) as f:
        expected = bytes.fromhex(f.read().strip())
    assert len(recovered) == 16, f"key must be 16 bytes, got {len(recovered)}"
    assert recovered == expected, "recovered key does not match the true key"
