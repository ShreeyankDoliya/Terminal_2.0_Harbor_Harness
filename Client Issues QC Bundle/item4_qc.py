#!/usr/bin/env python3
"""Client Item 4 - rubric criteria pay for reference wording or unrequested work.

Run: python3 item4_qc.py <bundle-path>
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Final

from bundle_model import Bundle
from grading_terms import MECHANISM_API
from qc_report import Finding, fail, ok, run_checker
from rubric_audit import Concern, finding_for, rulings

_ITEM4: Final = {
    Concern.VERIFY: "I4-1",
    Concern.STYLE: "I4-2",
    Concern.WORDING: "I4-3",
    Concern.MESSAGE: "I4-4",
}


def _item4_rulings(bundle: Bundle) -> Iterable[Finding]:
    for ruling in rulings(bundle):
        check = _ITEM4.get(ruling.concern)
        if check is None:
            continue
        finding = finding_for(check, ruling)
        if finding is not None:
            yield finding


def _weight_summary(bundle: Bundle) -> Iterable[Finding]:
    judge_pos = bundle.judge_positive_total
    if judge_pos <= 0:
        yield ok(
            "I4-5",
            "no positive judge criteria; CL-13 wording and work-log risk does not apply.",
        )
        return
    trajectory = sum(
        criterion.weight
        for criterion in bundle.judge.criteria
        if criterion.positive and criterion.target == "trajectory"
    )
    share = trajectory / judge_pos
    yield ok(
        "I4-5",
        f"positive judge weight total {judge_pos:g}; trajectory share {share:.1%}.",
    )


def _mechanism_findings(bundle: Bundle) -> Iterable[Finding]:
    for criterion in bundle.judge.criteria:
        if not criterion.positive:
            continue
        seen: set[str] = set()
        unstated: list[str] = []
        for match in MECHANISM_API.finditer(criterion.description):
            token = match.group(0).strip()
            key = token.lower()
            if not token or key in seen:
                continue
            seen.add(key)
            if bundle.in_corpus(token):
                continue
            unstated.append(token)
        if unstated:
            quoted = ", ".join(repr(token) for token in unstated)
            yield fail(
                "I4-6",
                f"positive judge criterion {criterion.label!r} description names mechanism(s) {quoted} absent from instruction.md and shipped docs; rubric pays for an unrequested implementation route (see 4987872f).",
            )


CHECKS = (_item4_rulings, _weight_summary, _mechanism_findings)


if __name__ == "__main__":
    raise SystemExit(run_checker("item4_qc", CHECKS))
