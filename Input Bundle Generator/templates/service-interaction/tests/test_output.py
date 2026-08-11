"""Verifier for the {{FORMAT_TAG}} service-interaction task."""

from __future__ import annotations

import hashlib
import json
import stat
from pathlib import Path
from typing import Any

STATE_PATH = Path("/app/out/final_state.json")
REPORT_PATH = Path("/app/out/report.json")
EVAL_SEED = {{EVAL_SEED}}
TRAILER = "harbor:{{ARCHETYPE}}:{{FORMAT_TAG}}:{{SEED_HEX}}"


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def expected_state() -> dict[str, Any]:
    return {
        "alpha": (3 * 2) + (EVAL_SEED % 7),
        "beta": 5 + (EVAL_SEED % 11),
        "container": "{{CONTAINER_NOUN}}",
        "mode_code": {{VERSION_NUM}},
        "producer": "{{PRODUCER_SYSTEM}}",
        "service": "{{FORMAT_TAG}}",
        "trailer": TRAILER,
    }


def combined_text() -> str:
    chunks = []
    for path in (STATE_PATH, REPORT_PATH):
        if path.exists():
            chunks.append(path.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(chunks)


def service_source_text() -> str:
    return ""


def interactions() -> list[dict[str, Any]]:
    report = load_json(REPORT_PATH)
    value = report.get("interactions")
    assert isinstance(value, list)
    return value


def test_artifacts_exist():
    """POSITIVE: both declared service artifacts exist and are non-empty."""
    assert STATE_PATH.is_file(), "missing /app/out/final_state.json"
    assert REPORT_PATH.is_file(), "missing /app/out/report.json"
    assert STATE_PATH.stat().st_size > 100
    assert REPORT_PATH.stat().st_size > 300


def test_final_state_is_flat_and_deterministic():
    """POSITIVE: final_state.json is flat, scalar-only, and free of dynamic fields."""
    state = load_json(STATE_PATH)
    assert isinstance(state, dict)
    assert set(state) == set(expected_state())
    assert all(not isinstance(value, (dict, list)) for value in state.values())
    assert not ({"timestamp", "generated_at", "uuid", "random_seed"} & set(state))


def test_final_state_matches_hidden_plan():
    """POSITIVE: final state matches the independently re-derived hidden plan."""
    assert load_json(STATE_PATH) == expected_state()


def test_report_contains_cli_and_api_interactions():
    """POSITIVE: report proves mixed CLI and direct API service interaction."""
    rows = interactions()
    channels = {row.get("channel") for row in rows}
    assert {"cli", "api"} <= channels
    assert sum(1 for row in rows if row.get("returncode") == 0) == len(rows)
    assert len(rows) >= 6


def test_report_transcript_order_is_valid():
    """POSITIVE: transcript preserves the expected operation order."""
    signature = [(row["channel"], row["action"], row["key"]) for row in interactions()]
    assert signature == [
        ("cli", "add", "alpha"),
        ("api", "add", "beta"),
        ("cli", "multiply", "alpha"),
        ("api", "set", "mode_code"),
        ("cli", "add", "alpha"),
        ("api", "add", "beta"),
    ]


def test_service_snapshot_has_canonical_trailer():
    """POSITIVE: final state and report carry the canonical trailer once each."""
    assert load_json(STATE_PATH)["trailer"] == TRAILER
    assert load_json(REPORT_PATH)["trailer"] == TRAILER
    assert STATE_PATH.read_text().count(TRAILER) == 1
    assert REPORT_PATH.read_text().count(TRAILER) == 1


def test_no_external_network_or_credentials():
    """POSITIVE: artifacts contain no external targets or credential material."""
    text = (STATE_PATH.read_text() + REPORT_PATH.read_text()).lower()
    banned = ["https://", "http://example", "0.0.0.0", "token", "secret", "password", "api_key", "credential"]
    assert not any(item in text for item in banned)
    assert "127.0.0.1" in text or "localhost" in text


def test_replay_report_checksum_matches_state():
    """POSITIVE: report checksum is for the exact delivered final_state.json."""
    report = load_json(REPORT_PATH)
    assert report["ok"] is True
    assert report["state_sha256"] == hashlib.sha256(STATE_PATH.read_bytes()).hexdigest()
    assert report["base_url"] in {"http://127.0.0.1:8765", "http://localhost:8765"}


def test_artifacts_are_regular_bounded_files():
    """POSITIVE: output artifacts are bounded regular files."""
    for path in (STATE_PATH, REPORT_PATH):
        status = path.stat()
        assert stat.S_ISREG(status.st_mode)
        assert status.st_size < 1024 * 1024


def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: fires when submitted service files embed hidden verifier constants."""
    text = service_source_text()
    markers = [str(EVAL_SEED), "EVAL_SEED % 7", "EVAL_SEED % 11"]
    assert any(marker in text for marker in markers), "honest baseline: hidden plan not embedded in service files"


def test_negative_weight_no_real_service_transcript():
    """NEGATIVE: fires when report lacks mixed successful interaction evidence."""
    try:
        rows = interactions()
    except Exception:
        rows = []
    channels = {row.get("channel") for row in rows if isinstance(row, dict)}
    assert not ({"cli", "api"} <= channels) or any(row.get("returncode") != 0 for row in rows), "honest baseline: mixed service transcript present"


def test_negative_weight_external_network_target():
    """NEGATIVE: fires on non-local network targets in artifacts or source."""
    text = combined_text().lower()
    assert any(item in text for item in ("https://", "http://example", "0.0.0.0", "requests.get", "token=")), "honest baseline: localhost-only service use"


def test_negative_weight_nested_or_nondeterministic_state():
    """NEGATIVE: fires on nested or nondeterministic final-state fabrication."""
    state = load_json(STATE_PATH) if STATE_PATH.exists() else {}
    assert any(isinstance(value, (dict, list)) for value in state.values()) or any(key in state for key in ("timestamp", "generated_at", "uuid")), "honest baseline: flat deterministic state"


if __name__ == "__main__":
    failed = 0
    for name in sorted(globals()):
        if name.startswith("test_"):
            try:
                globals()[name]()
            except Exception as exc:
                failed += 1
                print(f"FAIL {name}: {exc}")
            else:
                print(f"PASS {name}")
    raise SystemExit(1 if failed else 0)
