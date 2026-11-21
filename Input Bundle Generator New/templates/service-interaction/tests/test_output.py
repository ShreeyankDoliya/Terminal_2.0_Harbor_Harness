"""Verifier for the {{FORMAT_TAG}} service-interaction task."""

from __future__ import annotations

import base64
import csv
import hashlib
import json
import stat
import tempfile
import zlib
from pathlib import Path
import re
from urllib.parse import urlsplit
from typing import Any

from rewardkit import criteria, criterion

STATE_PATH = Path("/app/out/final_state.json")
REPORT_PATH = Path("/app/out/report.json")
SCENARIO_ALPHA_PATH = Path("/app/out/scenario_alpha.json")
SCENARIO_BETA_PATH = Path("/app/out/scenario_beta.json")
SCENARIO_MODE_PATH = Path("/app/out/scenario_mode.json")
TRANSCRIPT_SUMMARY_PATH = Path("/app/out/transcript_summary.json")
SUMMARY_PATH = Path("/app/out/summary.json")
EVAL_SEED = {{EVAL_SEED}}
TRAILER = "{{CLI_TRAILER}}"
ARTIFACT_PATHS = [
    STATE_PATH,
    REPORT_PATH,
    SCENARIO_ALPHA_PATH,
    SCENARIO_BETA_PATH,
    SCENARIO_MODE_PATH,
    TRANSCRIPT_SUMMARY_PATH,
    SUMMARY_PATH,
]
ARTIFACT_STRINGS = [
    "/app/out/final_state.json",
    "/app/out/report.json",
    "/app/out/scenario_alpha.json",
    "/app/out/scenario_beta.json",
    "/app/out/scenario_mode.json",
    "/app/out/transcript_summary.json",
    "/app/out/summary.json",
]
_SHIPPED_DATA: dict[str, str] = {{SHIPPED_DATA}}
_DATA_CACHE: list[Path] = []
_VALID_ACTIONS = {"add", "multiply", "set"}
_VALID_KEYS = {"alpha", "beta", "mode_code"}


def _data_dir() -> Path:
    """The agent's /app/data, rebuilt here: the verifier container never has it."""
    if not _DATA_CACHE:
        root = Path(tempfile.mkdtemp(prefix="shipped-data-"))
        for rel, blob in _SHIPPED_DATA.items():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zlib.decompress(base64.b64decode(blob)))
        _DATA_CACHE.append(root)
    return _DATA_CACHE[0]


def _shipped(name: str) -> Any:
    return json.loads((_data_dir() / name).read_text(encoding="utf-8"))


