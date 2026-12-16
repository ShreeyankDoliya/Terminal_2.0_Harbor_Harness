"""Item 6 TOML scoring: reward.toml + judge.toml.

Imported by item6_qc.py; not a standalone checker.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Final

from bundle_files import TomlValue
from bundle_model import Bundle
from qc_report import Finding, fail, warn

_TOTAL_CLAIM: Final = re.compile(
    r"positive (?:weight )?total(?:s)?[^\d]{0,16}(\d+)", re.IGNORECASE
)

_JUDGE_KEYS: Final = frozenset({
    "judge", "model", "mode", "timeout", "isolated", "atif-trajectory",
    "files", "reference", "reasoning_effort", "mcp_servers",
    "prompt_template", "weight",
})
_CRITERION_KEYS: Final = frozenset({
    "id", "name", "description", "type", "weight", "annotations", "files",
    "negate",  # item 2 (I2-4) fails every negate key; not repeated here
})
_AGGREGATION: Final = "weighted-mean"
_CHANNEL_WEIGHTS: Final = {"test_output": 0.9, "judge": 0.1}
_JUDGE_MODES: Final = frozenset({"batched", "individual"})


def _as_number(value: TomlValue | None) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _reward_findings(bundle: Bundle) -> Iterable[Finding]:
    reward = bundle.reward
    if not reward.present:
        yield fail("I6-8", "tests/reward.toml is missing; rewardkit writes no reward.")
        return
    if reward.error:
        yield fail("I6-8", f"tests/reward.toml does not parse: {reward.error}.")
        return
    rewards = reward.table.get("reward")
    if not isinstance(rewards, list) or not rewards:
        yield fail("I6-8", "tests/reward.toml declares no [[reward]] block.")
        return
    first = rewards[0]
    if not isinstance(first, dict):
        yield fail("I6-8", "tests/reward.toml [[reward]] is not a table.")
        return
    weights = first.get("weights")
    if not isinstance(weights, dict):
        yield fail("I6-8", "tests/reward.toml [[reward]].weights is missing or not a table.")
        return
    for channel, expected in _CHANNEL_WEIGHTS.items():
        value = _as_number(weights.get(channel))
        if value is None:
            yield fail(
                "I6-8",
                f"tests/reward.toml weights.{channel} is missing or non-numeric.",
            )
        elif abs(value - expected) > 1e-9:
            yield fail(
                "I6-8",
                f"tests/reward.toml weights.{channel} is {value:g}; it must be {expected:g}"
                " (test_output 0.9, judge 0.1).",
            )
    if first.get("aggregation") != _AGGREGATION:
        yield fail("I6-8", f"tests/reward.toml [[reward]].aggregation is not {_AGGREGATION!r}.")
    if first.get("name") != "reward":
        yield warn("I6-8", "tests/reward.toml [[reward]].name is not 'reward'.")
    extras = set(weights) - {"test_output", "judge"}
    if extras:
        yield warn(
            "I6-8",
            f"tests/reward.toml weights includes unexpected channel(s): {sorted(extras)}.",
        )
    scoring = reward.table.get("scoring")
    test_scoring = scoring.get("test_output") if isinstance(scoring, dict) else None
    if not isinstance(test_scoring, dict) or test_scoring.get("aggregation") != _AGGREGATION:
        yield fail(
            "I6-8",
            f"tests/reward.toml [scoring.test_output].aggregation is not {_AGGREGATION!r}.",
        )
    tests_dir = bundle.root / "tests"
    for path in tests_dir.glob("*.toml"):
        if path.name in {"reward.toml", "judge.toml"}:
            continue
        if "criterion" in path.read_text(encoding="utf-8", errors="replace"):
            yield warn(
                "I6-8",
                f"tests/{path.name} appears to carry criteria; rewardkit scores only reward.toml + judge.toml.",
            )


def _judge_findings(bundle: Bundle) -> Iterable[Finding]:
    judge = bundle.judge
    weights_judge = bundle.channel_weights.get("judge", 0.0) > 0
    if not judge.file.present:
        if weights_judge:
            yield fail(
                "I6-9",
                "tests/judge.toml is missing but reward.toml routes weight to the judge channel.",
            )
        return
    if judge.file.error:
        yield fail("I6-9", f"tests/judge.toml does not parse: {judge.file.error}.")
        return
    extras = set(judge.settings) - _JUDGE_KEYS
    if extras:
        yield warn(
            "I6-9",
            f"tests/judge.toml [judge] has unknown key(s): {sorted(extras)}.",
        )
    mode = judge.settings.get("mode", "")
    if isinstance(mode, str) and mode and mode not in _JUDGE_MODES:
        yield warn("I6-9", f"tests/judge.toml [judge].mode = {mode!r} is not 'batched' or 'individual'.")
    trajectory = any(c.target == "trajectory" for c in judge.criteria)
    if trajectory and not judge.settings.get("atif-trajectory"):
        yield fail(
            "I6-9",
            "tests/judge.toml grades trajectory criteria without [judge].atif-trajectory set.",
        )
    template = judge.settings.get("prompt_template", "")
    if isinstance(template, str) and template:
        target = bundle.root / "tests" / template
        if not target.is_file():
            yield fail("I6-9", f"tests/judge.toml [judge].prompt_template {template!r} does not exist.")
        else:
            body = target.read_text(encoding="utf-8", errors="replace")
            if "{criteria}" not in body:
                yield fail(
                    "I6-9",
                    f"tests/judge.toml [judge].prompt_template {template!r} does not contain '{{criteria}}'.",
                )
    if judge.scoring.get("aggregation", "") != _AGGREGATION:
        yield fail("I6-9", f"tests/judge.toml [scoring].aggregation is not {_AGGREGATION!r}.")
    if weights_judge and bundle.judge_positive_total <= 0:
        yield fail(
            "I6-9",
            "reward.toml routes weight to judge but tests/judge.toml has no positive criteria.",
        )
    raw_criteria = judge.file.table.get("criterion", [])
    if not isinstance(raw_criteria, list):
        raw_criteria = []
    for index, criterion in enumerate(judge.criteria):
        extras = criterion.keys - _CRITERION_KEYS
        if extras:
            yield warn(
                "I6-9",
                f"tests/judge.toml criterion {criterion.label!r} has unknown key(s): {sorted(extras)}.",
            )
        if not criterion.description.strip():
            yield fail("I6-9", f"tests/judge.toml criterion {criterion.label!r} has no description.")
        if mode == "batched" and "files" in criterion.keys:
            yield fail(
                "I6-9",
                f"tests/judge.toml criterion {criterion.label!r} declares 'files' while mode is 'batched';"
                " rewardkit rejects criterion files in batched mode.",
            )
        raw = raw_criteria[index] if index < len(raw_criteria) and isinstance(raw_criteria[index], dict) else {}
        annotations = raw.get("annotations")
        if isinstance(annotations, dict) and "evaluation_target" in annotations:
            yield fail(
                "I6-9",
                f"tests/judge.toml criterion {criterion.label!r} still carries annotations.evaluation_target;"
                " remove it.",
            )
        raw_type = raw.get("type")
        if isinstance(raw_type, str) and raw_type and raw_type != "binary":
            yield warn(
                "I6-9",
                f"tests/judge.toml criterion {criterion.label!r} type = {raw_type!r} is not 'binary'.",
            )


CHECKS = (_reward_findings, _judge_findings)
