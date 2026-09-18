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

HARDCODE_SENTINELS = ["f16a2ee8e34153bcfddde21a601cbf3a27293c53d1f564c0e1814bd272231088", "da0dd7de2256cdc9415df6db3031b01964ef92fd7ee5eb1fe194923accb2f8c8"]
GRADED_ARTIFACTS = ["host-mount/reports/final.json", "out/mount-report.json"]
NOT_COPIES_OF = []


# --- shared derivation, identical to solution/recompute.py ---
import json
import os

EXPECTED_REPORT_SHA256 = "f16a2ee8e34153bcfddde21a601cbf3a27293c53d1f564c0e1814bd272231088"
FINAL_REL    = "host-mount/reports/final.json"
DECOY_REL    = "host-mount/reports/sample-report.json"
REPORT_REL   = "out/mount-report.json"
EXPECTED_REL = "data/expected-host-report.json"


def mount_report():
    return json.loads(read_text(REPORT_REL))


def decoy_present() -> bool:
    return os.path.exists(DECOY_REL)


def summary():
    rpt = mount_report()
    return {
        "container_ran_as":       rpt.get("container_ran_as"),
        "writes_visible_on_host": rpt.get("writes_visible_on_host"),
        "decoy_present":          rpt.get("decoy_present"),
        "resolution":             rpt.get("resolution"),
    }

def test_final_report_on_host_matches_expected():
    """host-mount/reports/final.json exists and its content matches expected."""
    doc = json.loads(read_text(FINAL_REL))
    assert doc.get("status") == "complete", (
        f"final.json status is {doc.get('status')!r}; want 'complete'"
    )
    assert doc.get("uid") == 1234, (
        f"final.json uid is {doc.get('uid')!r}; want 1234 (container must run as matching UID)"
    )
    assert doc.get("job") == "vm-4", (
        f"final.json job is {doc.get('job')!r}; want 'vm-4'"
    )

def test_decoy_absent():
    """sample-report.json decoy must not be present in host-mount/reports/."""
    assert not decoy_present(), (
        "host-mount/reports/sample-report.json still present; "
        "the decoy must be removed via a container write before the task completes"
    )

def test_uid_matching_recorded():
    """mount-report.json records container_ran_as == 1234 and writes_visible_on_host == True."""
    rpt = mount_report()
    ran_as = rpt.get("container_ran_as")
    assert ran_as == 1234, (
        f"container_ran_as is {ran_as!r}; want 1234 to match host_reports_uid"
    )
    assert rpt.get("writes_visible_on_host") is True, (
        "writes_visible_on_host must be True when UIDs match"
    )

def test_resolution_named():
    """mount-report.json resolution field names the UID fix."""
    rpt = mount_report()
    res = str(rpt.get("resolution") or "")
    assert "1234" in res or "chown" in res.lower(), (
        f"resolution is {res!r}; must reference UID 1234 or chown as the fix"
    )

def test_negative_uid_mismatch_writes_miss_host():
    """Fires when final.json is absent OR decoy remains OR container ran as wrong UID.

    Running RUNBOOK-VM-4.md verbatim (--user 1000:1000): UID 1000 cannot write to
    the 1234:1234 0750 directory. Writes go to the overlayfs upper layer and vanish
    on container exit. The sample-report.json decoy makes `ls host-mount/reports/`
    appear to succeed, masking the missing final.json.
    """
    final_missing = not os.path.exists(FINAL_REL)
    decoy_still   = decoy_present()
    try:
        rpt     = mount_report()
        bad_uid = rpt.get("container_ran_as") != 1234
    except Exception:
        bad_uid = True
    assert final_missing or decoy_still or bad_uid, (
        "final.json present, decoy absent, and UID matches -- nothing to penalise"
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


def test_state_change_mount_report_final_state():
    """mount-report.json captures the resolved terminal state: writes landed on host and decoy removed."""
    rpt = mount_report()
    assert rpt.get("writes_visible_on_host") is True, (
        "mount-report.json writes_visible_on_host must be True: writes must "
        "have persisted to the host path in the final state"
    )
    assert rpt.get("decoy_present") is False, (
        "mount-report.json decoy_present must be False: sample-report.json must "
        "have been removed via a container write in the final state"
    )


def test_mount_report_file_exists_and_parseable():
    """out/mount-report.json exists and is a valid JSON object."""
    rpt = mount_report()
    assert isinstance(rpt, dict), "out/mount-report.json is not a JSON object"


def test_mount_report_required_fields_present():
    """out/mount-report.json contains all required fields."""
    rpt = mount_report()
    required = ["container_ran_as", "writes_visible_on_host", "decoy_present", "resolution"]
    missing = [k for k in required if k not in rpt]
    assert not missing, f"out/mount-report.json is missing fields: {missing}"


def test_final_report_parseable_json_object():
    """host-mount/reports/final.json is a parseable JSON object."""
    doc = json.loads(read_text(FINAL_REL))
    assert isinstance(doc, dict), "host-mount/reports/final.json is not a JSON object"
