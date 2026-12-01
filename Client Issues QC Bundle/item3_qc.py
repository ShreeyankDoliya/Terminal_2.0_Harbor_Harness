#!/usr/bin/env python3
"""Client Item 3 - graded tests come from other work than the instruction describes.

Run: python3 item3_qc.py <bundle-path>
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Final

from bundle_files import normalise
from bundle_model import Bundle
from qc_report import Finding, fail, ok, run_checker, warn
from source_scan import string_constants

_APP_PATH: Final = re.compile(r"/app/[A-Za-z0-9._/-]+")
_UUID: Final = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)
_FLAG: Final = re.compile(r"^--[a-z][a-z0-9-]+$")
_GLOB_CHARS: Final = frozenset("*?[{")


def _artifact_set(bundle: Bundle) -> tuple[frozenset[str], frozenset[str]]:
    paths: set[str] = set()
    bases: set[str] = set()
    for artifact in bundle.task.artifacts:
        trimmed = artifact.strip()
        if not trimmed:
            continue
        paths.add(trimmed)
        base = trimmed.rsplit("/", 1)[-1]
        if base:
            bases.add(base)
    return frozenset(paths), frozenset(bases)


def _has_suffix(path: str) -> bool:
    tail = path.rsplit("/", 1)[-1]
    return "." in tail and not tail.startswith(".")


def _related_to_artifact(path: str, artifact_paths: frozenset[str]) -> bool:
    cleaned = path.rstrip("/")
    for artifact in artifact_paths:
        trimmed = artifact.rstrip("/")
        if cleaned == trimmed:
            return True
        if cleaned.startswith(trimmed + "/"):
            return True
        if trimmed.startswith(cleaned + "/"):
            return True
    return False


def _grounded(path: str, bundle: Bundle, artifact_paths: frozenset[str]) -> bool:
    if bundle.in_corpus(path):
        return True
    if _related_to_artifact(path, artifact_paths):
        return True
    contains = bundle.image.contains(path)
    if contains is True:
        return True
    base = path.rsplit("/", 1)[-1]
    parent = path.rsplit("/", 1)[0]
    if not base or not bundle.in_corpus(base):
        return False
    if parent and bundle.in_corpus(parent):
        return True
    if parent and _related_to_artifact(parent, artifact_paths):
        return True
    return False


def _report_app_path(
    where: str, path: str, bundle: Bundle, artifact_paths: frozenset[str]
) -> Finding | None:
    if _grounded(path, bundle, artifact_paths):
        return None
    message = (
        f"{where} names {path!r} which is neither in instruction.md, a declared "
        "artifact, nor shipped to /app."
    )
    if _has_suffix(path):
        return fail("I3-1", message)
    return warn(
        "I3-1",
        f"{where} names directory {path!r} which is neither in instruction.md, "
        "a declared artifact, nor shipped to /app.",
    )


def _app_paths_from_tests(
    bundle: Bundle, artifact_paths: frozenset[str]
) -> Iterable[Finding]:
    seen: set[str] = set()
    for line, text in string_constants(bundle.test_tree):
        for match in _APP_PATH.finditer(text):
            path = match.group(0).rstrip("./,;:")
            if any(ch in path for ch in _GLOB_CHARS) or path in seen:
                continue
            seen.add(path)
            finding = _report_app_path(
                f"tests/test_output.py:{line}", path, bundle, artifact_paths
            )
            if finding is not None:
                yield finding


def _app_paths_from_judge(
    bundle: Bundle, artifact_paths: frozenset[str]
) -> Iterable[Finding]:
    seen: set[str] = set()
    for criterion in bundle.judge.criteria:
        if not criterion.positive:
            continue
        for match in _APP_PATH.finditer(criterion.description):
            path = match.group(0).rstrip("./,;:")
            if any(ch in path for ch in _GLOB_CHARS) or path in seen:
                continue
            seen.add(path)
            finding = _report_app_path(
                f"judge criterion {criterion.label!r}", path, bundle, artifact_paths
            )
            if finding is not None:
                yield finding


def _app_path_findings(bundle: Bundle) -> Iterable[Finding]:
    artifact_paths, _ = _artifact_set(bundle)
    yield from _app_paths_from_tests(bundle, artifact_paths)
    yield from _app_paths_from_judge(bundle, artifact_paths)


def _artifact_mentions(bundle: Bundle) -> Iterable[Finding]:
    paths, _ = _artifact_set(bundle)
    if not paths:
        yield ok("I3-2", "no artifacts declared in task.toml.")
        return
    instruction = bundle.instruction_norm
    for artifact in bundle.task.artifacts:
        trimmed = artifact.strip()
        if not trimmed:
            continue
        base = trimmed.rsplit("/", 1)[-1]
        if normalise(trimmed) in instruction:
            continue
        if base and normalise(base) in instruction:
            continue
        yield fail(
            "I3-2",
            f"artifact {trimmed!r} is declared in task.toml but never named in "
            "instruction.md; tests would grade an artifact the solver was not asked for.",
        )


def _own_uuid(bundle: Bundle) -> str:
    match = _UUID.search(bundle.name)
    if match:
        return match.group(0).lower()
    match = _UUID.search(bundle.task.name)
    if match:
        return match.group(0).lower()
    return ""


def _foreign_uuids(bundle: Bundle) -> Iterable[Finding]:
    own = _own_uuid(bundle)
    seen: set[str] = set()
    for match in _UUID.finditer(bundle.test_source):
        uid = match.group(0).lower()
        if uid == own or uid in seen:
            continue
        seen.add(uid)
        if bundle.in_corpus(uid):
            continue
        yield warn(
            "I3-3",
            f"tests/test_output.py mentions foreign UUID {uid!r}; this may be left "
            "over from another task bundle.",
        )
    for criterion in bundle.judge.criteria:
        for match in _UUID.finditer(criterion.description):
            uid = match.group(0).lower()
            if uid == own or uid in seen:
                continue
            seen.add(uid)
            if bundle.in_corpus(uid):
                continue
            yield warn(
                "I3-3",
                f"judge criterion {criterion.label!r} mentions foreign UUID {uid!r}.",
            )


def _flag_constants(bundle: Bundle) -> Iterable[Finding]:
    seen: set[str] = set()
    for line, text in string_constants(bundle.test_tree):
        stripped = text.strip()
        if not _FLAG.match(stripped) or stripped in seen:
            continue
        seen.add(stripped)
        if bundle.in_corpus(stripped):
            continue
        yield warn(
            "I3-4",
            f"tests/test_output.py:{line} compares against flag {stripped!r} which "
            "is not named in instruction.md or any shipped input.",
        )


CHECKS = (
    _app_path_findings,
    _artifact_mentions,
    _foreign_uuids,
    _flag_constants,
)


if __name__ == "__main__":
    raise SystemExit(run_checker("item3_qc", CHECKS))
