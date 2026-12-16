"""Shared rubric audit for item 4 and item 7.

Classifies every positive judge criterion by the payment concerns it raises
(verification, style, wording, final message, work log, route step), grounds
each concern against the bundle's manifest or, when none is shipped, the
instruction, and exposes the attainable-reward cap for item 7.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, assert_never

from bundle_files import normalise
from bundle_model import (
    Bundle,
    Criterion,
    ManifestInvalid,
    ManifestMissing,
    ManifestParsed,
    Requirement,
)
from grading_terms import (
    FINAL_MESSAGE,
    PROCESS_DISCLOSURE,
    STYLE,
    TARGET_OBSERVABLES,
    VERIFY,
    WORKLOG,
    best_sentence,
)
from qc_report import Finding, fail, warn


class Concern(StrEnum):
    WORDING = "pays for wording absent from the instruction and inputs"
    STYLE = "pays for code style or structure"
    VERIFY = "pays for verification or extra work"
    MESSAGE = "pays for final-message content"
    WORKLOG = "pays for a work log or narrative"
    ROUTE = "pays for a process step"


class Grounding(StrEnum):
    STATED = "stated in the instruction"
    RESEMBLES = "resembles instruction wording without a direct quote"
    UNSTATED = "not stated in the instruction"


@dataclass(frozen=True, slots=True)
class Ruling:
    criterion: Criterion
    concern: Concern
    grounding: Grounding
    evidence: str


_QUOTED_DOUBLE: Final = re.compile(r'"([^"]{12,})"')
_QUOTED_CURLY: Final = re.compile("\u201c([^\u201d]{12,})\u201d")
_BACKTICKED: Final = re.compile(r"`([^`]{4,})`")
_QUOTED_SINGLE: Final = re.compile(r"(?<![A-Za-z])'([^']{12,})'(?![A-Za-z])")
_CALL_LIKE: Final = re.compile(r"\b([a-z_][a-z0-9_]{4,})\(")
_FILENAME: Final = re.compile(r"\A\S+\.\w{1,5}\Z")
_MESSAGE_TARGETS: Final = frozenset({"final_answer", "user_facing_message"})
_CLASS_TAGGED: Final = frozenset({Concern.VERIFY, Concern.STYLE, Concern.WORKLOG})


def _is_valueish(span: str) -> bool:
    cleaned = span.strip()
    if not cleaned or cleaned.startswith("/"):
        return True
    if _FILENAME.match(cleaned):
        return True
    non_space = [c for c in cleaned if not c.isspace()]
    if not non_space:
        return True
    letters = sum(1 for c in non_space if c.isalpha())
    return letters * 2 < len(non_space)


def _wording_spans(description: str) -> list[str]:
    spans: list[str] = []
    for pattern in (_QUOTED_DOUBLE, _QUOTED_CURLY, _BACKTICKED, _QUOTED_SINGLE):
        spans.extend(match.group(1) for match in pattern.finditer(description))
    spans.extend(match.group(1) + "()" for match in _CALL_LIKE.finditer(description))
    return [span for span in spans if not _is_valueish(span)]


def _concerns(bundle: Bundle, criterion: Criterion) -> list[Concern]:
    description = criterion.description
    found: list[Concern] = []
    spans = _wording_spans(description)
    if spans and any(not bundle.in_corpus(span) for span in spans):
        found.append(Concern.WORDING)
    if WORKLOG.search(description) and not WORKLOG.search(bundle.instruction_norm):
        found.append(Concern.WORKLOG)
    if STYLE.search(description):
        found.append(Concern.STYLE)
    target = criterion.target
    if target == "trajectory" and VERIFY.search(description):
        found.append(Concern.VERIFY)
    if target in _MESSAGE_TARGETS:
        found.append(Concern.MESSAGE)
    if target == "trajectory" and _CLASS_TAGGED.isdisjoint(found):
        found.append(Concern.ROUTE)
    return found


def _claim(bundle: Bundle, criterion: Criterion) -> Requirement | None:
    for requirement in bundle.requirements:
        if criterion.ident in requirement.graded_by:
            return requirement
        if criterion.name and criterion.name in requirement.graded_by:
            return requirement
    return None


def _class_pattern(concern: Concern) -> re.Pattern[str] | None:
    match concern:
        case Concern.VERIFY:
            return VERIFY
        case Concern.STYLE:
            return STYLE
        case Concern.ROUTE | Concern.MESSAGE | Concern.WORDING | Concern.WORKLOG:
            return None
        case unreachable:
            assert_never(unreachable)


def _ground_without_manifest(
    bundle: Bundle, criterion: Criterion, concern: Concern
) -> Grounding:
    match concern:
        case Concern.ROUTE:
            if PROCESS_DISCLOSURE.search(bundle.instruction_norm):
                return Grounding.RESEMBLES
            if best_sentence(criterion.description, bundle.instruction):
                return Grounding.RESEMBLES
            return Grounding.UNSTATED
        case Concern.MESSAGE:
            if not FINAL_MESSAGE.search(bundle.instruction_norm):
                return Grounding.UNSTATED
            overlap = best_sentence(criterion.description, bundle.instruction)
            return Grounding.STATED if overlap else Grounding.RESEMBLES
        case Concern.VERIFY:
            overlap = best_sentence(criterion.description, bundle.instruction, VERIFY)
            return Grounding.RESEMBLES if overlap else Grounding.UNSTATED
        case Concern.STYLE:
            overlap = best_sentence(criterion.description, bundle.instruction, STYLE)
            return Grounding.RESEMBLES if overlap else Grounding.UNSTATED
        case Concern.WORDING | Concern.WORKLOG:
            return Grounding.UNSTATED
        case unreachable:
            assert_never(unreachable)


def _ground_claimed(
    bundle: Bundle, criterion: Criterion, concern: Concern, requirement: Requirement
) -> Grounding:
    quote = normalise(requirement.quote)
    if not quote or quote not in bundle.instruction_norm:
        return Grounding.UNSTATED
    allowed = TARGET_OBSERVABLES.get(criterion.target)
    if allowed is not None and requirement.observable not in allowed:
        return Grounding.UNSTATED
    pattern = _class_pattern(concern)
    if pattern is None:
        structural = {Concern.MESSAGE, Concern.ROUTE}
        return Grounding.STATED if concern in structural else Grounding.UNSTATED
    return Grounding.STATED if pattern.search(quote) else Grounding.RESEMBLES


def _ground(bundle: Bundle, criterion: Criterion, concern: Concern) -> Grounding:
    match bundle.manifest:
        case ManifestParsed():
            requirement = _claim(bundle, criterion)
            if requirement is None:
                return Grounding.UNSTATED
            return _ground_claimed(bundle, criterion, concern, requirement)
        case ManifestMissing() | ManifestInvalid():
            return _ground_without_manifest(bundle, criterion, concern)
        case unreachable:
            assert_never(unreachable)


def _evidence(criterion: Criterion, concern: Concern, grounding: Grounding) -> str:
    excerpt = criterion.description[:110]
    return (
        f"{criterion.label} (target {criterion.target or 'unset'},"
        f" weight {criterion.weight:+g}) {concern.value};"
        f" {grounding.value}; {excerpt}"
    )


def rulings(bundle: Bundle) -> list[Ruling]:
    verdicts: list[Ruling] = []
    for criterion in bundle.judge.criteria:
        if not criterion.positive:
            continue
        for concern in _concerns(bundle, criterion):
            grounding = _ground(bundle, criterion, concern)
            verdicts.append(
                Ruling(criterion, concern, grounding, _evidence(criterion, concern, grounding))
            )
    return verdicts


def finding_for(check: str, ruling: Ruling) -> Finding | None:
    match ruling.grounding:
        case Grounding.STATED:
            return None
        case Grounding.RESEMBLES:
            return warn(check, ruling.evidence)
        case Grounding.UNSTATED:
            return fail(check, ruling.evidence)
        case unreachable:
            assert_never(unreachable)


def reward_cap(bundle: Bundle, verdicts: Iterable[Ruling]) -> float:
    at_risk: dict[str, float] = {}
    for ruling in verdicts:
        if ruling.grounding is not Grounding.UNSTATED:
            continue
        key = ruling.criterion.ident or ruling.criterion.name or ruling.criterion.description[:40]
        at_risk[key] = ruling.criterion.weight
    if not at_risk:
        return 1.0
    judge_pos = bundle.judge_positive_total
    weights = bundle.channel_weights
    paid = sum(weight for weight in weights.values() if weight > 0)
    if judge_pos <= 0 or paid <= 0:
        return 1.0
    judge_share = weights.get("judge", 0.0) / paid
    return 1.0 - judge_share * sum(at_risk.values()) / judge_pos
