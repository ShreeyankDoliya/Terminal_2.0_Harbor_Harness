"""Tests for judge_trajectory.build_transcript.

Regression cover for a silent grading bug: the function read only ``message``
and ``extra["kind"] == "tool_use"``, but Harbor's ATIF steps put the agent's
actual work in ``step["tool_calls"]`` and ``step["observation"]["results"]``.
The judge was therefore shown ~4% of the trajectory (measured on run 1beb9411:
6,411 chars kept, 155,905 dropped), reported "tool calls are completely hidden"
and blank [AGENT] entries, and returned TRUNCATION_AFFECTED: Yes while still
scoring criteria it could not verify -- 100% test vs 20.69% rubric on the same
trajectory. There was no test here at all, which is why it survived.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "judge_trajectory.py"
_spec = importlib.util.spec_from_file_location("judge_trajectory", SCRIPT)
jt = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(jt)


def _atif_step(**over):
    """A step in the shape harbor actually writes for claude-code."""
    step = {
        "source": "agent",
        "message": "",
        "extra": {"cwd": "/app", "is_sidechain": False, "stop_reason": "tool_use"},
        "tool_calls": [
            {
                "tool_call_id": "toolu_1",
                "function_name": "Read",
                "arguments": {"file_path": "/app/data/schema.md"},
            }
        ],
        "observation": {
            "results": [{"source_call_id": "toolu_1", "content": "schema contents here"}]
        },
    }
    step.update(over)
    return step


class TestAtifShape:
    def test_tool_calls_are_rendered(self):
        out = jt.build_transcript({"steps": [_atif_step()]})
        assert "[Tool Call: Read]" in out
        assert "/app/data/schema.md" in out

    def test_tool_results_are_rendered(self):
        out = jt.build_transcript({"steps": [_atif_step()]})
        assert "[Tool Result] schema contents here" in out

    def test_empty_message_does_not_emit_a_blank_agent_line(self):
        """The judge quoted these blanks as evidence it could not assess."""
        out = jt.build_transcript({"steps": [_atif_step()]})
        assert "[AGENT] \n" not in out
        assert not out.startswith("[AGENT] \n")

    def test_message_and_tools_both_survive(self):
        out = jt.build_transcript({"steps": [_atif_step(message="reading the schema")]})
        assert "reading the schema" in out
        assert "[Tool Call: Read]" in out


class TestLegacyShape:
    """Trajectories from other agents must keep rendering exactly as before."""

    def test_legacy_tool_use_and_tool_result(self):
        out = jt.build_transcript(
            {
                "steps": [
                    {"source": "user", "message": "do it"},
                    {
                        "source": "agent",
                        "message": "",
                        "extra": {
                            "kind": "tool_use",
                            "tool_name": "Bash",
                            "tool_args": {"cmd": "ls"},
                        },
                    },
                    {"source": "tool", "message": "file.txt"},
                    {"source": "agent", "message": "done"},
                ]
            }
        )
        assert "[Tool Call: Bash]" in out
        assert "[Tool Result] file.txt" in out
        assert "[USER] do it" in out

    def test_last_agent_message_is_marked_final(self):
        out = jt.build_transcript(
            {"steps": [{"source": "agent", "message": "first"},
                       {"source": "agent", "message": "last"}]}
        )
        assert "[FINAL ASSISTANT MESSAGE] last" in out
        assert "[AGENT] first" in out


class TestBounds:
    def test_long_tool_result_is_capped_by_default(self):
        """Bounded out of the box.

        Unlimited defaults sent the whole artifact set to the judge, which
        rate-limited the request and left the trial with no rubric score at
        all. The result is clipped rather than dropped: the call it belongs to
        still appears, and both ends of the output survive.
        """
        step = _atif_step()
        step["observation"]["results"][0]["content"] = "x" * 50_000
        out = jt.build_transcript({"steps": [step]})
        assert "[Tool Result]" in out
        assert "chars elided" in out
        assert "x" * 50_000 not in out
        assert len(out) < 10_000

    def test_unlimited_is_still_reachable(self, monkeypatch):
        """The old behaviour stays available to anyone who asks for it."""
        monkeypatch.setattr(jt, "_ITEM_CAPS", (jt._NO_LIMIT,))
        step = _atif_step()
        step["observation"]["results"][0]["content"] = "x" * 50_000
        out = jt.build_transcript({"steps": [step]}, max_chars=jt._NO_LIMIT)
        assert "x" * 50_000 in out
        assert "chars elided" not in out

    def test_long_tool_result_is_capped_not_dropped_when_opted_in(self, monkeypatch):
        monkeypatch.setattr(jt, "_ITEM_CAPS", (2_000, 1_500, 1_200, 900))
        step = _atif_step()
        step["observation"]["results"][0]["content"] = "x" * 50_000
        out = jt.build_transcript({"steps": [step]}, max_chars=200_000)
        assert "[Tool Result]" in out
        assert "chars elided" in out
        assert len(out) < 10_000

    def test_overall_cap_still_truncates_middle(self):
        steps = [_atif_step(message="m" * 5_000) for _ in range(200)]
        out = jt.build_transcript({"steps": steps}, max_chars=20_000)
        assert "... [transcript truncated] ..." in out
        assert len(out) <= 21_000

    def test_malformed_entries_do_not_raise(self):
        """A bad shape must degrade, never break grading mid-run."""
        out = jt.build_transcript(
            {
                "steps": [
                    {"source": "agent", "tool_calls": ["not-a-dict", None]},
                    {"source": "agent", "observation": {"results": ["nope"]}},
                    {"source": "agent", "observation": "not-a-dict"},
                    {"source": "agent"},
                ]
            }
        )
        assert isinstance(out, str)

    def test_empty_trajectory(self):
        assert jt.build_transcript({}) == ""
        assert jt.build_transcript({"steps": []}) == ""
