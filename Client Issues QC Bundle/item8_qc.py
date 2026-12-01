#!/usr/bin/env python3
"""Client Item 8 - the answer key is wrong or uses data the solver cannot see.

Covers CL-7 (referenced inputs exist at the stage where needed), CL-10 (expected
answers trace to visible inputs under the contract) and CL-17 (independently
recompute the answer key). I8-1 confirms every /app path named in instruction.md
or in a positive judge criterion is shipped. I8-2 checks held-out references in
the test source against instruction disclosure. I8-3 keeps the reference
solution from reading private material. I8-4 warns when figures the judge pays
for do not appear in TRUTH.md.

Run: python3 item8_qc.py <bundle-path>
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from typing import Final

from bundle_files import read_text
from bundle_model import Bundle
from grading_terms import HELDOUT, HELDOUT_DISCLOSURE
from qc_report import Finding, fail, run_checker, warn
from source_scan import string_constants

_APP_PATH: Final = re.compile(r"/app/[A-Za-z0-9._/-]+")
_SOLUTION_PATH: Final = re.compile(r"/solution/[A-Za-z0-9._/-]+")
_NUMERIC: Final = re.compile(r"\b\d{4,}\b|\b\d+\.\d+\b")
_GLOB_CHARS: Final = frozenset("*?[{<")
_ALLOWED_SOLUTION: Final = frozenset({"solve.py", "solve.sh", "TRUTH.md", "requirements.toml"})
_INSTRUCTION_NAME: Final = "instruction.md"


def _clean_path(raw: str) -> str:
    return raw.rstrip(".,;:)").rstrip("/")


def _has_glob(path: str) -> bool:
    return any(char in _GLOB_CHARS for char in path)


def _artifact_covers(path: str, artifacts: tuple[str, ...]) -> bool:
    for artifact in artifacts:
        trimmed = artifact.rstrip("/")
        if not trimmed:
            continue
        if path == trimmed:
            return True
        if path.startswith(trimmed + "/"):
            return True
        if trimmed.startswith(path + "/"):
            return True
    return False


def _under_mount(path: str, mounts: frozenset[str]) -> bool:
    for mount in mounts:
        root = mount.rstrip("/")
        if not root:
            continue
        if path == root or path.startswith(root + "/"):
            return True
    return False


def _check_app_path(bundle: Bundle, source: str, path: str) -> Finding | None:
    if _has_glob(path):
        return None
    if _artifact_covers(path, bundle.task.artifacts):
        return None
    contains = bundle.image.contains(path)
    if contains is True:
        return None
    if contains is False:
        return fail(
            "I8-1",
            f"{source} names {path!r} which sits under a shipped COPY root but is not present in the image (CL-7).",
        )
    if _under_mount(path, bundle.image.mounts):
        return fail(
            "I8-1",
            f"{source} names {path!r} under an input mount but environment/ does not ship it (CL-7).",
        )
    return None


def _instruction_app_paths(bundle: Bundle) -> Iterable[Finding]:
    seen: set[str] = set()
    for match in _APP_PATH.finditer(bundle.instruction):
        path = _clean_path(match.group(0))
        if path in seen:
            continue
        seen.add(path)
        finding = _check_app_path(bundle, "instruction.md", path)
        if finding is not None:
            yield finding


def _criterion_app_paths(bundle: Bundle) -> Iterable[Finding]:
    seen: set[tuple[str, str]] = set()
    for criterion in bundle.judge.criteria:
        if not criterion.positive:
            continue
        for match in _APP_PATH.finditer(criterion.description):
            path = _clean_path(match.group(0))
            key = (criterion.label, path)
            if key in seen:
                continue
            seen.add(key)
            finding = _check_app_path(bundle, f"positive judge criterion {criterion.label!r}", path)
            if finding is not None:
                yield finding


def _instruction_file_reads(bundle: Bundle) -> Iterable[Finding]:
    if bundle.image.contains("/app/instruction.md") is True:
        return
    seen: set[str] = set()
    for criterion in bundle.judge.criteria:
        if not criterion.positive:
            continue
        if _INSTRUCTION_NAME not in criterion.description:
            continue
        if criterion.label in seen:
            continue
        seen.add(criterion.label)
        yield fail(
            "I8-1",
            f"positive judge criterion {criterion.label!r} names {_INSTRUCTION_NAME!r} but /app/instruction.md is not shipped; CL-7 requires the file to exist for the agent to read.",
        )


def _heldout_findings(bundle: Bundle) -> Iterable[Finding]:
    matches = list(HELDOUT.finditer(bundle.test_source))
    if not matches:
        return
    sample = sorted({match.group(0) for match in matches})[:5]
    disclosed = HELDOUT_DISCLOSURE.search(bundle.instruction) is not None
    if disclosed:
        yield warn(
            "I8-2",
            f"tests/test_output.py references held-out inputs ({', '.join(sample)}); instruction discloses later runs on other inputs. Confirm every held-out slice resolves at grade time (053293ae bits 4 and 64).",
        )
        return
    yield fail(
        "I8-2",
        f"tests/test_output.py references held-out inputs ({', '.join(sample)}) but instruction.md does not disclose that other inputs will be used (CL-7).",
    )


def _solve_py_findings(bundle: Bundle) -> Iterable[Finding]:
    solve = bundle.root / "solution" / "solve.py"
    if not solve.is_file():
        return
    source = read_text(solve)
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        yield fail(
            "I8-3",
            f"solution/solve.py has a syntax error ({exc.msg}); the reference cannot be audited.",
        )
        return
    for line, value in string_constants(tree):
        if not value:
            continue
        basename = value.rsplit("/", 1)[-1]
        if value.startswith("/solution/") and not value.endswith((".py", ".sh")):
            yield fail(
                "I8-3",
                f"solution/solve.py:{line} reads {value!r}; the reference must not depend on private material under /solution (CL-8).",
            )
            continue
        if value == "/tests" or value.startswith("/tests/"):
            yield fail(
                "I8-3",
                f"solution/solve.py:{line} reads {value!r}; /tests is the verifier container and is not visible to the agent (CL-9).",
            )
            continue
        if value.startswith("/logs/verifier"):
            yield fail(
                "I8-3",
                f"solution/solve.py:{line} reads {value!r}; grader output must not seed the reference.",
            )
            continue
        if basename == "TRUTH.md":
            yield fail(
                "I8-3",
                f"solution/solve.py:{line} reads {value!r}; TRUTH.md is a reference artifact, not a shipped input (CL-8).",
            )


def _solve_sh_findings(bundle: Bundle) -> Iterable[Finding]:
    solve = bundle.root / "solution" / "solve.sh"
    if not solve.is_file():
        return
    text = read_text(solve)
    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        for match in _SOLUTION_PATH.finditer(raw):
            path = _clean_path(match.group(0))
            basename = path.rsplit("/", 1)[-1]
            if basename.endswith((".py", ".sh")):
                continue
            yield fail(
                "I8-3",
                f"solution/solve.sh:{number} references {path!r}; CL-8 forbids pulling private material from /solution.",
            )


def _solution_extras(bundle: Bundle) -> Iterable[Finding]:
    solution = bundle.root / "solution"
    if not solution.is_dir():
        return
    extras: list[str] = []
    for path in sorted(solution.iterdir()):
        if path.is_dir():
            continue
        if path.name not in _ALLOWED_SOLUTION:
            extras.append(path.name)
    if extras:
        yield warn(
            "I8-3",
            f"solution/ carries extra file(s) {extras}; CL-8 wants the reference source limited to solve.py, solve.sh, TRUTH.md, and requirements.toml.",
        )


def _figure_in_truth(figure: str, truth: str) -> bool:
    if figure in truth:
        return True
    if "," in figure:
        return figure.replace(",", "") in truth
    return False


def _figure_findings(bundle: Bundle) -> Iterable[Finding]:
    truth = bundle.truth
    if not truth:
        yield warn(
            "I8-4",
            "solution/TRUTH.md is missing; CL-17 cannot be independently recomputed from this bundle.",
        )
        return
    seen: set[tuple[str, str]] = set()
    for criterion in bundle.judge.criteria:
        if not criterion.positive:
            continue
        for match in _NUMERIC.finditer(criterion.description):
            figure = match.group(0)
            key = (criterion.label, figure)
            if key in seen:
                continue
            seen.add(key)
            if not _figure_in_truth(figure, truth):
                yield warn(
                    "I8-4",
                    f"positive judge criterion {criterion.label!r} names figure {figure!r} that does not appear in TRUTH.md (CL-17).",
                )


CHECKS = (
    _instruction_app_paths,
    _criterion_app_paths,
    _instruction_file_reads,
    _heldout_findings,
    _solve_py_findings,
    _solve_sh_findings,
    _solution_extras,
    _figure_findings,
)


if __name__ == "__main__":
    raise SystemExit(run_checker("item8_qc", CHECKS))
