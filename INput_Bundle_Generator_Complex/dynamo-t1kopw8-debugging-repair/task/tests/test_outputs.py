"""Verify the agent's /app/scheduler.py against forty-five held-out fixtures.

Anti-cheat: snapshot the held-out fixtures and expected outputs into memory and unlink
the on-disk files BEFORE importing /app/scheduler.py, so any code that runs at import
time inside scheduler.py cannot read /tests/fixtures.json or /tests/expected_outputs.json.
"""

import importlib.util
import json
from pathlib import Path

import pytest

_FIXTURES_PATH = Path("/tests/fixtures.json")
_EXPECTED_PATH = Path("/tests/expected_outputs.json")
_SCHEDULER_PATH = Path("/app/scheduler.py")


def _snapshot_and_remove(path: Path):
    raw = path.read_text()
    path.unlink()
    return json.loads(raw)


_FIXTURES = _snapshot_and_remove(_FIXTURES_PATH)
_EXPECTED = _snapshot_and_remove(_EXPECTED_PATH)


def _import_scheduler():
    spec = importlib.util.spec_from_file_location("scheduler", _SCHEDULER_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"could not load spec for {_SCHEDULER_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_SCHEDULER = _import_scheduler()


_FIXTURE_IDS = [f["id"] for f in _FIXTURES]


def _ids_for(fixtures):
    return [f"{f['id']}[{f['trap_class']}]" for f in fixtures]


@pytest.mark.parametrize("fixture", _FIXTURES, ids=_ids_for(_FIXTURES))
def test_next_run_matches_expected(fixture):
    """scheduler.next_run must produce the expected ISO-8601 UTC instant for each fixture.

    Each fixture has a single well-defined expected output under the conventions disclosed
    in instruction.md (fall-back returns earliest UTC, spring-forward gap returns next
    valid local instant, skipped local dates roll forward, historical IANA offsets apply).
    Comparison is exact string equality at second precision ending in 'Z'.
    """
    expected = _EXPECTED[fixture["id"]]
    actual = _SCHEDULER.next_run(fixture["schedule"], fixture["after_utc_iso"])
    assert actual == expected, (
        f"fixture {fixture['id']} ({fixture['trap_class']}): "
        f"expected {expected!r}, got {actual!r}"
    )
