#!/usr/bin/env python3
"""Client Item 7 - undisclosed process keeps correct solutions below 1.0.

Covers CL-13 (no unrequested process, wording or extra work is graded) and
CL-16 (recompute weights and the attainable maximum for compliant work).

Run: python3 item7_qc.py <bundle-path>
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

import math
import re
from collections.abc import Iterable
from typing import Final

from bundle_files import read_text
from bundle_model import Bundle
from grading_terms import OUTCOME_ONLY, PROCESS_DISCLOSURE
from qc_report import Finding, fail, ok, run_checker, warn
from rubric_audit import Concern, Grounding, Ruling, finding_for, reward_cap, rulings
from timing_limits import threshold_findings, timeout_call_findings

_TOTAL_CLAIM: Final = re.compile(
    r"positive (?:weight )?total(?:s)?[^\d]{0,16}(\d+)",
    re.IGNORECASE,
)
_PROCESS_WEIGHT_ZERO: Final = re.compile(
    r"#.*(?:process|trajectory).*weight\s*(?:=\s*)?0(?:\.0+)?\b",
    re.IGNORECASE,
)
_ATTAINABLE_TOL: Final = 1e-9
_TRAJECTORY_FAIL_SHARE: Final = 0.35
_TRAJECTORY_WARN_SHARE: Final = 0.20


def _route_findings(bundle: Bundle) -> Iterable[Finding]:
    for ruling in rulings(bundle):
        if ruling.concern is not Concern.ROUTE:
            continue
        finding = finding_for("I7-1", ruling)
        if finding is not None:
            yield finding


def _worklog_findings(bundle: Bundle) -> Iterable[Finding]:
    for ruling in rulings(bundle):
        if ruling.concern is not Concern.WORKLOG:
            continue
        finding = finding_for("I7-2", ruling)
        if finding is not None:
            yield finding


def _reward_cap_findings(bundle: Bundle) -> Iterable[Finding]:
    bundle_rulings = rulings(bundle)
    unstated = [r for r in bundle_rulings if r.grounding is Grounding.UNSTATED]
    if not unstated:
        yield ok("I7-3", "no undisclosed positive rulings; reward cap is 1.0.")
        return
    cap = reward_cap(bundle, bundle_rulings)
    if cap >= 1.0 - _ATTAINABLE_TOL:
        yield ok(
            "I7-3",
            f"undisclosed rulings do not cap the reward below 1.0 (cap {cap:.4f}).",
        )
        return
    yield fail(
        "I7-3",
        f"a solution that does exactly what instruction.md asks can be held as low as {cap:.4f} "
        f"(3def42a3 shipped 145 of 145 test points for reward 0.55).",
    )


def _attainable_max(bundle: Bundle) -> tuple[float, float, float]:
    test_pos = bundle.test_positive_total
    judge_pos = bundle.judge_positive_total
    weights = bundle.channel_weights
    w_test = float(weights.get("test_output", 0.0))
    w_judge = float(weights.get("judge", 0.0))
    attainable = w_test * test_pos + w_judge * judge_pos
    return attainable, w_test, w_judge


def _attainable_findings(bundle: Bundle) -> Iterable[Finding]:
    if not bundle.reward.loaded:
        yield warn(
            "I7-4",
            "tests/reward.toml did not load; attainable maximum cannot be computed.",
        )
        return
    test_pos = bundle.test_positive_total
    judge_pos = bundle.judge_positive_total
    attainable, w_test, w_judge = _attainable_max(bundle)
    if math.isclose(attainable, 1.0, abs_tol=_ATTAINABLE_TOL):
        yield ok(
            "I7-4",
            f"attainable maximum = 1.0 (test {w_test:g}*{test_pos:g} + judge {w_judge:g}*{judge_pos:g}).",
        )
    else:
        yield fail(
            "I7-4",
            f"attainable maximum {attainable:.6f} != 1.0 "
            f"(test {w_test:g}*{test_pos:g} + judge {w_judge:g}*{judge_pos:g}); "
            "a perfect compliant run cannot reach 1.0 (CL-16).",
        )
    if test_pos > 0 and not math.isclose(w_test, 0.5 / test_pos, rel_tol=1e-6):
        yield warn(
            "I7-4",
            f"weights.test_output={w_test:g} is not 0.5 / positive test total ({0.5 / test_pos:g}).",
        )
    if judge_pos > 0 and not math.isclose(w_judge, 0.5 / judge_pos, rel_tol=1e-6):
        yield warn(
            "I7-4",
            f"weights.judge={w_judge:g} is not 0.5 / positive judge total ({0.5 / judge_pos:g}).",
        )


def _positive_trajectory(bundle: Bundle) -> list:
    return [c for c in bundle.judge.criteria if c.positive and c.target == "trajectory"]


def _truth_claim_findings(bundle: Bundle) -> Iterable[Finding]:
    truth = bundle.truth
    if not truth:
        return
    allowed = {int(bundle.test_positive_total), int(bundle.judge_positive_total)}
    for match in _TOTAL_CLAIM.finditer(truth):
        claimed = int(match.group(1))
        if claimed not in allowed:
            yield fail(
                "I7-5",
                f"TRUTH.md claims a positive total of {claimed}; shipped totals are "
                f"test={bundle.test_positive_total:g}, judge={bundle.judge_positive_total:g}.",
            )


def _reward_comment_findings(bundle: Bundle) -> Iterable[Finding]:
    reward_path = bundle.root / "tests" / "reward.toml"
    reward_text = read_text(reward_path)
    if not reward_text or not _PROCESS_WEIGHT_ZERO.search(reward_text):
        return
    positives = _positive_trajectory(bundle)
    if not positives:
        return
    yield fail(
        "I7-5",
        f"tests/reward.toml comments claim process or trajectory weight 0 while the judge still carries "
        f"{len(positives)} positive trajectory criterion(s) (36d4fae7, 67f4edf5).",
    )


def _outcome_only_findings(bundle: Bundle) -> Iterable[Finding]:
    if not OUTCOME_ONLY.search(bundle.instruction_norm):
        return
    positives = _positive_trajectory(bundle)
    if not positives:
        return
    labels = ", ".join(c.label for c in positives[:3])
    extra = "" if len(positives) <= 3 else f" and {len(positives) - 3} more"
    yield fail(
        "I7-5",
        f"instruction.md declares outcome-only grading, but the judge pays for {len(positives)} "
        f"positive trajectory criterion(s): {labels}{extra}.",
    )


def _timing_findings(bundle: Bundle) -> Iterable[Finding]:
    yield from threshold_findings(bundle)
    yield from timeout_call_findings(bundle)


def _trajectory_share_findings(bundle: Bundle) -> Iterable[Finding]:
    # a710b00e shipped R12-R15 at weight 3 each, 12 of 31 positive judge points
    # (~39%) grading trajectory demonstrations rather than program outcomes.
    # Any share over 35% is a FAIL because the resulting reward rewards agents
    # for performing a specific demo even when the deliverable is correct;
    # 20-35% is a WARN when the instruction never tells the agent to surface
    # that process. The PROCESS_DISCLOSURE gate lets tasks that do ask for the
    # trajectory pass without noise.
    judge_total = bundle.judge_positive_total
    if judge_total <= 0:
        return
    trajectory = _positive_trajectory(bundle)
    if not trajectory:
        return
    trajectory_weight = sum(float(c.weight) for c in trajectory)
    share = trajectory_weight / judge_total
    if share < _TRAJECTORY_WARN_SHARE:
        return
    disclosed = bool(PROCESS_DISCLOSURE.search(bundle.corpus))
    labels = ", ".join(c.label for c in trajectory[:4])
    extra = "" if len(trajectory) <= 4 else f" and {len(trajectory) - 4} more"
    message = (
        f"positive trajectory criteria carry {trajectory_weight:g} of {judge_total:g} judge weight "
        f"({share * 100:.1f}%); criteria: {labels}{extra} (see a710b00e)."
    )
    if disclosed:
        yield warn(
            "I7-7",
            message + " Instruction discloses process grading, but confirm the share is intentional.",
        )
        return
    if share >= _TRAJECTORY_FAIL_SHARE:
        yield fail("I7-7", message)
    else:
        yield warn("I7-7", message)


CHECKS = (
    _route_findings,
    _worklog_findings,
    _reward_cap_findings,
    _attainable_findings,
    _truth_claim_findings,
    _reward_comment_findings,
    _outcome_only_findings,
    _timing_findings,
    _trajectory_share_findings,
)


if __name__ == "__main__":
    raise SystemExit(run_checker("item7_qc", CHECKS))
