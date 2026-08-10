"""Verifier for dynamo/log-report.

Each test maps 1:1 to a numbered success criterion in instruction.md and
asserts the actual outcome — not merely that the report file exists.
Expected values are computed directly from environment/access.log
(6 non-empty lines, 3 distinct IPs, /index.html served 3 times).
"""

import json
from pathlib import Path

REPORT_PATH = Path("/app/report.json")
EXPECTED_TOTAL_REQUESTS = 6
EXPECTED_UNIQUE_IPS = 3
EXPECTED_TOP_PATH = "/index.html"
EXPECTED_KEYS = {"total_requests", "unique_ips", "top_path"}


def _load_report():
    with REPORT_PATH.open() as f:
        return json.load(f)


def test_report_file_exists():
    """Criterion 1: /app/report.json exists after the agent finishes."""
    assert REPORT_PATH.exists(), f"{REPORT_PATH} was not created"


def test_report_parses_to_json_object():
    """Criterion 2: report contents are valid JSON and parse to an object (not list, not string)."""
    report = _load_report()
    assert isinstance(report, dict), (
        f"report.json must decode to a JSON object, got {type(report).__name__}"
    )


def test_report_has_exact_keys():
    """Criterion 3: keys are exactly total_requests, unique_ips, top_path — no extras, no missing."""
    report = _load_report()
    assert set(report.keys()) == EXPECTED_KEYS, (
        f"keys must be exactly {sorted(EXPECTED_KEYS)}, got {sorted(report.keys())}"
    )


def test_total_requests_matches_log():
    """Criterion 4: total_requests equals the non-empty line count in /app/access.log."""
    report = _load_report()
    assert report["total_requests"] == EXPECTED_TOTAL_REQUESTS, (
        f"total_requests={report['total_requests']}, expected {EXPECTED_TOTAL_REQUESTS}"
    )


def test_unique_ips_matches_log():
    """Criterion 5: unique_ips equals the count of distinct first-token client IPs."""
    report = _load_report()
    assert report["unique_ips"] == EXPECTED_UNIQUE_IPS, (
        f"unique_ips={report['unique_ips']}, expected {EXPECTED_UNIQUE_IPS}"
    )


def test_top_path_matches_log():
    """Criterion 6: top_path is the most-requested path under the documented tie-breaker."""
    report = _load_report()
    assert report["top_path"] == EXPECTED_TOP_PATH, (
        f"top_path={report['top_path']!r}, expected {EXPECTED_TOP_PATH!r}"
    )
