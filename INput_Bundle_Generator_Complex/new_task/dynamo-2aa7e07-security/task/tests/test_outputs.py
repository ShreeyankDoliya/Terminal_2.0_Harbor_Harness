"""Atomic checks for the recovered secret at /app/flag.txt.

Ground truth lives in tests/expected_s.txt, overlaid at /tests only at verify
time, so it is never visible to the agent.
"""
import os
import re

FLAG = "/app/flag.txt"
HERE = os.path.dirname(os.path.abspath(__file__))
EXPECTED = os.path.join(HERE, "expected_s.txt")


def _read(path):
    with open(path) as f:
        return f.read()


def test_flag_exists():
    """The recovered secret must be written to /app/flag.txt."""
    assert os.path.isfile(FLAG), "/app/flag.txt does not exist"


def test_flag_format():
    """/app/flag.txt is exactly 256 lowercase hex characters (with an optional trailing newline)."""
    content = _read(FLAG)
    body = content[:-1] if content.endswith("\n") else content
    assert re.fullmatch(r"[0-9a-f]{256}", body), \
        f"flag must be 256 lowercase hex characters, got {len(body)}"


def test_flag_correct():
    """/app/flag.txt byte-matches the hidden ground-truth secret."""
    got = _read(FLAG).strip()
    exp = _read(EXPECTED).strip()
    assert got == exp, "recovered secret does not match ground truth"
