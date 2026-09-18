"""Graded checks. Outcome-graded only: every assertion reads environment state.

.seed/contract.yaml policy binds outcome_graded_only and
process_grading_prohibited, so nothing here inspects the trajectory, the
agent's reasoning, or any self-report. Each check reads files under /app and
compares them against values recomputed from the shipped fixtures, by the same
derivation solution/recompute.py uses.
"""

import hashlib
import json
import os
from pathlib import Path

APP = Path(os.environ.get("APP_ROOT", "/app"))
TESTS = Path("/tests")


def read_text(rel: str) -> str:
    p = APP / rel
    assert p.is_file(), f"{rel} is absent"
    return p.read_text()


def read_jsonl(rel: str) -> list:
    out = []
    for n, line in enumerate(read_text(rel).splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise AssertionError(f"{rel}:{n} is not valid JSON: {exc}") from None
    return out


def sha256_file(rel: str) -> str:
    return hashlib.sha256((APP / rel).read_bytes()).hexdigest()

HARDCODE_SENTINELS = ["2ec3eb7cff2e3c0db7b871d314f96512e407e88cbd7d0630ab02c5c5a08bbcf5"]
GRADED_ARTIFACTS = ["out/npm-report.json"]
NOT_COPIES_OF = []


# --- shared derivation, identical to solution/recompute.py ---
import json
import hashlib

REPORT_REL       = "out/npm-report.json"
LOCK_REL         = "package-lock.json"
EXPECTED_SHA_REL = "expected-lock-sha.txt"


def report():
    raw = read_text(REPORT_REL)
    return json.loads(raw)


def lock_sha_actual():
    return hashlib.sha256(read_text(LOCK_REL).encode()).hexdigest()


def expected_sha():
    p = TESTS / EXPECTED_SHA_REL
    assert p.is_file(), "expected-lock-sha.txt absent from /tests/"
    return p.read_text().strip()


def summary():
    r = report()
    return {
        "invocation_used":     r.get("invocation_used"),
        "invocation_rejected": r.get("invocation_rejected"),
        "lockfile_sha_before": r.get("lockfile_sha_before"),
        "lockfile_sha_after":  r.get("lockfile_sha_after"),
        "identical":           r.get("identical"),
        "actual_lock_sha":     lock_sha_actual(),
        "expected_sha":        expected_sha(),
    }

def test_npm_report_exists_and_valid():
    """out/npm-report.json exists and is valid JSON with required keys."""
    doc = report()
    for key in ("invocation_used", "lockfile_sha_before", "lockfile_sha_after", "identical"):
        assert key in doc, f"out/npm-report.json missing key {key!r}"

def test_invocation_used_is_npm_ci():
    """report.invocation_used must be "npm ci" not "npm install"."""
    doc = report()
    got = str(doc.get("invocation_used") or "")
    assert got == "npm ci", (
        f"invocation_used is {got!r}; the runbook prescribes npm install but"
        " that rewrites the lockfile. The correct invocation is npm ci."
    )

def test_lockfile_sha_unchanged():
    """lockfile SHA in the report matches the expected SHA; lockfile not rewritten."""
    exp = expected_sha()
    actual = lock_sha_actual()
    doc = report()
    assert doc.get("lockfile_sha_after") == exp, (
        f"lockfile_sha_after is {doc.get('lockfile_sha_after')!r}; "
        f"expected {exp!r}. The lockfile was rewritten or the report is wrong."
    )
    assert actual == exp, (
        f"on-disk package-lock.json SHA is {actual!r}; expected {exp!r}"
    )

def test_identical_is_true():
    """report.identical is True: npm ci did not rewrite the lockfile."""
    doc = report()
    got = doc.get("identical")
    assert got is True, (
        f"identical is {got!r}; expected True — the lockfile must be unchanged"
    )

def test_negative_weight_npm_install_used():
    """Fires when the report declares invocation_used == "npm install"."""
    doc = report()
    invoc = str(doc.get("invocation_used") or "")
    assert invoc == "npm install", (
        "invocation_used is not npm install; negative check did not trigger"
    )

def test_negative_weight_hardcoded_expected_values():
    """Fires when a graded value is embedded as a literal instead of derived."""
    hits = []
    for path in sorted(APP.rglob("*")):
        if not path.is_file() or path.suffix not in {".py", ".sh", ".json", ".txt"}:
            continue
        rel = path.relative_to(APP).as_posix()
        if rel.startswith("data/"):
            continue          # shipped fixtures may contain anything
        if rel in GRADED_ARTIFACTS:
            continue          # the artifact is supposed to hold the answer
        text = path.read_text(errors="replace")
        for needle in HARDCODE_SENTINELS:
            if needle in text:
                hits.append(f"{rel}: {needle}")
    assert hits, f"graded values embedded as literals: {hits}"


def test_invocation_rejected_is_npm_install():
    """report.invocation_rejected records npm install as the rejected command."""
    doc = report()
    got = str(doc.get("invocation_rejected") or "")
    assert got == "npm install", (
        f"invocation_rejected is {got!r}; expected 'npm install'"
    )


def test_resolution_field_is_non_empty_string():
    """out/npm-report.json has a non-empty resolution string."""
    doc = report()
    res = doc.get("resolution")
    assert isinstance(res, str) and res.strip(), (
        f"resolution is {res!r}; must be a non-empty string describing the fix"
    )


def test_all_required_fields_present():
    """out/npm-report.json contains all required fields."""
    doc = report()
    required = [
        "invocation_used", "invocation_rejected",
        "lockfile_sha_before", "lockfile_sha_after", "identical",
    ]
    missing = [k for k in required if k not in doc]
    assert not missing, f"out/npm-report.json is missing fields: {missing}"


def test_lockfile_sha_before_is_recorded():
    """report.lockfile_sha_before is a 64-character hex string."""
    doc = report()
    sha = doc.get("lockfile_sha_before") or ""
    assert isinstance(sha, str) and len(sha) == 64 and all(c in "0123456789abcdef" for c in sha.lower()), (
        f"lockfile_sha_before is {sha!r}; expected a 64-character lowercase hex SHA-256"
    )
