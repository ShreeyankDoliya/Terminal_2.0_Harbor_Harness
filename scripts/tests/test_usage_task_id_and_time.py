"""Odoo trajectory-usage reporting: task_id namespace and creation time.

Both bugs these cover were invisible locally and only showed up in Odoo:
task_id arrived namespaced ("terminal-bench/x"), and every trajectory in a
pass@8 carried the same creation timestamp because the record was stamped when
finalize ran rather than when the trial did.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS_DIR))
import build_trajectory_usage as b  # noqa: E402


class TestBareTaskId:
    def test_strips_the_collection_namespace(self):
        assert b._bare_task_id("terminal-bench/vault-nonce-recovery") == "vault-nonce-recovery"

    def test_leaves_an_unnamespaced_id_alone(self):
        assert b._bare_task_id("vault-nonce-recovery") == "vault-nonce-recovery"

    def test_keeps_only_the_last_segment(self):
        assert b._bare_task_id("a/b/c") == "c"

    def test_none_and_empty_are_passed_through(self):
        assert b._bare_task_id(None) is None
        assert b._bare_task_id("") == ""

    def test_trailing_slash_does_not_produce_an_empty_id(self):
        """An empty task_id is worse than a namespaced one -- Odoo would accept
        the row and lose the association."""
        assert b._bare_task_id("terminal-bench/") == "terminal-bench/"


class TestTrialStartedAt:
    def _trial(self, tmp_path: Path, payload) -> Path:
        d = tmp_path / "trial"
        d.mkdir(exist_ok=True)
        if payload is not None:
            (d / "result.json").write_text(json.dumps(payload))
        return d

    def test_reads_started_at_and_converts_to_local_offset(self, tmp_path):
        d = self._trial(tmp_path, {"started_at": "2026-09-02T17:47:50.765125Z"})
        got = b._trial_started_at(d)
        assert got is not None
        parsed = datetime.fromisoformat(got)
        assert parsed.tzinfo is not None, "Odoo needs an offset, not a naive stamp"
        # Same instant, whatever the local zone is.
        assert parsed == datetime.fromisoformat("2026-09-02T17:47:50.765125+00:00").replace(
            microsecond=0
        )

    def test_seconds_precision_matches_the_existing_stamp_format(self, tmp_path):
        d = self._trial(tmp_path, {"started_at": "2026-09-02T17:47:50.765125Z"})
        assert "." not in b._trial_started_at(d)

    def test_missing_result_json_returns_none(self, tmp_path):
        """None means 'fall back to now', not 'invent a time'."""
        assert b._trial_started_at(self._trial(tmp_path, None)) is None

    def test_missing_started_at_returns_none(self, tmp_path):
        assert b._trial_started_at(self._trial(tmp_path, {"finished_at": "x"})) is None

    def test_unparseable_started_at_returns_none(self, tmp_path):
        assert b._trial_started_at(self._trial(tmp_path, {"started_at": "not a date"})) is None

    def test_corrupt_result_json_returns_none(self, tmp_path):
        d = tmp_path / "trial"
        d.mkdir(exist_ok=True)
        (d / "result.json").write_text("{ not json")
        assert b._trial_started_at(d) is None

    def test_naive_timestamp_is_treated_as_utc(self, tmp_path):
        d = self._trial(tmp_path, {"started_at": "2026-09-02T17:47:50"})
        got = b._trial_started_at(d)
        assert got is not None and datetime.fromisoformat(got).tzinfo is not None


class TestRecordUsesTheTrialTime:
    def test_each_trial_gets_its_own_stamp(self, tmp_path):
        """A pass@8 spanning forty minutes must not report eight trajectories
        created in the same second."""
        stamps = []
        for i, iso in enumerate(
            ["2026-09-02T17:38:04Z", "2026-09-02T17:47:50Z", "2026-09-02T17:54:53Z"]
        ):
            d = tmp_path / f"t{i}"
            d.mkdir()
            (d / "result.json").write_text(json.dumps({"started_at": iso}))
            stamps.append(b._trial_started_at(d))
        assert len(set(stamps)) == 3, stamps


class TestCostFallback:
    """Costing for models litellm cannot price.

    Without this, GLM and Codex rows reach Odoo with a null cost, which reads as
    'free' next to the Claude rows that carry a dollar figure.
    """

    def test_glm_is_priced(self):
        c = b._price_from_table("glm-5.3", 1_000_000, 0, 0, 0)
        assert c == 1.40

    def test_codex_judge_is_priced(self):
        c = b._price_from_table("gpt-5.6-sol", 1_000_000, 0, 0, 0)
        assert c == 5.00

    def test_output_is_billed_at_the_output_rate(self):
        assert b._price_from_table("glm-5.3", 0, 1_000_000, 0, 0) == 4.40

    def test_cache_reads_are_cheaper_than_fresh_input(self):
        fresh = b._price_from_table("claude-sonnet-4-6", 1_000_000, 0, 0, 0)
        cached = b._price_from_table("claude-sonnet-4-6", 0, 0, 1_000_000, 0)
        assert cached < fresh

    def test_cache_writes_cost_more_than_fresh_input(self):
        """Anthropic bills a cache write at 1.25x. For the judge prompt the
        write is most of the bill, so collapsing it into the input rate
        under-reports every judge call."""
        fresh = b._price_from_table("claude-sonnet-4-6", 1_000_000, 0, 0, 0)
        written = b._price_from_table("claude-sonnet-4-6", 0, 0, 0, 1_000_000)
        assert written > fresh
        assert written == 3.75

    def test_unknown_model_stays_none(self):
        """Better a null than a number invented from another model's rates."""
        assert b._price_from_table("some-unreleased-model", 1_000_000, 0) is None

    def test_no_model_is_none(self):
        assert b._price_from_table(None, 1_000, 1_000) is None

    def test_operator_override_wins(self, monkeypatch):
        monkeypatch.setenv(
            "ANUBIS_MODEL_RATES",
            '{"glm-5.3": {"input": 99.0, "cached_input": 0, "output": 0}}',
        )
        assert b._price_from_table("glm-5.3", 1_000_000, 0, 0, 0) == 99.0

    def test_malformed_override_falls_back_to_the_table(self, monkeypatch):
        monkeypatch.setenv("ANUBIS_MODEL_RATES", "{not json")
        assert b._price_from_table("glm-5.3", 1_000_000, 0, 0, 0) == 1.40

    def test_judge_cost_is_populated_for_the_codex_judge(self):
        usage = {"input_tokens": 12043, "output_tokens": 678,
                 "cache_read_input_tokens": 999, "cache_creation_input_tokens": 0}
        cost = b.judge_cost_usd("gpt-5.6-sol", usage)
        assert cost is not None and cost > 0

    def test_judge_cost_is_populated_for_sonnet(self):
        """This is the line that was arriving as null in Odoo."""
        usage = {"input_tokens": 3, "output_tokens": 2591,
                 "cache_read_input_tokens": 0, "cache_creation_input_tokens": 11984}
        cost = b.judge_cost_usd("claude-sonnet-4-6", usage)
        assert cost is not None and 0.05 < cost < 0.15


