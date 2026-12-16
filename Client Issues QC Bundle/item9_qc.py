#!/usr/bin/env python3
"""Gate 09 - Crucible QC: bundle hygiene the Crucible audit holds a task on.

CR-2 judge annotations, CR-3 weights on the 1/3/5 scale, CR-11 Harbor
release pin, CR-17 clean bundle, CR-18 environment/.dockerignore, CR-19 test
code that hides faults or duplicates, CR-20 recorded scores that agree with
the verifier's reward details.

Run: python3 item9_qc.py <bundle-path>
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

import ast
import json
import os
import re
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import Final

from bundle_files import read_text, table_at, text_at
from bundle_model import Bundle
from qc_report import Finding, fail, ok, run_checker, warn
from source_scan import dotted

_SCALE: Final = frozenset({1.0, 3.0, 5.0})
_RELEASE: Final = re.compile(r"^\d+\.\d+\.\d+$")
_EXCLUDE_ALL: Final = frozenset({"*", "**", "**/*"})
_JUNK_RULES: Final = ("**/__pycache__", "**/*.pyc", "**/.DS_Store")
_CATCH_ALL: Final = frozenset({"Exception", "BaseException"})
# Programming faults: catching one hides a broken test rather than a missing input.
_FAULTS: Final = frozenset(
    {
        "NameError",
        "AttributeError",
        "ImportError",
        "SyntaxError",
        "UnboundLocalError",
        "NotImplementedError",
        "RecursionError",
        "MemoryError",
        "AssertionError",
        "SystemError",
    }
)
_PARSERS: Final = frozenset(
    {"ast.parse", "compile", "json.loads", "json.load", "tomllib.loads", "tomllib.load", "yaml.safe_load"}
)
_UNORDERED: Final = frozenset({"set", "frozenset"})
_FRACTION_TOL: Final = 2e-4
_PERCENT_TOL: Final = 0.02


# --- CR-3 weights ------------------------------------------------------------


def _weight_findings(bundle: Bundle) -> Iterable[Finding]:
    bad = 0
    for name, weight in bundle.registrations.items():
        if weight not in _SCALE:
            bad += 1
            yield fail("CR-3", f"test {name!r} has weight {weight:g}; use 1, 3 or 5.")
    for criterion in bundle.judge.criteria:
        if criterion.weight not in _SCALE:
            bad += 1
            yield fail("CR-3", f"judge criterion {criterion.label!r} has weight {criterion.weight:g}; use 1, 3 or 5.")
    if not bad:
        yield ok("CR-3", "every test and judge weight is 1, 3 or 5.")


# --- CR-2 annotations --------------------------------------------------------


def _annotation_findings(bundle: Bundle) -> Iterable[Finding]:
    raw = bundle.judge.file.table.get("criterion", [])
    if not isinstance(raw, list) or not raw:
        return
    missing = 0
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            continue
        label = str(entry.get("id") or entry.get("name") or f"#{index + 1}")
        annotations = entry.get("annotations")
        table = annotations if isinstance(annotations, dict) else {}
        for key in ("obligation", "dimension"):
            value = table.get(key)
            if not isinstance(value, str) or not value.strip():
                missing += 1
                yield fail("CR-2", f"judge criterion {label!r} has no annotations.{key}.")
    if not missing:
        yield ok("CR-2", f"all {len(raw)} judge criteria carry obligation and dimension.")


# --- CR-11 Harbor release ----------------------------------------------------


def _release_findings(bundle: Bundle) -> Iterable[Finding]:
    task = bundle._task_file
    if not task.loaded:
        yield fail("CR-11", "task.toml is missing or does not parse.")
        return
    release = text_at(table_at(task.table, "metadata"), "harbor_release")
    if not release:
        yield fail("CR-11", "task.toml [metadata] has no harbor_release.")
    elif not _RELEASE.match(release):
        yield fail("CR-11", f"task.toml [metadata].harbor_release = {release!r} is not one exact X.Y.Z release.")
    else:
        yield ok("CR-11", f"harbor_release = {release!r}.")


# --- CR-17 clean bundle ------------------------------------------------------


def _clean_findings(bundle: Bundle) -> Iterable[Finding]:
    dirty = 0
    for folder, dirs, files in os.walk(bundle.root):
        dirs[:] = [d for d in dirs if d != ".git"]
        here = Path(folder)
        relative = here.relative_to(bundle.root)
        recorded = relative.parts[:1] == ("trajectories",)
        for name in files:
            if name == ".DS_Store" or (name.endswith(".pyc") and not recorded):
                dirty += 1
                yield fail("CR-17", f"{(relative / name).as_posix()} must not ship; delete it.")
        if not recorded:
            for name in dirs:
                if name == "__pycache__":
                    dirty += 1
                    yield fail("CR-17", f"{(relative / name).as_posix()}/ must not ship; delete it.")
    if not dirty:
        yield ok("CR-17", "no .DS_Store, __pycache__ or .pyc files in the bundle.")


# --- CR-18 environment/.dockerignore -----------------------------------------


def _ignore_lines(path: Path) -> list[str]:
    out: list[str] = []
    for line in read_text(path).splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            out.append(stripped)
    return out


def _dockerignore_findings(bundle: Bundle) -> Iterable[Finding]:
    environment = bundle.root / "environment"
    path = environment / ".dockerignore"
    if not path.is_file():
        yield fail("CR-18", "environment/.dockerignore is missing; exclude everything, then re-include the data.")
        return
    lines = _ignore_lines(path)
    rules = [line.strip("/").removeprefix("./") for line in lines]
    if not any(rule in _EXCLUDE_ALL for rule in rules):
        yield fail("CR-18", "environment/.dockerignore has no '*' rule; exclude everything, then re-include the data.")
        return
    found = True
    for rule in rules:
        if not rule.startswith("!"):
            continue
        target = rule[1:].strip("/").removeprefix("./")
        if not any(environment.glob(target)):
            found = False
            yield warn("CR-18", f"environment/.dockerignore re-includes {target!r}, which does not exist.")
    missing = [junk for junk in _JUNK_RULES if junk not in rules]
    if missing:
        yield warn("CR-18", f"environment/.dockerignore does not exclude {missing}; re-included folders may ship them.")
    if found and not missing:
        yield ok("CR-18", "environment/.dockerignore excludes everything except the re-included data.")


# --- CR-19 test code ---------------------------------------------------------


def _handler_names(handler: ast.ExceptHandler) -> list[str]:
    node = handler.type
    if node is None:
        return []
    elements = node.elts if isinstance(node, ast.Tuple) else [node]
    return [dotted(element).rsplit(".", 1)[-1] for element in elements]


def _calls(statements: list[ast.stmt]) -> set[str]:
    return {
        dotted(node.func)
        for statement in statements
        for node in ast.walk(statement)
        if isinstance(node, ast.Call)
    }


def _falsy_return(handler: ast.ExceptHandler) -> bool:
    returns = [node for node in ast.walk(handler) if isinstance(node, ast.Return)]
    return bool(returns) and all(
        node.value is None or (isinstance(node.value, ast.Constant) and not node.value.value) for node in returns
    )


def _criterion_function(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(dotted(dec.func if isinstance(dec, ast.Call) else dec).endswith("criterion") for dec in function.decorator_list)


def _fault_allowed(name: str, node: ast.Try, handler: ast.ExceptHandler, in_criterion: bool) -> bool:
    if name == "AssertionError":
        return in_criterion and _falsy_return(handler)
    if name in {"SyntaxError", "RecursionError"}:
        return bool(_calls(node.body) & _PARSERS)
    return False


def _handler_issues(node: ast.Try, in_test: bool, in_criterion: bool, visible: str) -> Iterator[tuple[int, str]]:
    for handler in node.handlers:
        if any(isinstance(sub, ast.Raise) for sub in ast.walk(handler)):
            continue
        names = _handler_names(handler)
        if not names and in_test:
            yield handler.lineno, "bare 'except:' hides test failures"
        for name in names:
            if name in _CATCH_ALL and in_test:
                yield handler.lineno, f"'except {name}' inside a test hides its failures"
            elif name in _FAULTS and name not in visible and not _fault_allowed(name, node, handler, in_criterion):
                yield handler.lineno, f"'except {name}' hides a programming fault; catch the exact cause"


def _exception_issues(node: ast.AST, visible: str, in_test: bool = False, in_criterion: bool = False) -> Iterator[tuple[int, str]]:
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        in_test = in_test or node.name.startswith("test")
        in_criterion = _criterion_function(node)
    elif isinstance(node, ast.ClassDef):
        in_criterion = False
    elif isinstance(node, ast.Try):
        yield from _handler_issues(node, in_test, in_criterion, visible)
    for child in ast.iter_child_nodes(node):
        yield from _exception_issues(child, visible, in_test, in_criterion)


def _unordered_issues(tree: ast.AST) -> Iterator[tuple[int, str]]:
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare) or not any(isinstance(op, ast.Eq | ast.NotEq) for op in node.ops):
            continue
        for side in (node.left, *node.comparators):
            if isinstance(side, ast.Call) and dotted(side.func) in _UNORDERED and len(side.args) == 1:
                yield node.lineno, f"'{dotted(side.func)}(...)' comparison ignores duplicates; compare sorted lists"
                break


def _test_code_findings(bundle: Bundle) -> Iterable[Finding]:
    tests = bundle.root / "tests"
    visible = bundle.instruction
    flagged = 0
    for path in sorted(tests.glob("*.py")):
        try:
            tree = ast.parse(read_text(path))
        except SyntaxError:
            continue
        issues = sorted({*_exception_issues(tree, visible), *_unordered_issues(tree)})
        for line, message in issues:
            flagged += 1
            yield warn("CR-19", f"tests/{path.name}:{line} {message}.")
    if not flagged:
        yield ok("CR-19", "no fault-hiding handlers and no set() comparisons in tests/.")


# --- CR-20 recorded scores ---------------------------------------------------


def _json(path: Path) -> Mapping[str, object] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(read_text(path))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _number(data: Mapping[str, object] | None, *keys: str) -> float | None:
    value: object = data
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _channels(details: Mapping[str, object]) -> dict[str, tuple[float, float]] | None:
    reward = details.get("reward")
    components = reward.get("components") if isinstance(reward, dict) else None
    if not isinstance(components, list):
        return None
    out: dict[str, tuple[float, float]] = {}
    for component in components:
        if not isinstance(component, dict):
            continue
        weight = _number(component, "weight")
        score = _number(component, "detail", "score")
        name = component.get("name")
        if isinstance(name, str) and weight is not None and score is not None:
            out[name] = (weight, score)
    return out or None


class _Run:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.problems: list[str] = []
        self.test = 0.0
        self.judge = 0.0
        self.combined = 0.0

    def compare(self, label: str, value: float | None, expected: float, tolerance: float) -> None:
        if value is not None and abs(value - expected) > tolerance:
            self.problems.append(f"{label} = {value:g}, expected {expected:g}")


def _score_run(folder: Path, weights: Mapping[str, float]) -> _Run | str:
    details = _json(folder / "verifier" / "reward-details.json")
    if details is None:
        return "has no readable verifier/reward-details.json"
    channels = _channels(details)
    if channels is None:
        return "verifier/reward-details.json lists no channel scores"
    run = _Run(folder)
    for name, (weight, _) in channels.items():
        if name in weights and abs(weight - weights[name]) > 1e-9:
            run.problems.append(f"was graded with {name} weight {weight:g}, reward.toml says {weights[name]:g}; regrade")
    total = sum(weight for weight, _ in channels.values())
    run.combined = sum(weight * score for weight, score in channels.values()) / total if total else 0.0
    run.test = channels.get("test_output", (0.0, 0.0))[1]
    run.judge = channels.get("judge", (0.0, 0.0))[1]
    run.compare("reward-details.json score", _number(details, "reward", "score"), run.combined, _FRACTION_TOL)
    run.compare("reward_raw.json reward", _number(_json(folder / "verifier" / "reward_raw.json"), "reward"), run.combined, _FRACTION_TOL)
    run.compare("reward.json reward", _number(_json(folder / "verifier" / "reward.json"), "reward"), run.combined * 100, _PERCENT_TOL)
    run.compare("result.json reward", _number(_json(folder / "result.json"), "verifier_result", "rewards", "reward"), run.combined, _FRACTION_TOL)
    for label, data in (("report.json", _json(folder / "report.json")), ("score.json", _json(folder / "verifier" / "score.json"))):
        run.compare(f"{label} final_reward", _number(data, "final_reward"), run.combined * 100, _PERCENT_TOL)
        run.compare(f"{label} test_weights_percentage", _number(data, "test_weights_percentage"), run.test * 100, _PERCENT_TOL)
        run.compare(f"{label} rubric_weights_percentage", _number(data, "rubric_weights_percentage"), run.judge * 100, _PERCENT_TOL)
    run.compare("report.json pytest.reward", _number(_json(folder / "report.json"), "pytest", "reward"), run.test, _FRACTION_TOL)
    ctrf = _json(folder / "verifier" / "ctrf.json")
    run.compare("ctrf.json overall_score", _number(ctrf, "results", "summary", "overall_score"), run.test, _FRACTION_TOL)
    run.compare("ctrf.json weighted_percentage", _number(ctrf, "results", "summary", "weighted_percentage"), run.test * 100, _PERCENT_TOL)
    return run


def _summary_problems(model: Path, runs: Mapping[int, _Run]) -> list[str]:
    summary = _json(model / "pass_summary.json")
    if summary is None or not runs:
        return []
    problems: list[str] = []
    per_run = summary.get("per_run")
    for entry in per_run if isinstance(per_run, list) else []:
        index = _number(entry, "run_index")
        run = runs.get(int(index)) if index is not None else None
        if run is None:
            continue
        for key, expected in (
            ("combined_score", run.combined * 100),
            ("test_weights_percentage", run.test * 100),
            ("rubric_weights_percentage", run.judge * 100),
        ):
            value = _number(entry, key)
            if value is not None and abs(value - expected) > _PERCENT_TOL:
                problems.append(f"per_run {int(index)} {key} = {value:g}, expected {expected:g}")
    count = len(runs)
    for key, attribute in (
        ("average_combined_score", "combined"),
        ("average_test_weights_percentage", "test"),
        ("average_rubric_weights_percentage", "judge"),
    ):
        value = _number(summary, key)
        expected = sum(getattr(run, attribute) for run in runs.values()) * 100 / count
        if value is not None and abs(value - expected) > _PERCENT_TOL:
            problems.append(f"{key} = {value:g}, expected {expected:g}")
    return problems


def _score_findings(bundle: Bundle) -> Iterable[Finding]:
    root = bundle.root / "trajectories"
    models = sorted(path for path in root.iterdir() if path.is_dir()) if root.is_dir() else []
    if not models:
        yield ok("CR-20", "no recorded trajectories; nothing to compare.")
        return
    weights = bundle.channel_weights
    checked = 0
    warned = 0
    for model in models:
        runs: dict[int, _Run] = {}
        for folder in sorted(model.glob("run_*")):
            label = f"trajectories/{model.name}/{folder.name}"
            result = _score_run(folder, weights)
            if isinstance(result, str):
                warned += 1
                yield warn("CR-20", f"{label} {result}; cannot check its recorded scores.")
                continue
            checked += 1
            suffix = folder.name.removeprefix("run_")
            if suffix.isdigit():
                runs[int(suffix)] = result
            for problem in result.problems:
                warned += 1
                yield warn("CR-20", f"{label}: {problem}.")
        for problem in _summary_problems(model, runs):
            warned += 1
            yield warn("CR-20", f"trajectories/{model.name}/pass_summary.json: {problem}.")
    if checked and not warned:
        yield ok("CR-20", f"recorded score fields of {checked} run(s) match reward-details.json.")


CHECKS = (
    _annotation_findings,
    _weight_findings,
    _release_findings,
    _clean_findings,
    _dockerignore_findings,
    _test_code_findings,
    _score_findings,
)


if __name__ == "__main__":
    raise SystemExit(run_checker("item9_qc", CHECKS))