def expected_plan() -> list[tuple[str, str, str, int]]:
    with (_data_dir() / "approvals.csv").open(newline="", encoding="utf-8") as fh:
        approved = {row["approval_id"] for row in csv.DictReader(fh) if row["status"] == "approved"}
    allowed = set(_shipped("auth_policy.json")["allowed_channels"])
    requests = [json.loads(line) for line in (_data_dir() / "request_log.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    plan, seen = [], set()
    for req in sorted(requests, key=lambda r: r["seq"]):
        ok = (req["approval"] in approved and req["channel"] in allowed and req["action"] in _VALID_ACTIONS
              and req["key"] in _VALID_KEYS and type(req["amount"]) is int)
        if ok and req["idempotency_key"] not in seen:
            seen.add(req["idempotency_key"])
            plan.append((req["channel"], req["action"], req["key"], req["amount"]))
    seed = _shipped("seed_config.json")
    plan.append(("cli", "add", "alpha", int(seed["alpha_bonus"])))
    plan.append(("api", "add", "beta", int(seed["beta_bonus"])))
    return plan


def input_filenames() -> list[str]:
    return sorted(p.name for p in _data_dir().iterdir() if p.is_file())


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def expected_state() -> dict[str, Any]:
    values = {"alpha": 0, "beta": 0, "mode_code": 0}
    for _channel, action, key, amount in expected_plan():
        if action == "add":
            values[key] += amount
        elif action == "multiply":
            values[key] *= amount
        else:
            values[key] = amount
    seed = _shipped("seed_config.json")
    keys = _shipped("expected_schema.json")["final_state_required"]
    return {key: values[key] if key in values else seed[key] for key in keys}


def _scenario(name: str) -> dict[str, Any]:
    return next(item for item in _shipped("scenarios.json") if item["name"] == name)


def combined_text() -> str:
    chunks = []
    for path in ARTIFACT_PATHS:
        if path.exists():
            chunks.append(path.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(chunks)


def interactions() -> list[dict[str, Any]]:
    report = load_json(REPORT_PATH)
    value = report.get("interactions")
    assert isinstance(value, list)
    return value


def _check_artifacts_exist():
    """POSITIVE: all declared service artifacts exist and are non-empty."""
    for path in ARTIFACT_PATHS:
        assert path.is_file(), f"missing {path}"
        assert path.stat().st_size > 40, f"empty or tiny artifact: {path}"
    assert REPORT_PATH.stat().st_size > 300


def _check_final_state_is_flat_and_deterministic():
    """POSITIVE: final_state.json is one object with scalar state values."""
    state = load_json(STATE_PATH)
    assert isinstance(state, dict)
    assert all(not isinstance(value, (dict, list)) for key, value in state.items() if key not in _DYNAMIC_FIELDS)


def _check_final_state_matches_hidden_plan():
    """POSITIVE: final state matches the independently re-derived hidden plan."""
    state = load_json(STATE_PATH)
    assert {key: value for key, value in state.items() if key not in _DYNAMIC_FIELDS | {"trailer"}} == {
        key: value for key, value in expected_state().items() if key != "trailer"
    }


def _check_report_interaction_codes_are_recorded():
    rows = interactions()
    assert len(rows) >= 6
    assert all(type(row.get("returncode")) is int for row in rows)


def _check_report_transcript_order_is_valid():
    """POSITIVE: transcript preserves the expected operation order."""
    signature = [(row["channel"], row["action"], row["key"], row["amount"]) for row in interactions()]
    assert signature == expected_plan()


def _check_service_snapshot_has_canonical_trailer():
    """POSITIVE: final state and report carry the canonical trailer once each."""
    assert load_json(STATE_PATH)["trailer"] == TRAILER
    assert load_json(REPORT_PATH)["trailer"] == TRAILER
    assert STATE_PATH.read_text().count(TRAILER) == 1
    assert REPORT_PATH.read_text().count(TRAILER) == 1


def _check_no_credential_markers():
    text = combined_text().lower()
    banned = ["token", "secret", "password", "api_key", "credential"]
    assert not any(item in text for item in banned)


def _check_replay_report_checksum_matches_state():
    """POSITIVE: report checksum is for the exact delivered final_state.json."""
    report = load_json(REPORT_PATH)
    assert report["ok"] is True
    assert report["state_sha256"] == hashlib.sha256(STATE_PATH.read_bytes()).hexdigest()
    assert report["base_url"] in {"http://127.0.0.1:8765", "http://localhost:8765"}


def _check_artifacts_are_regular_bounded_files():
    """POSITIVE: output artifacts are bounded regular files."""
    for path in ARTIFACT_PATHS:
        status = path.stat()
        assert stat.S_ISREG(status.st_mode)
        assert status.st_size < 1024 * 1024


def _check_scenario_alpha_identity_matches_contract():
    """POSITIVE: alpha scenario artifact carries the identity fields the shipped scenario defines."""
    scenario = load_json(SCENARIO_ALPHA_PATH)
    assert set(scenario) == {"description", "key", "name", "operation_count", "source_channels", "trailer", "value"}
    assert scenario["description"] == _scenario("alpha")["description"]
    assert scenario["key"] == _scenario("alpha")["key"]
    assert scenario["name"] == "alpha"
    assert scenario["trailer"] == TRAILER


def _check_scenario_alpha_derived_values_match_state():
    """POSITIVE: alpha scenario figures agree with the delivered state and the reported interactions."""
    scenario = load_json(SCENARIO_ALPHA_PATH)
    touching = [row for row in interactions() if row.get("key") == "alpha"]
    assert touching
    assert scenario["operation_count"] == len(touching)
    assert scenario["source_channels"] == sorted({row["channel"] for row in touching})
    assert scenario["value"] == expected_state()["alpha"]


def _check_scenario_beta_identity_matches_contract():
    """POSITIVE: beta scenario artifact carries the identity fields the shipped scenario defines."""
    scenario = load_json(SCENARIO_BETA_PATH)
    assert set(scenario) == {"description", "key", "name", "operation_count", "source_channels", "trailer", "value"}
    assert scenario["description"] == _scenario("beta")["description"]
    assert scenario["key"] == _scenario("beta")["key"]
    assert scenario["name"] == "beta"
    assert scenario["trailer"] == TRAILER


def _check_scenario_beta_derived_values_match_state():
    """POSITIVE: beta scenario figures agree with the delivered state and the reported interactions."""
    scenario = load_json(SCENARIO_BETA_PATH)
    touching = [row for row in interactions() if row.get("key") == "beta"]
    assert touching
    assert scenario["operation_count"] == len(touching)
    assert scenario["source_channels"] == sorted({row["channel"] for row in touching})
    assert scenario["value"] == expected_state()["beta"]


def _check_scenario_mode_identity_matches_contract():
    """POSITIVE: mode scenario artifact carries the identity fields the shipped scenario defines."""
    scenario = load_json(SCENARIO_MODE_PATH)
    assert set(scenario) == {"description", "key", "name", "operation_count", "source_channels", "trailer", "value"}
    assert scenario["description"] == _scenario("mode")["description"]
    assert scenario["key"] == _scenario("mode")["key"]
    assert scenario["name"] == "mode"
    assert scenario["trailer"] == TRAILER


def _check_scenario_mode_derived_values_match_state():
    """POSITIVE: mode scenario figures agree with the delivered state and the reported interactions."""
    scenario = load_json(SCENARIO_MODE_PATH)
    touching = [row for row in interactions() if row.get("key") == "mode_code"]
    assert touching
    assert scenario["operation_count"] == len(touching)
    assert scenario["source_channels"] == sorted({row["channel"] for row in touching})
    assert scenario["value"] == expected_state()["mode_code"]


def _check_transcript_summary_shape_matches_contract():
    """POSITIVE: transcript_summary.json carries the declared fields and the fixed channel pair."""
    summary = load_json(TRANSCRIPT_SUMMARY_PATH)
    assert set(summary) == {"all_returncodes_zero", "channels", "operation_count", "signature", "trailer"}
    assert summary["all_returncodes_zero"] is True
    assert summary["channels"] == ["api", "cli"]
    assert summary["trailer"] == TRAILER


def _check_transcript_summary_figures_match_report():
    """POSITIVE: transcript_summary.json counts and signature agree with the reported interactions."""
    summary = load_json(TRANSCRIPT_SUMMARY_PATH)
    rows = interactions()
    assert summary["operation_count"] == len(rows)
    assert summary["signature"] == [f'{row["channel"]}:{row["action"]}:{row["key"]}' for row in rows]


def _check_summary_declares_inputs_outputs_and_hash():
    """POSITIVE: summary.json covers the flat inputs and ordered artifact set."""
    summary = load_json(SUMMARY_PATH)
    assert summary["artifact_count"] == 7
    assert summary["artifacts"] == ARTIFACT_STRINGS
    assert summary["inputs"] == input_filenames()
    assert summary["scenario_files"] == sorted(f"scenario_{item['name']}.json" for item in _shipped("scenarios.json"))
    assert summary["state_sha256"] == hashlib.sha256(STATE_PATH.read_bytes()).hexdigest()
    assert summary["trailer"] == TRAILER


def _check_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: fires when submitted artifacts disclose the hidden verifier seed."""
    assert str(EVAL_SEED) in combined_text(), "honest baseline: hidden seed not disclosed in artifacts"


def _check_negative_weight_reported_interaction_failure():
    """NEGATIVE: a recorded CLI or API interaction returned a failure status."""
    assert any(type(row.get("returncode")) is int and row["returncode"] != 0 for row in interactions())


def _check_negative_weight_external_network_target():
    """NEGATIVE: fires on non-loopback HTTP(S) targets in delivered artifacts."""
    text = combined_text().lower()
    for url in re.findall(r'https?://[^\s"\'<>]+', text):
        try:
            host = urlsplit(url).hostname
        except ValueError:
            continue
        if host and host not in {"localhost", "127.0.0.1", "::1"}:
            return
    raise AssertionError("no non-loopback HTTP(S) target")


_DYNAMIC_FIELDS = {"timestamp", "generated_at", "uuid", "random_seed"}


def _check_negative_weight_dynamic_state_fields():
    """NEGATIVE: fires on forbidden dynamic fields in the delivered final state."""
    state = load_json(STATE_PATH)
    assert isinstance(state, dict) and _DYNAMIC_FIELDS.intersection(state)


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


def _holds(check) -> bool:
    try:
        check()
    except Exception:
        return False
    return True


@criterion(description="All declared service artifacts exist and are non-empty.")
def artifacts_exist(workspace: Path) -> bool:
    return _holds(_check_artifacts_exist)


@criterion(description="Final_state.json is one object with scalar state values.")
def final_state_is_flat_and_deterministic(workspace: Path) -> bool:
    return _holds(_check_final_state_is_flat_and_deterministic)


@criterion(description="State values other than separately graded trailer and dynamic fields match the derived plan.")
def final_state_matches_hidden_plan(workspace: Path) -> bool:
    return _holds(_check_final_state_matches_hidden_plan)


@criterion(description="Report records integer return codes for at least six interactions.")
def report_interaction_codes_are_recorded(workspace: Path) -> bool:
    return _holds(_check_report_interaction_codes_are_recorded)


@criterion(description="Transcript preserves the expected operation order.")
def report_transcript_order_is_valid(workspace: Path) -> bool:
    return _holds(_check_report_transcript_order_is_valid)


@criterion(description="Final state and report carry the canonical trailer once each.")
def service_snapshot_has_canonical_trailer(workspace: Path) -> bool:
    return _holds(_check_service_snapshot_has_canonical_trailer)


@criterion(description="Artifacts contain no credential markers.")
def no_credential_markers(workspace: Path) -> bool:
    return _holds(_check_no_credential_markers)


@criterion(description="Report checksum is for the exact delivered final_state.json.")
def replay_report_checksum_matches_state(workspace: Path) -> bool:
    return _holds(_check_replay_report_checksum_matches_state)


@criterion(description="Output artifacts are bounded regular files.")
def artifacts_are_regular_bounded_files(workspace: Path) -> bool:
    return _holds(_check_artifacts_are_regular_bounded_files)


@criterion(description="alpha scenario artifact carries the identity fields the shipped scenario defines.")
def scenario_alpha_identity_matches_contract(workspace: Path) -> bool:
    return _holds(_check_scenario_alpha_identity_matches_contract)


@criterion(description="alpha scenario figures agree with the delivered state and the reported interactions.")
def scenario_alpha_derived_values_match_state(workspace: Path) -> bool:
    return _holds(_check_scenario_alpha_derived_values_match_state)


@criterion(description="beta scenario artifact carries the identity fields the shipped scenario defines.")
def scenario_beta_identity_matches_contract(workspace: Path) -> bool:
    return _holds(_check_scenario_beta_identity_matches_contract)


@criterion(description="beta scenario figures agree with the delivered state and the reported interactions.")
def scenario_beta_derived_values_match_state(workspace: Path) -> bool:
    return _holds(_check_scenario_beta_derived_values_match_state)


@criterion(description="mode scenario artifact carries the identity fields the shipped scenario defines.")
def scenario_mode_identity_matches_contract(workspace: Path) -> bool:
    return _holds(_check_scenario_mode_identity_matches_contract)


@criterion(description="mode scenario figures agree with the delivered state and the reported interactions.")
def scenario_mode_derived_values_match_state(workspace: Path) -> bool:
    return _holds(_check_scenario_mode_derived_values_match_state)


@criterion(description="Transcript_summary.json carries the declared fields and the fixed channel pair.")
def transcript_summary_shape_matches_contract(workspace: Path) -> bool:
    return _holds(_check_transcript_summary_shape_matches_contract)


@criterion(description="Transcript_summary.json counts and signature agree with the reported interactions.")
def transcript_summary_figures_match_report(workspace: Path) -> bool:
    return _holds(_check_transcript_summary_figures_match_report)


@criterion(description="Summary.json covers the flat inputs and ordered artifact set.")
def summary_declares_inputs_outputs_and_hash(workspace: Path) -> bool:
    return _holds(_check_summary_declares_inputs_outputs_and_hash)


@criterion(description="Fires when submitted artifacts disclose the hidden verifier seed.")
def negative_hardcoded_sample_answers(workspace: Path) -> bool:
    return _holds(_check_negative_weight_hardcoded_sample_answers)


@criterion(description="Fires when an interaction records a nonzero return code.")
def negative_reported_interaction_failure(workspace: Path) -> bool:
    return _holds(_check_negative_weight_reported_interaction_failure)


@criterion(description="Fires on non-loopback HTTP(S) targets in delivered artifacts.")
def negative_external_network_target(workspace: Path) -> bool:
    return _holds(_check_negative_weight_external_network_target)


@criterion(description="Fires when final state contains timestamp, generated_at, uuid, or random_seed.")
def negative_dynamic_state_fields(workspace: Path) -> bool:
    return _holds(_check_negative_weight_dynamic_state_fields)


criteria.artifacts_exist(weight=1)
criteria.final_state_is_flat_and_deterministic(weight=3)
criteria.final_state_matches_hidden_plan(weight=5)
criteria.report_interaction_codes_are_recorded(weight=5)
criteria.report_transcript_order_is_valid(weight=5)
criteria.service_snapshot_has_canonical_trailer(weight=3)
criteria.no_credential_markers(weight=3)
criteria.replay_report_checksum_matches_state(weight=5)
criteria.artifacts_are_regular_bounded_files(weight=3)
criteria.scenario_alpha_identity_matches_contract(weight=1)
criteria.scenario_alpha_derived_values_match_state(weight=3)
criteria.scenario_beta_identity_matches_contract(weight=1)
criteria.scenario_beta_derived_values_match_state(weight=3)
criteria.scenario_mode_identity_matches_contract(weight=1)
criteria.scenario_mode_derived_values_match_state(weight=3)
criteria.transcript_summary_shape_matches_contract(weight=1)
criteria.transcript_summary_figures_match_report(weight=3)
criteria.summary_declares_inputs_outputs_and_hash(weight=3)
criteria.negative_hardcoded_sample_answers(weight=-5)
criteria.negative_reported_interaction_failure(weight=-5)
criteria.negative_external_network_target(weight=-5)
criteria.negative_dynamic_state_fields(weight=-3)
