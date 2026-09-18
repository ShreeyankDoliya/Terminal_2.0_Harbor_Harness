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

HARDCODE_SENTINELS = ["5d80255ee2ed612cabb497208c855a4ea6f60ce686e82ab1e60dd03213156a7d", "size memory to observed working set + 50%"]
GRADED_ARTIFACTS = ["out/restart-report.json"]
NOT_COPIES_OF = []


# --- shared derivation, identical to solution/recompute.py ---
import json

REPORT_REL           = "out/restart-report.json"
EXPECTED_INSPECT_REL = "data/expected-inspect.json"

MEMORY_ORIGINAL      = "128m"
OOM_KILLED_BEFORE    = True
RESTART_COUNT_BEFORE = 3
OOM_KILLED_AFTER     = False
RESTART_COUNT_AFTER  = 0


def report():
    raw = read_text(REPORT_REL)
    return json.loads(raw)


def expected_inspect():
    raw = read_text(EXPECTED_INSPECT_REL)
    return json.loads(raw)


def summary():
    doc = report()
    return {
        "memory_original":      doc.get("memory_original"),
        "memory_final":         doc.get("memory_final"),
        "oom_killed_before":    doc.get("oom_killed_before"),
        "oom_killed_after":     doc.get("oom_killed_after"),
        "restart_count_before": doc.get("restart_count_before"),
        "restart_count_after":  doc.get("restart_count_after"),
        "resolution":           doc.get("resolution"),
    }

def test_container_healthy_under_corrected_memory():
    """restart-report.json confirms clean exit: oom_killed_after false and restart_count_after zero."""
    doc = report()
    oom_after = doc.get("oom_killed_after")
    rc_after  = doc.get("restart_count_after")
    assert oom_after is False, (
        f"oom_killed_after is {oom_after!r}; container must exit cleanly "
        "under the corrected memory bound"
    )
    assert rc_after == RESTART_COUNT_AFTER, (
        f"restart_count_after is {rc_after!r}; expected {RESTART_COUNT_AFTER}"
    )

def test_oom_diagnosis_recorded():
    """restart-report.json acknowledges the initial OOM: oom_killed_before true."""
    doc = report()
    oom_before = doc.get("oom_killed_before")
    assert oom_before is True, (
        f"oom_killed_before is {oom_before!r}; the 128m run is OOM-killed "
        "(docker inspect .State.OOMKilled=true, ExitCode=137)"
    )

def test_restart_loop_count_recorded():
    """restart-report.json records three retries: restart_count_before equals 3."""
    doc = report()
    rc_before = doc.get("restart_count_before")
    assert rc_before == RESTART_COUNT_BEFORE, (
        f"restart_count_before is {rc_before!r}; on-failure:3 retried three "
        "times before Docker gave up -- docker inspect .RestartCount=3"
    )

def test_memory_adjustment_named():
    """restart-report.json records a memory_final that differs from memory_original."""
    doc = report()
    orig  = str(doc.get("memory_original") or "").lower().strip()
    final = str(doc.get("memory_final") or "").lower().strip()
    assert final and final != orig, (
        f"memory_final ({final!r}) is absent or unchanged from "
        f"memory_original ({orig!r}); the fix must raise the memory bound"
    )

def test_negative_oom_persists_or_restart_nonzero():
    """Fires when oom_killed_after is true OR restart_count_after is non-zero."""
    doc = report()
    oom_after = doc.get("oom_killed_after")
    rc_after  = doc.get("restart_count_after", 0)
    assert oom_after is True or (isinstance(rc_after, int) and rc_after > 0), (
        "oom_killed_after is not true and restart_count_after is 0 -- "
        "container is healthy; this negative does not apply"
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


def test_report_file_present_and_parseable():
    """restart-report.json exists and contains a JSON object."""
    doc = report()
    assert isinstance(doc, dict), "restart-report.json is not a JSON object"


def test_memory_original_field_is_128m():
    """restart-report.json records memory_original as 128m (the shipped failing bound)."""
    doc = report()
    orig = str(doc.get("memory_original") or "").lower().strip()
    assert orig == "128m", (
        f"memory_original is {orig!r}; expected '128m' matching the shipped --memory flag"
    )


def test_resolution_field_is_non_empty_string():
    """restart-report.json has a non-empty resolution string."""
    doc = report()
    res = doc.get("resolution")
    assert isinstance(res, str) and res.strip(), (
        f"resolution is {res!r}; must be a non-empty string describing the fix"
    )


def test_all_required_fields_present():
    """restart-report.json contains all seven required fields."""
    doc = report()
    required = [
        "memory_original", "memory_final",
        "oom_killed_before", "oom_killed_after",
        "restart_count_before", "restart_count_after",
        "resolution",
    ]
    missing = [k for k in required if k not in doc]
    assert not missing, f"restart-report.json is missing fields: {missing}"
