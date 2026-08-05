"""Tests for scripts/normalize_rewards.py.

Harbor prefers ``reward.json`` over ``reward.txt`` when both exist
(``verifier.py``: `if reward_json_path.exists(): ... elif reward_text_path...`).
That makes a written reward.json load-bearing: get it wrong and you have
silently changed a recorded score. These tests pin the two rules that keep it
safe — always derived from the text file, never overwriting an existing one.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from normalize_rewards import (
    RewardParseError,
    find_verifier_dirs,
    main,
    normalize,
    parse_reward_text,
)


def _trial(root: Path, name: str, txt: str | None, js: str | None = None) -> Path:
    d = root / name / "verifier"
    d.mkdir(parents=True)
    if txt is not None:
        (d / "reward.txt").write_text(txt)
    if js is not None:
        (d / "reward.json").write_text(js)
    return d


class TestParseRewardText:
    @pytest.mark.parametrize(
        "raw,expected",
        [("1", 1.0), ("0", 0.0), ("0.0\n", 0.0), ("-1.0", -1.0), ("  1  ", 1.0)],
    )
    def test_parses_like_harbor(self, tmp_path, raw, expected):
        p = tmp_path / "reward.txt"
        p.write_text(raw)
        assert parse_reward_text(p) == expected

    def test_negative_rewards_survive(self, tmp_path):
        """finite-field-generator-recovery scores -1.0 for a gamed answer."""
        p = tmp_path / "reward.txt"
        p.write_text("-1.0")
        assert parse_reward_text(p) == -1.0

    @pytest.mark.parametrize("raw", ["", "   ", "\n", "pass", "1 2"])
    def test_rejects_non_numbers(self, tmp_path, raw):
        p = tmp_path / "reward.txt"
        p.write_text(raw)
        with pytest.raises(RewardParseError):
            parse_reward_text(p)


class TestNormalize:
    def test_writes_missing_json_derived_from_text(self, tmp_path):
        d = _trial(tmp_path, "t1", "0")
        report = normalize(tmp_path)
        assert json.loads((d / "reward.json").read_text()) == {"reward": 0.0}
        assert len(report["written"]) == 1

    def test_leaves_existing_json_untouched(self, tmp_path):
        d = _trial(tmp_path, "t1", "1", '{"reward": 1, "extra": "keep me"}')
        normalize(tmp_path)
        assert json.loads((d / "reward.json").read_text())["extra"] == "keep me"

    def test_reports_disagreement_without_resolving_it(self, tmp_path):
        """Harbor would use the JSON, so a mismatch means the .txt is not the
        effective score — surface it rather than silently pick a side."""
        _trial(tmp_path, "t1", "0", '{"reward": 1}')
        report = normalize(tmp_path)
        assert len(report["mismatch"]) == 1
        assert not report["written"]

    def test_dry_run_writes_nothing(self, tmp_path):
        d = _trial(tmp_path, "t1", "1")
        report = normalize(tmp_path, dry_run=True)
        assert not (d / "reward.json").exists()
        assert len(report["written"]) == 1

    def test_unparseable_text_is_reported_not_written(self, tmp_path):
        d = _trial(tmp_path, "t1", "not-a-number")
        report = normalize(tmp_path)
        assert not (d / "reward.json").exists()
        assert len(report["failed"]) == 1

    def test_handles_many_trials(self, tmp_path):
        _trial(tmp_path, "a", "1")
        _trial(tmp_path, "b", "0")
        _trial(tmp_path, "c", "0.0", '{"reward": 0.0}')
        report = normalize(tmp_path)
        assert len(report["written"]) == 2
        assert len(report["present"]) == 1

    def test_finds_nested_multi_step_verifier_dirs(self, tmp_path):
        """Multi-step trials nest under steps/<name>/verifier/."""
        d = tmp_path / "job" / "trial" / "steps" / "step1" / "verifier"
        d.mkdir(parents=True)
        (d / "reward.txt").write_text("1")
        assert find_verifier_dirs(tmp_path) == [d]
        normalize(tmp_path)
        assert json.loads((d / "reward.json").read_text()) == {"reward": 1.0}

    def test_empty_tree_is_a_no_op(self, tmp_path):
        report = normalize(tmp_path)
        assert report == {"written": [], "present": [], "mismatch": [], "failed": []}


class TestCli:
    def test_exit_0_on_success(self, tmp_path, capsys):
        _trial(tmp_path, "t1", "1")
        assert main([str(tmp_path)]) == 0

    def test_exit_1_when_a_reward_is_unusable(self, tmp_path):
        _trial(tmp_path, "t1", "garbage")
        assert main([str(tmp_path)]) == 1

    def test_exit_2_on_bad_path(self, tmp_path):
        assert main([str(tmp_path / "nope")]) == 2

    def test_dry_run_flag(self, tmp_path):
        d = _trial(tmp_path, "t1", "1")
        assert main([str(tmp_path), "--dry-run"]) == 0
        assert not (d / "reward.json").exists()
