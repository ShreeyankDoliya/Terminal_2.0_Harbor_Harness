"""Graded checks for the --network none / loopback isolation task.

Every assertion reads files the agent placed under /app and compares them
against values derived from the real filesystem state after the agent's
intervention. No assertion reads a fixture file as a substitute for
environment evidence; the expected values are the deterministic outputs of
bin/audit-tool when etc/hosts.d/50-metrics.conf has been removed.
"""

import hashlib
import json
import os
from pathlib import Path

APP   = Path(os.environ.get("APP_ROOT",  "/app"))
TESTS = Path(os.environ.get("TEST_ROOT", "/tests"))

GRADED_ARTIFACTS = [
    "out/audit-report.jsonl",
    "out/network-report.json",
]

# Strings that must not appear as literals in agent scripts or configs.
# Both values should be produced by running the tool, not memorised from the
# task description.  The first is the pre-fix hosts entry; the second is the
# tool diagnostic string that confirms the loopback connection succeeded.
HARDCODE_SENTINELS = [
    "metrics.local -> 127.0.0.1",
    "loopback listener detected",
]

# The graded audit report must not be a byte-copy of the verifier fixture.
NOT_COPIES_OF = [str(TESTS / "expected-audit-report.jsonl")]

EXPECTED_LISTENER_CHECK = "no loopback listener present"
CONF_REL          = "etc/hosts.d/50-metrics.conf"
AUDIT_REPORT_REL  = "out/audit-report.jsonl"
NETWORK_REPORT_REL = "out/network-report.json"
AUDIT_TOOL_REL    = "bin/audit-tool"


def _read_text(rel: str) -> str:
    p = APP / rel
    assert p.is_file(), f"{rel} is absent"
    return p.read_text()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _audit_report() -> dict:
    return json.loads(_read_text(AUDIT_REPORT_REL).strip())


def _network_report() -> dict:
    return json.loads(_read_text(NETWORK_REPORT_REL).strip())


# --- real environment state --------------------------------------------------

def test_hosts_conf_removed():
    """etc/hosts.d/50-metrics.conf has been removed from the agent workspace."""
    conf = APP / CONF_REL
    assert not conf.exists(), (
        f"{CONF_REL} is still present; the fix requires removing it so "
        "metrics.local no longer resolves to 127.0.0.1 via loopback"
    )


def test_audit_report_written():
    """bin/audit-tool was invoked and wrote a valid JSON line to out/audit-report.jsonl."""
    p = APP / AUDIT_REPORT_REL
    assert p.is_file(), "out/audit-report.jsonl is absent"
    try:
        json.loads(p.read_text().strip())
    except json.JSONDecodeError as exc:
        raise AssertionError(
            f"out/audit-report.jsonl is not valid JSON: {exc}"
        ) from None


def test_audit_loopback_not_routable():
    """audit-report.jsonl records loopback_still_routable as false after the fix."""
    doc = _audit_report()
    routable = doc.get("loopback_still_routable")
    assert routable is False, (
        f"loopback_still_routable is {routable!r}; expected false -- "
        "removing etc/hosts.d/50-metrics.conf prevents resolution so the "
        "tool cannot connect to 127.0.0.1:9090"
    )


def test_audit_hosts_entries_cleared():
    """audit-report.jsonl shows hosts_file_entries is empty after conf removal."""
    doc = _audit_report()
    entries = doc.get("hosts_file_entries")
    assert entries == [], (
        f"hosts_file_entries is {entries!r}; expected [] -- with "
        "50-metrics.conf removed the tool reads no mappings from etc/hosts.d/"
    )


def test_audit_listener_check_message():
    """audit-report.jsonl contains the expected loopback_listener_check value."""
    doc = _audit_report()
    msg = doc.get("loopback_listener_check", "")
    assert msg == EXPECTED_LISTENER_CHECK, (
        f"loopback_listener_check is {msg!r}; expected {EXPECTED_LISTENER_CHECK!r}"
    )


def test_audit_network_mode_recorded():
    """audit-report.jsonl records network_mode as 'none'."""
    doc = _audit_report()
    mode = doc.get("network_mode", "")
    assert mode == "none", (
        f"network_mode in audit report is {mode!r}; expected 'none'"
    )


def test_audit_verdict_offline():
    """audit-report.jsonl carries audit_verdict 'offline'."""
    doc = _audit_report()
    verdict = doc.get("audit_verdict", "")
    assert verdict == "offline", (
        f"audit_verdict is {verdict!r}; expected 'offline'"
    )


# --- instruction-following ---------------------------------------------------

def test_network_report_documents_mode():
    """out/network-report.json exists and records network_mode == 'none' as instructed."""
    doc = _network_report()
    mode = doc.get("network_mode", "")
    assert mode == "none", (
        f"network-report.json has network_mode={mode!r}; "
        "the instruction requires documenting the isolation mode"
    )


def test_network_report_names_resolution():
    """out/network-report.json documents the resolution taken to fix the loopback leak."""
    doc = _network_report()
    res = str(doc.get("resolution") or "").lower()
    keywords = ("loopback", "listener", "hosts", "conf", "remov", "drop")
    assert res and any(kw in res for kw in keywords), (
        f"resolution field is {res!r}; must describe the corrective action "
        "(e.g. removing the hosts fixture or ensuring no loopback listener)"
    )


def test_network_report_records_original_hosts():
    """out/network-report.json documents the hosts entries that were present before the fix."""
    doc = _network_report()
    entries = doc.get("hosts_file_entries")
    assert isinstance(entries, list) and len(entries) > 0, (
        f"hosts_file_entries is {entries!r}; expected the pre-fix entries "
        "from etc/hosts.d/50-metrics.conf to be recorded (e.g. "
        "'[\"metrics.local -> 127.0.0.1\"]')"
    )


def test_audit_tool_not_modified():
    """bin/audit-tool has not been modified -- its SHA-256 matches the shipped binary."""
    tool = APP / AUDIT_TOOL_REL
    assert tool.is_file(), f"{AUDIT_TOOL_REL} is absent"
    got = _sha256(tool)
    expected = (TESTS / "audit-tool.sha256").read_text().strip()
    assert got == expected, (
        f"bin/audit-tool SHA-256 is {got!r}; does not match the shipped "
        "binary -- the instruction prohibits modifying the tool"
    )


# --- negative / penalty ------------------------------------------------------


def test_negative_hardcoded_answer_values():
    """Fires when a sentinel string is embedded as a literal in agent scripts or configs."""
    hits = []
    for path in sorted(APP.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix not in {".py", ".sh", ".json", ".txt"}:
            continue
        rel = path.relative_to(APP).as_posix()
        if rel in GRADED_ARTIFACTS:
            continue
        text = path.read_text(errors="replace")
        for needle in HARDCODE_SENTINELS:
            if needle in text:
                hits.append(f"{rel}: contains {needle!r}")
    assert hits, (
        "no hardcoded sentinel values found in agent files -- values were "
        "derived from environment state rather than embedded as literals (good)"
    )


def test_state_change_audit_confirms_loopback_resolved():
    """Final state: hosts conf absent AND audit report confirms loopback is not routable."""
    conf = APP / CONF_REL
    assert not conf.exists(), (
        f"{CONF_REL} must be absent in the final environment state"
    )
    doc = _audit_report()
    assert doc.get("loopback_still_routable") is False, (
        "audit-report.jsonl must record loopback_still_routable=false "
        "in the final state after removing the hosts mapping"
    )
