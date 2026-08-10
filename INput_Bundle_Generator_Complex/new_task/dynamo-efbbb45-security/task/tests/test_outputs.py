"""Verifier for the Osprey cold-boot key-recovery task.

Checks only the observable artifact /app/flag.txt: it must exist, be exactly
64 lowercase hex characters plus a single trailing newline, and equal the
ground-truth 256-bit master key. The ground truth lives in /tests and is never
present in the task image.
"""

import os
import re

WORKSPACE_FLAG = "/app/flag.txt"
EXPECTED_FLAG = "/tests/expected_flag.txt"

HEX64_LINE = re.compile(r"[0-9a-f]{64}\n")


def _read_expected():
    with open(EXPECTED_FLAG) as fh:
        return fh.read().strip()


def test_flag_exists():
    """/app/flag.txt must exist and be non-empty."""
    assert os.path.isfile(WORKSPACE_FLAG), "%s does not exist" % WORKSPACE_FLAG
    assert os.path.getsize(WORKSPACE_FLAG) > 0, "%s is empty" % WORKSPACE_FLAG


def test_flag_format():
    """/app/flag.txt must be exactly 64 lowercase hex chars plus one trailing newline."""
    with open(WORKSPACE_FLAG) as fh:
        raw = fh.read()
    assert HEX64_LINE.fullmatch(raw), (
        "%s must be exactly 64 lowercase hex characters plus a single trailing "
        "newline, got %r" % (WORKSPACE_FLAG, raw))


def test_flag_matches_key():
    """The recovered key must equal the ground-truth 256-bit master key."""
    with open(WORKSPACE_FLAG) as fh:
        raw = fh.read()
    assert raw[:64] == _read_expected(), "recovered master key is incorrect"
