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
import csv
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
_WINDOW_COLUMN_PAIRS: Final = (
    ("valid_from", "valid_to"),
    ("effective_from", "effective_to"),
    ("start_date", "end_date"),
    ("start", "end"),
    ("from_date", "to_date"),
    ("from", "to"),
    ("begin", "end"),
    ("begin_date", "end_date"),
    ("active_from", "active_to"),
    ("open", "close"),
    ("opens", "closes"),
)
_ORACLE_PREFIXES: Final = ("_window_", "_pick_", "_lookup_", "_find_", "_match_", "_select_", "_choose_", "_resolve_")
_ORACLE_SIGNALS: Final = frozenset({"bisect", "bisect_left", "bisect_right", "insort", "searchsorted"})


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


def _parse_window_cell(value: str) -> tuple[bool, str]:
    stripped = value.strip()
    if not stripped:
        return False, stripped
    return True, stripped


def _window_row_inverted(from_value: str, to_value: str) -> bool:
    # 7c2e77a1 shipped rate_families.csv rows where valid_from > valid_to; the
    # gold solve.py landed on those rows via bisect while the test oracle used
    # a linear scan, so the two oracles returned different cells and the agent
    # could not know which answer the grader would accept. A plain lexicographic
    # comparison catches ISO-8601 dates (2024-01-01 vs 2023-12-31), fixed-width
    # numeric strings, and alphabetically ordered codes; numeric strings of
    # different widths fall back to int() so "100" > "20" is not a false hit.
    from_ok, from_val = _parse_window_cell(from_value)
    to_ok, to_val = _parse_window_cell(to_value)
    if not from_ok or not to_ok:
        return False
    try:
        return float(from_val) > float(to_val)
    except ValueError:
        pass
    return from_val > to_val


def _csv_rows(path):
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.reader(handle)
            header = next(reader, None)
            if not header:
                return None, []
            return [col.strip().lower() for col in header], list(reader)
    except (OSError, UnicodeDecodeError, csv.Error):
        return None, []


def _window_column_indexes(header: list[str]) -> list[tuple[str, str, int, int]]:
    pairs: list[tuple[str, str, int, int]] = []
    for from_name, to_name in _WINDOW_COLUMN_PAIRS:
        if from_name in header and to_name in header:
            pairs.append((from_name, to_name, header.index(from_name), header.index(to_name)))
    return pairs


def _window_inversion_findings(bundle: Bundle) -> Iterable[Finding]:
    data_root = bundle.root / "environment" / "data"
    if not data_root.is_dir():
        return
    for csv_path in sorted(data_root.rglob("*.csv")):
        header, rows = _csv_rows(csv_path)
        if not header:
            continue
        pairs = _window_column_indexes(header)
        if not pairs:
            continue
        rel = csv_path.relative_to(bundle.root)
        for from_name, to_name, from_idx, to_idx in pairs:
            inversions: list[tuple[int, str, str]] = []
            for row_number, row in enumerate(rows, start=2):
                if from_idx >= len(row) or to_idx >= len(row):
                    continue
                if _window_row_inverted(row[from_idx], row[to_idx]):
                    inversions.append((row_number, row[from_idx].strip(), row[to_idx].strip()))
            if not inversions:
                continue
            preview = "; ".join(f"row {num} ({a} > {b})" for num, a, b in inversions[:3])
            extra = "" if len(inversions) <= 3 else f" and {len(inversions) - 3} more"
            yield fail(
                "I8-5",
                f"{rel} has {len(inversions)} row(s) where {from_name} > {to_name}: "
                f"{preview}{extra}; a bisect oracle and a linear-scan oracle will "
                "disagree on edge rows (see 7c2e77a1).",
            )


def _function_body_signals(func: ast.AST) -> frozenset[str]:
    signals: set[str] = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Name) and node.id in _ORACLE_SIGNALS:
            signals.add(node.id)
        if isinstance(node, ast.Attribute):
            if node.attr in _ORACLE_SIGNALS:
                signals.add(node.attr)
            base = node.value
            if isinstance(base, ast.Name) and base.id == "bisect":
                signals.add("bisect")
    return frozenset(signals)


def _function_table(tree: ast.AST) -> dict[str, frozenset[str]]:
    table: dict[str, frozenset[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            signals = _function_body_signals(node)
            if signals:
                table[node.name] = signals
    return table


def _oracle_disagreement_findings(bundle: Bundle) -> Iterable[Finding]:
    # 7c2e77a1 shipped a reference solve.py that used bisect to look up window
    # values and a test file that used a linear scan for the same lookup. Both
    # are correct on sorted data; neither is correct on the inverted rows I8-5
    # catches. If both files contain a lookup-shaped function that reaches for
    # bisect (or an equivalent binary-search primitive), the task has two
    # oracles that can disagree the moment data drifts out of sort order.
    solve = bundle.root / "solution" / "solve.py"
    if not solve.is_file():
        return
    solve_source = read_text(solve)
    try:
        solve_tree = ast.parse(solve_source)
    except SyntaxError:
        return
    solve_funcs = _function_table(solve_tree)
    if not solve_funcs:
        return
    test_funcs = _function_table(bundle.test_tree)
    if not test_funcs:
        return
    shared_names = set(solve_funcs) & set(test_funcs)
    for name in sorted(shared_names):
        yield warn(
            "I8-6",
            f"solution/solve.py and tests/test_output.py both define {name!r} using "
            f"{sorted(solve_funcs[name] | test_funcs[name])}; two oracles with the same "
            "name can disagree on edge-row lookups (see 7c2e77a1).",
        )
    reported_pairs: set[tuple[str, str]] = set()
    for solve_name, solve_signals in solve_funcs.items():
        if not any(solve_name.startswith(prefix) for prefix in _ORACLE_PREFIXES):
            continue
        for test_name, test_signals in test_funcs.items():
            if test_name == solve_name or test_name in shared_names:
                continue
            if not any(test_name.startswith(prefix) for prefix in _ORACLE_PREFIXES):
                continue
            if solve_signals.isdisjoint(_ORACLE_SIGNALS) and test_signals.isdisjoint(_ORACLE_SIGNALS):
                continue
            pair = tuple(sorted((solve_name, test_name)))
            if pair in reported_pairs:
                continue
            reported_pairs.add(pair)
            yield warn(
                "I8-6",
                f"solution/solve.py defines {solve_name!r} and tests/test_output.py defines "
                f"{test_name!r}; lookup helpers with different algorithms can return different "
                "rows at window boundaries (see 7c2e77a1).",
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
    _window_inversion_findings,
    _oracle_disagreement_findings,
)


if __name__ == "__main__":
    raise SystemExit(run_checker("item8_qc", CHECKS))