class TestCacheIsNotDoubleCounted:
    """harbor's total_prompt_tokens is cache-INCLUSIVE.

    Billing it whole and then adding the cache buckets charges the cached
    tokens twice. On a mostly-cached trajectory that inflated the cost by ~4x,
    which is the difference between a GLM run looking cheaper than Opus and
    looking more expensive.
    """

    def test_fresh_input_excludes_both_cache_buckets(self):
        assert b._fresh_input_tokens(761_647, 727_652, 33_959) == 36.0

    def test_fresh_input_never_goes_negative(self):
        assert b._fresh_input_tokens(100, 200, 300) == 0.0

    def test_missing_total_is_none(self):
        assert b._fresh_input_tokens(None, 1, 1) is None

    def test_absent_cache_buckets_leave_the_total_alone(self):
        assert b._fresh_input_tokens(5_000, None, None) == 5_000.0

    def test_mostly_cached_glm_run_costs_less_than_the_same_run_on_opus(self):
        """The rate cards say GLM input is $1.40 vs Opus $5.00; the priced
        result must reflect that rather than the double-count."""
        fresh = b._fresh_input_tokens(761_647, 727_652, 33_959)
        glm = b._price_from_table("glm-5.3", fresh, 26_131, 727_652, 33_959)
        opus = b._price_from_table("claude-opus-5", fresh, 26_131, 727_652, 33_959)
        assert glm < opus, (glm, opus)
