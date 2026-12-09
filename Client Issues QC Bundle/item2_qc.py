#!/usr/bin/env python3
"""Client Item 2 - graded tests check behaviour the instruction never states.

Run: python3 item2_qc.py <bundle-path>
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from typing import Final, assert_never

from bundle_files import normalise
from bundle_model import Bundle, ManifestInvalid, ManifestMissing, ManifestParsed
from grading_terms import INVARIANT_LOOP, TARGET_OBSERVABLES
from qc_report import Finding, fail, ok, run_checker, warn
from source_scan import string_constants

_OPEN_STRONG: Final = re.compile(
    r"settled by neither"
    r"|not (?:settled|specified|defined|documented|covered|decided)\s+"
    r"(?:by|in)\s+(?:the|any|its)?\s*"
    r"(?:spec|specification|contract|notes|documentation|docs)"
    r"|left (?:open|unspecified|undefined)"
    r"|deciding how [^.]{0,80}is part of the task",
    re.IGNORECASE,
)
_OPEN_SOFT: Final = re.compile(
    r"up to you|at your discretion|any reasonable"
    r"|your (?:own )?choice|you may choose",
    re.IGNORECASE,
)
_MD_NAME: Final = re.compile(r"\b([A-Za-z0-9_][A-Za-z0-9_.-]*\.md)\b")


def _manifest_status(bundle: Bundle) -> Iterable[Finding]:
    match bundle.manifest:
        case ManifestMissing():
            yield warn(
                "I2-1",
                "solution/requirements.toml is absent; CL-11 cannot confirm every "
                "graded behaviour maps to an actual requirement from this bundle alone.",
            )
        case ManifestInvalid(reason=reason):
            yield fail("I2-1", f"solution/requirements.toml could not be parsed: {reason}.")
        case ManifestParsed(requirements=requirements):
            yield ok("I2-1", f"solution/requirements.toml parses with {len(requirements)} requirement(s).")
        case unreachable:
            assert_never(unreachable)


def _check_quotes(bundle: Bundle) -> Iterable[Finding]:
    if not isinstance(bundle.manifest, ManifestParsed):
        return
    for requirement in bundle.requirements:
        quote = requirement.quote.strip()
        if not quote:
            yield fail("I2-2", f"{requirement.ident} has an empty instruction_quote.")
            continue
        if normalise(quote) not in bundle.instruction_norm:
            excerpt = quote[:70] + ("..." if len(quote) > 70 else "")
            yield fail(
                "I2-2",
                f"{requirement.ident} quotes \"{excerpt}\" which is not in instruction.md.",
            )


def _claimed_names(bundle: Bundle) -> set[str]:
    claimed: set[str] = set()
    for requirement in bundle.requirements:
        for name in requirement.graded_by:
            claimed.add(name)
    return claimed


def _check_positive_coverage(bundle: Bundle) -> Iterable[Finding]:
    if not isinstance(bundle.manifest, ManifestParsed):
        return
    claimed = _claimed_names(bundle)
    for name, weight in bundle.registrations.items():
        if weight > 0 and name not in claimed:
            yield fail(
                "I2-3",
                f"positive test {name!r} (weight {weight:g}) is not claimed by any requirement.graded_by.",
            )
    for criterion in bundle.judge.criteria:
        if not criterion.positive:
            continue
        if criterion.ident not in claimed and criterion.name not in claimed:
            yield fail(
                "I2-3",
                f"positive judge criterion {criterion.label!r} is not claimed by any requirement.graded_by.",
            )


def _check_negative_coverage(bundle: Bundle) -> Iterable[Finding]:
    if not isinstance(bundle.manifest, ManifestParsed):
        return
    claimed = _claimed_names(bundle)
    for name, weight in bundle.registrations.items():
        if weight < 0 and name not in claimed:
            yield fail(
                "I2-4",
                f"negative test {name!r} (weight {weight:g}) is not claimed; CL-11 requires penalty grounds to map to a requirement.",
            )
    for criterion in bundle.judge.criteria:
        if criterion.weight >= 0:
            continue
        if criterion.ident not in claimed and criterion.name not in claimed:
            yield fail(
                "I2-4",
                f"negative judge criterion {criterion.label!r} (weight {criterion.weight:g}) is not claimed; penalty grounds must be bound to a requirement.",
            )


def _check_graded_by_resolves(bundle: Bundle) -> Iterable[Finding]:
    if not isinstance(bundle.manifest, ManifestParsed):
        return
    known: set[str] = set(bundle.registrations)
    for criterion in bundle.judge.criteria:
        known.add(criterion.ident)
        if criterion.name:
            known.add(criterion.name)
    for requirement in bundle.requirements:
        for name in requirement.graded_by:
            if name and name not in known:
                yield fail(
                    "I2-5",
                    f"{requirement.ident} graded_by {name!r} resolves to neither a registered test nor a judge criterion.",
                )


def _open_case_phrases(bundle: Bundle) -> Iterable[Finding]:
    instruction = bundle.instruction
    for match in _OPEN_STRONG.finditer(instruction):
        snippet = instruction[max(0, match.start() - 20):match.end() + 40].strip().replace("\n", " ")
        yield fail(
            "I2-6",
            f"instruction.md declares an open case ('{match.group(0)}'); graded acceptance may not be left open (see 4ef4340d, 11750b7a). Context: '{snippet[:120]}'.",
        )
    for match in _OPEN_SOFT.finditer(instruction):
        snippet = instruction[max(0, match.start() - 20):match.end() + 40].strip().replace("\n", " ")
        yield warn(
            "I2-6",
            f"instruction.md uses a soft-discretion phrase ('{match.group(0)}'); confirm any graded acceptance under it is pinned. Context: '{snippet[:120]}'.",
        )


def _artifact_basenames(bundle: Bundle) -> set[str]:
    out: set[str] = set()
    for artifact in bundle.task.artifacts:
        trimmed = artifact.strip()
        if not trimmed:
            continue
        out.add(trimmed)
        base = trimmed.rsplit("/", 1)[-1]
        if base:
            out.add(base)
    return out


def _md_references(bundle: Bundle) -> list[tuple[str, int, str]]:
    refs: list[tuple[str, int, str]] = []
    for line, text in string_constants(bundle.test_tree):
        for match in _MD_NAME.finditer(text):
            refs.append(("tests/test_output.py", line, match.group(1)))
    for criterion in bundle.judge.criteria:
        for match in _MD_NAME.finditer(criterion.description):
            refs.append(("tests/judge.toml", 0, match.group(1)))
    return refs


def _check_md_references(bundle: Bundle) -> Iterable[Finding]:
    artifacts = _artifact_basenames(bundle)
    for location, line, name in _md_references(bundle):
        if name in artifacts:
            continue
        if bundle.in_corpus(name):
            continue
        where = f"{location}:{line}" if line else location
        yield fail(
            "I2-7",
            f"{where} names {name!r} which is not in instruction.md, not shipped to /app, and not a declared artifact.",
        )


def _target_sanity(bundle: Bundle) -> Iterable[Finding]:
    if not isinstance(bundle.manifest, ManifestParsed):
        return
    by_name: dict[str, str] = {}
    for criterion in bundle.judge.criteria:
        by_name[criterion.ident] = criterion.target
        if criterion.name:
            by_name[criterion.name] = criterion.target
    for requirement in bundle.requirements:
        for name in requirement.graded_by:
            target = by_name.get(name, "")
            if not target:
                continue
            allowed = TARGET_OBSERVABLES.get(target, frozenset())
            if allowed and requirement.observable not in allowed:
                yield fail(
                    "I2-3",
                    f"{requirement.ident} observable {requirement.observable!r} does not match criterion {name!r} target {target!r} (CL-11).",
                )


def _invariant_loop_findings(bundle: Bundle) -> Iterable[Finding]:
    hit = INVARIANT_LOOP.search(bundle.instruction)
    if hit is None:
        return
    promise = hit.group(0).strip()
    for node in ast.walk(bundle.test_tree):
        if not isinstance(node, (ast.For, ast.While)):
            continue
        early_exits: list[ast.stmt] = []
        mutations_after: list[ast.stmt] = []
        saw_early_exit = False
        for stmt in node.body:
            if isinstance(stmt, ast.If):
                for sub in ast.walk(stmt):
                    if sub is stmt:
                        continue
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.For, ast.While)):
                        continue
                    if isinstance(sub, (ast.Return, ast.Continue, ast.Break)):
                        early_exits.append(sub)
                        saw_early_exit = True
                        break
            elif saw_early_exit and isinstance(stmt, (ast.AugAssign, ast.Assign)):
                mutations_after.append(stmt)
        if not early_exits:
            continue
        first_exit = early_exits[0]
        exit_kind = type(first_exit).__name__.lower()
        where = f"tests/test_output.py:{node.lineno}"
        if mutations_after:
            yield fail(
                "I2-8",
                f"{where} loop uses early {exit_kind} at line {first_exit.lineno} before state mutation at line {mutations_after[0].lineno}; instruction invariant {promise!r} promises every iteration runs through the loop (see 4e2f6925).",
            )
        else:
            yield warn(
                "I2-8",
                f"{where} loop uses early {exit_kind} at line {first_exit.lineno}; confirm it does not skip iterations the instruction invariant {promise!r} promises (see 4e2f6925).",
            )


CHECKS = (
    _manifest_status,
    _check_quotes,
    _check_positive_coverage,
    _target_sanity,
    _check_negative_coverage,
    _check_graded_by_resolves,
    _open_case_phrases,
    _check_md_references,
    _invariant_loop_findings,
)


if __name__ == "__main__":
    raise SystemExit(run_checker("item2_qc", CHECKS))
