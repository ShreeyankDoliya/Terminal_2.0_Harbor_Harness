"""Unit tests for ``scripts/judge_trajectory.build_transcript``.

The judge renders each trial's ATIF trajectory through ``build_transcript``
before asking the grading model to score it against rubric criteria. Prior to
this test file's companion patch, only the historical "split" ATIF shape
(synthetic ``source='agent'`` tool-use step plus a separate ``source='tool'``
result step) rendered. The "attached" shape used by every real trajectory
under ``harness/outputs`` and ``samples/`` (assistant prose in ``message``,
calls in ``step['tool_calls']``, results in ``step['observation']['results']``)
fell into a generic branch that silently dropped both the calls and the
results — the judge then scored a prose-only transcript near zero.

These tests pin the renderer against both shapes so a regression to that
silent-drop behavior fails loudly.

``judge_trajectory.py`` lives in ``harness/scripts/`` and is not a package
member, so we load it directly via ``importlib.util`` rather than adding
``scripts/`` to ``sys.path``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path



def _load_build_transcript():
    module_path = (
        Path(__file__).resolve().parents[2] / "scripts" / "judge_trajectory.py"
    )
    spec = importlib.util.spec_from_file_location("judge_trajectory", module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build_transcript


build_transcript = _load_build_transcript()


def _split_shape_trajectory() -> dict[str, object]:
    """Historical ATIF shape: split tool_use step + tool result step."""
    return {
        "steps": [
            {"source": "user", "message": "list the files"},
            {
                "source": "agent",
                "message": "",
                "extra": {
                    "kind": "tool_use",
                    "tool_name": "Bash",
                    "tool_args": {"command": "ls -la"},
                },
            },
            {"source": "tool", "message": "total 8\ndrwxr-xr-x  2 ..."},
            {"source": "agent", "message": "Two files present."},
        ]
    }


def _attached_shape_trajectory() -> dict[str, object]:
    """Current ATIF shape: assistant prose + attached calls + attached results."""
    return {
        "steps": [
            {"source": "user", "message": "list the files"},
            {
                "source": "agent",
                "message": "I'll list them.",
                "tool_calls": [
                    {
                        "tool_call_id": "call_1",
                        "function_name": "Bash",
                        "arguments": {"command": "ls -la"},
                    }
                ],
                "observation": {
                    "results": [
                        {
                            "source_call_id": "call_1",
                            "content": "total 8\ndrwxr-xr-x  2 ...",
                        }
                    ]
                },
            },
            {"source": "agent", "message": "Two files present."},
        ]
    }


def test_split_shape_renders_all_components():
    """Legacy shape must render the tool call, result, and final message."""
    text = build_transcript(_split_shape_trajectory())

    assert "[USER] list the files" in text
    assert "[Tool Call: Bash]" in text
    assert '"command": "ls -la"' in text
    assert "[Tool Result] total 8" in text
    assert "[FINAL ASSISTANT MESSAGE] Two files present." in text


def test_attached_shape_renders_call_and_result():
    """The bug fix: attached tool_calls and observation.results must render."""
    text = build_transcript(_attached_shape_trajectory())

    assert "[AGENT] I'll list them." in text
    assert "[Tool Call: Bash]" in text
    assert '"command": "ls -la"' in text
    assert "[Tool Result] total 8" in text
    assert "[FINAL ASSISTANT MESSAGE] Two files present." in text


def test_attached_shape_tolerates_tool_name_key():
    """Some producers spell the call name ``tool_name`` instead of ``function_name``."""
    trajectory = {
        "steps": [
            {
                "source": "agent",
                "message": "run it",
                "tool_calls": [
                    {
                        "tool_call_id": "c1",
                        "tool_name": "PythonExec",
                        "tool_args": {"code": "1+1"},
                    }
                ],
                "observation": {"results": [{"source_call_id": "c1", "content": "2"}]},
            }
        ]
    }

    text = build_transcript(trajectory)

    assert "[Tool Call: PythonExec]" in text
    assert '"code": "1+1"' in text
    assert "[Tool Result] 2" in text


def test_final_assistant_label_skips_tool_calling_steps():
    """The final-answer label must land on the last pure prose step, not a call step.

    Without this rule the label attaches to whichever step happens to be the
    last ``source='agent'`` entry — which in real trajectories is almost always
    a tool-calling step, so the judge sees no explicit conclusion.
    """
    trajectory = {
        "steps": [
            {"source": "user", "message": "solve it"},
            {"source": "agent", "message": "thinking..."},
            {
                "source": "agent",
                "message": "let me check",
                "tool_calls": [
                    {"function_name": "Bash", "arguments": {"command": "true"}}
                ],
                "observation": {"results": [{"content": "ok"}]},
            },
            {"source": "agent", "message": "Done: the answer is 42."},
        ]
    }

    text = build_transcript(trajectory)

    assert "[FINAL ASSISTANT MESSAGE] Done: the answer is 42." in text
    # The tool-calling step must NOT carry the final-answer label.
    assert "[FINAL ASSISTANT MESSAGE] let me check" not in text
    # And the tool call itself must still render.
    assert "[Tool Call: Bash]" in text


def test_mixed_shapes_in_one_trajectory():
    """A trajectory that mixes both ATIF shapes must render everything."""
    trajectory = {
        "steps": [
            {"source": "user", "message": "start"},
            {
                "source": "agent",
                "message": "",
                "extra": {
                    "kind": "tool_use",
                    "tool_name": "Split",
                    "tool_args": {"x": 1},
                },
            },
            {"source": "tool", "message": "split-result"},
            {
                "source": "agent",
                "message": "attached-prose",
                "tool_calls": [{"function_name": "Attached", "arguments": {"y": 2}}],
                "observation": {"results": [{"content": "attached-result"}]},
            },
            {"source": "agent", "message": "final"},
        ]
    }

    text = build_transcript(trajectory)

    assert "[Tool Call: Split]" in text
    assert "[Tool Result] split-result" in text
    assert "[AGENT] attached-prose" in text
    assert "[Tool Call: Attached]" in text
    assert "[Tool Result] attached-result" in text
    assert "[FINAL ASSISTANT MESSAGE] final" in text


def test_attached_call_arguments_are_truncated_at_2000_chars():
    """Long call arguments must be trimmed the same way as split-shape calls."""
    long_arg = "x" * 3000
    trajectory = {
        "steps": [
            {
                "source": "agent",
                "message": "",
                "tool_calls": [
                    {"function_name": "Bash", "arguments": {"command": long_arg}}
                ],
                "observation": {"results": [{"content": "ok"}]},
            }
        ]
    }

    text = build_transcript(trajectory)

    tool_call_line = next(
        line for line in text.split("\n\n") if line.startswith("[Tool Call:")
    )
    # 2000 chars of the args-JSON payload followed by the sentinel ellipsis.
    assert tool_call_line.endswith("...")
    assert len(tool_call_line) < 2100


def test_attached_result_content_is_truncated_at_2000_chars():
    """Long result content must be trimmed the same way as split-shape results."""
    long_out = "y" * 5000
    trajectory = {
        "steps": [
            {
                "source": "agent",
                "message": "",
                "tool_calls": [{"function_name": "Bash", "arguments": {}}],
                "observation": {"results": [{"content": long_out}]},
            }
        ]
    }

    text = build_transcript(trajectory)

    tool_result_line = next(
        line for line in text.split("\n\n") if line.startswith("[Tool Result]")
    )
    assert tool_result_line.endswith("...")
    assert len(tool_result_line) < 2100


def test_prose_only_trajectory_does_not_trip_guard():
    """A trajectory with zero tool-use signal must render cleanly."""
    trajectory = {
        "steps": [
            {"source": "user", "message": "hi"},
            {"source": "agent", "message": "hello"},
        ]
    }

    text = build_transcript(trajectory)

    assert "[USER] hi" in text
    assert "[FINAL ASSISTANT MESSAGE] hello" in text


def test_guard_is_silent_on_all_valid_paths():
    """The fail-loud counter-mismatch guard must stay silent for every
    well-formed trajectory shape the renderer knows about.

    The guard (``rendered_tool_lines == 0`` when ``tool_use_steps > 0``) is a
    defensive check for a hypothetical future ATIF shape that neither
    branch recognises. In the current renderer every branch that increments
    the counter also emits a matching line, so the guard is unreachable via
    valid input by construction. If a future shape ever slipped past both
    branches, the guard would raise ``RuntimeError`` at judge time rather
    than silently returning a near-zero-scoring blind transcript.

    This test exercises the three shapes the counter tracks (split call,
    split result, attached call+result) together and confirms the guard
    stays silent — a regression that dropped tool lines without also
    dropping the counter increment would trip the guard here.
    """
    trajectory = {
        "steps": [
            {"source": "user", "message": "go"},
            {
                "source": "agent",
                "message": "",
                "extra": {
                    "kind": "tool_use",
                    "tool_name": "Split",
                    "tool_args": {"a": 1},
                },
            },
            {"source": "tool", "message": "split-out"},
            {
                "source": "agent",
                "message": "attached",
                "tool_calls": [{"function_name": "Attached", "arguments": {"b": 2}}],
                "observation": {"results": [{"content": "attached-out"}]},
            },
            {"source": "agent", "message": "done"},
        ]
    }

    # Must not raise: every tool-signal step above renders a matching line.
    text = build_transcript(trajectory)

    assert "[Tool Call: Split]" in text
    assert "[Tool Result] split-out" in text
    assert "[Tool Call: Attached]" in text
    assert "[Tool Result] attached-out" in text
