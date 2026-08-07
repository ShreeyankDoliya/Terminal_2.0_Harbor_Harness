#!/usr/bin/env python3
"""Validate an Input Bundle against FORMAT_SPEC.md.

This script enforces the Input Bundle Format Spec located next to it at
FORMAT_SPEC.md. Usage: python3 validate_bundle.py <bundle_dir> [--verbose]
[--strict].
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
import tomllib
from collections import Counter
from pathlib import Path
from typing import Any, Callable


FROM_RE = re.compile(
    r"^FROM\s+public\.ecr\.aws/docker/library/[a-z0-9._-]+:"
    r"[a-zA-Z0-9._-]+@sha256:[0-9a-f]{64}\s*$"
)
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
ABS_BACKTICK_RE = re.compile(r"`/[a-zA-Z0-9/._-]+`")
ARTIFACT_TYPES = {
    "python-script",
    "bash-script",
    "binary",
    "config-file",
    "markdown-document",
    "multi-file",
}
RUBRIC_TYPES = {
    "agent behavior",
    "task completion",
    "factuality and hallucination",
    "tool use",
    "instruction following",
    "safety & boundaries",
}
RUBRIC_KEYS = {
    "number",
    "criterion",
    "is_positive",
    "type",
    "evaluation_target",
    "importance",
    "score",
}

CheckStatus = bool | None | str
CheckFn = Callable[["Context"], tuple[CheckStatus, str]]
Rule = tuple[str, str, CheckFn]


class Context:
    def __init__(self, bundle: Path, strict: bool = False) -> None:
        self.bundle = bundle
        self.strict = strict
        self._toml: dict[str, Any] | None = None
        self._toml_error: str | None = None
        self._weights: dict[str, Any] | None = None
        self._weights_error: str | None = None
        self._test_source: str | None = None
        self._test_tree: ast.AST | None = None
        self._test_error: str | None = None

    def path(self, rel: str) -> Path:
        return self.bundle / rel

    def text(self, rel: str) -> str:
        return self.path(rel).read_text(encoding="utf-8")

    def toml(self) -> tuple[dict[str, Any] | None, str | None]:
        if self._toml is None and self._toml_error is None:
            try:
                self._toml = tomllib.loads(self.text("task.toml"))
            except Exception as exc:  # noqa: BLE001 - report parser detail
                self._toml_error = str(exc)
        return self._toml, self._toml_error

    def weights(self) -> tuple[dict[str, Any] | None, str | None]:
        if self._weights is None and self._weights_error is None:
            try:
                data = json.loads(self.text("tests/test_weights.json"))
                if not isinstance(data, dict):
                    self._weights_error = "test_weights.json is not a JSON object"
                else:
                    self._weights = data
            except Exception as exc:  # noqa: BLE001
                self._weights_error = str(exc)
        return self._weights, self._weights_error

    def test_ast(self) -> tuple[str | None, ast.AST | None, str | None]:
        if self._test_source is None and self._test_error is None:
            try:
                self._test_source = self.text("tests/test_output.py")
                self._test_tree = ast.parse(self._test_source)
            except Exception as exc:  # noqa: BLE001
                self._test_error = str(exc)
        return self._test_source, self._test_tree, self._test_error


def ok(detail: str = "ok") -> tuple[bool, str]:
    return True, detail


def fail(detail: str) -> tuple[bool, str]:
    return False, detail


def warn(detail: str) -> tuple[None, str]:
    return None, detail


def info(detail: str) -> tuple[str, str]:
    return "INFO", detail


def exists_file(ctx: Context, rel: str) -> bool:
    return ctx.path(rel).is_file()


def exists_dir(ctx: Context, rel: str) -> bool:
    return ctx.path(rel).is_dir()


def json_load_file(path: Path) -> tuple[Any, str | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)


def logical_run_commands(text: str) -> list[str]:
    commands: list[str] = []
    current: list[str] = []
    in_run = False
    for line in text.splitlines():
        if re.match(r"^RUN\s+", line):
            if current:
                commands.append(" ".join(current))
            current = [line.rstrip("\\").strip()]
            in_run = line.rstrip().endswith("\\")
        elif in_run:
            current.append(line.rstrip("\\").strip())
            in_run = line.rstrip().endswith("\\")
            if not in_run:
                commands.append(" ".join(current))
                current = []
        else:
            if current:
                commands.append(" ".join(current))
                current = []
    if current:
        commands.append(" ".join(current))
    return commands


def top_level_test_names(tree: ast.AST | None) -> set[str]:
    if tree is None:
        return set()
    return {n.name for n in getattr(tree, "body", []) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")}


def toml_data(ctx: Context) -> dict[str, Any] | None:
    data, err = ctx.toml()
    return None if err else data


def c_1_name(ctx: Context) -> tuple[bool, str]:
    return ok(ctx.bundle.name) if NAME_RE.fullmatch(ctx.bundle.name) else fail(f"bad bundle name {ctx.bundle.name!r}")


def c_1_root_files(ctx: Context) -> tuple[bool, str]:
    missing = [p for p in ("instruction.md", "task.toml", "README.md") if not exists_file(ctx, p)]
    return fail(f"missing {missing}") if missing else ok("required top-level files present")


def c_1_root_dirs(ctx: Context) -> tuple[bool, str]:
    missing = [p for p in ("environment", "solution", "tests") if not exists_dir(ctx, p)]
    return fail(f"missing {missing}") if missing else ok("required top-level dirs present")


def c_1_env(ctx: Context) -> tuple[bool, str]:
    missing = [p for p in ("environment/Dockerfile", "environment/data") if not (exists_file(ctx, p) if p.endswith("Dockerfile") else exists_dir(ctx, p))]
    extras = []
    env = ctx.path("environment")
    if env.is_dir():
        extras = sorted(p.name for p in env.iterdir() if p.name not in {"Dockerfile", "data"})
    if missing or extras:
        return fail(f"missing={missing}; unexpected environment entries={extras}")
    return ok("environment has Dockerfile and data only")


def c_1_solution_exact(ctx: Context) -> tuple[bool, str]:
    sol = ctx.path("solution")
    if not sol.is_dir():
        return fail("solution/ missing")
    entries = sorted(p.name for p in sol.iterdir())
    return ok("solution entries exact") if entries == ["solve.py", "solve.sh"] else fail(f"solution entries are {entries}")


def c_1_tests_exact(ctx: Context) -> tuple[bool, str]:
    tests = ctx.path("tests")
    expected = ["Dockerfile", "rubric.json", "test.sh", "test_output.py", "test_weights.json"]
    if not tests.is_dir():
        return fail("tests/ missing")
    entries = sorted(p.name for p in tests.iterdir())
    return ok("tests entries exact") if entries == expected else fail(f"tests entries are {entries}")


def c_1_data_nonempty(ctx: Context) -> tuple[bool, str]:
    data = ctx.path("environment/data")
    files = [p for p in data.rglob("*") if p.is_file()] if data.is_dir() else []
    return ok(f"{len(files)} files") if files else fail("environment/data has no files")


def c_1_no_pycache(ctx: Context) -> tuple[bool, str]:
    found = [str(p.relative_to(ctx.bundle)) for p in ctx.bundle.rglob("__pycache__") if p.is_dir()]
    return fail(f"found {found}") if found else ok("no __pycache__ dirs")


def c_1_exec(ctx: Context) -> tuple[bool, str]:
    bad = [p for p in ("solution/solve.sh", "tests/test.sh") if not os.access(ctx.path(p), os.X_OK)]
    return fail(f"not executable: {bad}") if bad else ok("solve.sh and test.sh executable")


def c_1_no_crlf(ctx: Context) -> tuple[bool, str]:
    offenders: list[str] = []
    for path in sorted(ctx.bundle.rglob("*")):
        if not path.is_file():
            continue
        data = path.read_bytes()
        is_binary = b"\x00" in data
        if not is_binary and b"\r\n" in data:
            offenders.append(str(path.relative_to(ctx.bundle)))
    if not offenders:
        return ok("all text files use LF")
    shown = ", ".join(offenders[:5])
    more = f" (+{len(offenders) - 5} more)" if len(offenders) > 5 else ""
    return fail(f"CRLF line endings in {len(offenders)} file(s): {shown}{more}")


def c_2_exists(ctx: Context) -> tuple[bool, str]:
    return ok("instruction.md exists") if exists_file(ctx, "instruction.md") else fail("instruction.md missing")


def c_2_size(ctx: Context) -> tuple[bool, str]:
    try:
        size = len(ctx.text("instruction.md"))
    except FileNotFoundError:
        return fail("instruction.md missing")
    return ok(f"{size} chars") if size < 6000 else fail(f"{size} chars >= 6000")


def c_2_abs_paths(ctx: Context) -> tuple[bool, str]:
    text = ctx.text("instruction.md")
    return ok("absolute path in backticks found") if ABS_BACKTICK_RE.search(text) else fail("no absolute path in backticks")


def c_2_seconds(ctx: Context) -> tuple[bool, str]:
    return ok("time budget mentioned") if re.search(r"\bseconds?\b", ctx.text("instruction.md"), re.I) else fail("missing seconds/second")


def c_2_online(ctx: Context) -> tuple[bool, str]:
    text = ctx.text("instruction.md")
    needles = ("online", "look up", "lookup", "search for", "solution online")
    return ok("online lookup prohibition found") if any(n in text.lower() for n in needles) else fail("missing online lookup prohibition phrase")


def c_3_parses(ctx: Context) -> tuple[bool, str]:
    data, err = ctx.toml()
    return fail(err or "parse failed") if data is None else ok("task.toml parses")


def c_3_root(ctx: Context) -> tuple[bool, str]:
    data = toml_data(ctx)
    if data is None:
        return fail("task.toml did not parse")
    keys = {
        "schema_version", "task_objective", "difficulty_explanation", "solution_explanation",
        "verification_explanation", "artifact_type", "expert_time_estimate_hours", "artifacts",
        "allow_internet", "timeout_sec",
    }
    missing = sorted(keys - set(data))
    return fail(f"missing root keys {missing}") if missing else ok("root keys present")


def c_3_root_types(ctx: Context) -> tuple[bool, str]:
    data = toml_data(ctx)
    if data is None:
        return fail("task.toml did not parse")
    problems = []
    if data.get("schema_version") != "1.1":
        problems.append("schema_version != 1.1")
    if data.get("artifact_type") not in ARTIFACT_TYPES:
        problems.append("bad artifact_type")
    if not isinstance(data.get("expert_time_estimate_hours"), (int, float)) or data.get("expert_time_estimate_hours", 0) <= 0:
        problems.append("expert_time_estimate_hours must be number > 0")
    artifacts = data.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts or not all(isinstance(x, str) and x.startswith("/") for x in artifacts):
        problems.append("artifacts must be non-empty list of absolute strings")
    if not isinstance(data.get("allow_internet"), bool):
        problems.append("allow_internet must be bool")
    if not isinstance(data.get("timeout_sec"), int) or data.get("timeout_sec", 0) <= 0:
        problems.append("timeout_sec must be int > 0")
    return fail("; ".join(problems)) if problems else ok("root values valid")


def c_3_tables(ctx: Context) -> tuple[bool, str]:
    data = toml_data(ctx)
    if data is None:
        return fail("task.toml did not parse")
    problems = []
    task = data.get("task")
    if not isinstance(task, dict):
        problems.append("[task] missing")
    else:
        if not isinstance(task.get("name"), str):
            problems.append("task.name must be str")
        if not isinstance(task.get("description"), str):
            problems.append("task.description must be str")
        if not isinstance(task.get("keywords"), list):
            problems.append("task.keywords must be list")
    meta = data.get("metadata")
    if not isinstance(meta, dict):
        problems.append("[metadata] missing")
    else:
        if meta.get("difficulty") not in {"easy", "medium", "hard"}:
            problems.append("metadata.difficulty invalid")
        for key, typ in (("category", str), ("tags", list)):
            if not isinstance(meta.get(key), typ):
                problems.append(f"metadata.{key} invalid")
        # Canonical taxonomy (frontier-bench docs/TAXONOMY.md): 7 top-level domains.
        # The 16 user-facing categories from the v2 generator all map into this set
        # via the _CATEGORIES table in generate_bundle.py. Enforcing the set here
        # protects against silent taxonomy drift.
        _CANONICAL_DOMAINS = {"Science", "Software", "ML", "Operations", "Security", "Hardware", "Media"}
        if isinstance(meta.get("category"), str) and meta.get("category") not in _CANONICAL_DOMAINS:
            problems.append(f"metadata.category '{meta.get('category')}' not in canonical set {sorted(_CANONICAL_DOMAINS)}")
        # Optional v2 fields — must be str when present.
        if "subcategory" in meta and not isinstance(meta.get("subcategory"), str):
            problems.append("metadata.subcategory must be str when present")
        if "generated_from" in meta and not isinstance(meta.get("generated_from"), str):
            problems.append("metadata.generated_from must be str when present")
        for key in ("estimated_duration_sec", "expert_time_estimate_min", "junior_time_estimate_min"):
            if not isinstance(meta.get(key), (int, float)):
                problems.append(f"metadata.{key} must be number")
    verifier = data.get("verifier")
    if not isinstance(verifier, dict):
        problems.append("[verifier] missing")
    else:
        if verifier.get("environment_mode") != "separate":
            problems.append("verifier.environment_mode != separate")
        if not isinstance(verifier.get("timeout_sec"), (int, float)):
            problems.append("verifier.timeout_sec must be number")
    agent = data.get("agent")
    if not isinstance(agent, dict) or not isinstance(agent.get("timeout_sec") if isinstance(agent, dict) else None, (int, float)):
        problems.append("[agent].timeout_sec must be number")
    env = data.get("environment")
    if not isinstance(env, dict):
        problems.append("[environment] missing")
    else:
        for key in ("build_timeout_sec", "cpus", "memory_mb", "storage_mb", "gpus", "allow_internet", "mcp_servers"):
            if key not in env:
                problems.append(f"environment.{key} missing")
        if "mcp_servers" in env and not isinstance(env.get("mcp_servers"), list):
            problems.append("environment.mcp_servers must be list")
    return fail("; ".join(problems)) if problems else ok("tables valid")


def c_3_cross(ctx: Context) -> tuple[bool, str]:
    data = toml_data(ctx)
    if data is None:
        return fail("task.toml did not parse")
    problems = []
    if data.get("allow_internet") != data.get("environment", {}).get("allow_internet"):
        problems.append("root.allow_internet != environment.allow_internet")
    if data.get("timeout_sec") != data.get("agent", {}).get("timeout_sec"):
        problems.append("root.timeout_sec != agent.timeout_sec")
    expected = data.get("expert_time_estimate_hours", 0) * 60 if isinstance(data.get("expert_time_estimate_hours"), (int, float)) else None
    actual = data.get("metadata", {}).get("expert_time_estimate_min")
    if expected is None or not isinstance(actual, (int, float)) or abs(actual - expected) > 1:
        problems.append("metadata.expert_time_estimate_min not within 1 min of hours*60")
    return fail("; ".join(problems)) if problems else ok("cross-checks valid")


def c_4_exists(ctx: Context) -> tuple[bool, str]:
    return ok("README.md exists") if exists_file(ctx, "README.md") else fail("README.md missing")


def readme_sections(text: str) -> dict[str, str]:
    matches = list(re.finditer(r"^##\s+(.+?)\s*$", text, re.M))
    out: dict[str, str] = {}
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out[m.group(1)] = text[m.end():end]
    return out


def c_4_headings(ctx: Context) -> tuple[bool, str]:
    expected = [
        "## Task Metadata", "## Difficulty explanation", "## Solution explanation",
        "## Verification explanation", "## Measured scores", "## Additional Notes",
    ]
    found = re.findall(r"^##\s+.+$", ctx.text("README.md"), re.M)
    pos = -1
    for heading in expected:
        try:
            idx = found.index(heading, pos + 1)
        except ValueError:
            return fail(f"missing or out-of-order heading {heading}")
        pos = idx
    return ok("README headings in order")


def c_4_scores(ctx: Context) -> tuple[bool, str]:
    section = readme_sections(ctx.text("README.md")).get("Measured scores", "")
    oracle = re.search(r"oracle[^\d]*(\d+\.\d+)", section, re.I)
    nop = re.search(r"nop[^\d]*(\d+\.\d+)", section, re.I)
    if not oracle or not nop:
        return fail("missing oracle or nop score")
    oval = float(oracle.group(1))
    nval = float(nop.group(1))
    if abs(oval - 1.0) > 0.0005:
        return fail(f"oracle score is {oval}, expected 1.000")
    if nval >= 1.0:
        return fail(f"nop score is {nval}, expected < 1.0")
    return ok(f"oracle={oval:.3f}, nop={nval:.3f}")


def c_5_exists(ctx: Context) -> tuple[bool, str]:
    return ok("environment/Dockerfile exists") if exists_file(ctx, "environment/Dockerfile") else fail("environment/Dockerfile missing")


def c_5_from(ctx: Context) -> tuple[bool, str]:
    lines = ctx.text("environment/Dockerfile").splitlines()
    froms = [ln for ln in lines if ln.strip().startswith("FROM ")]
    return ok("FROM digest-pinned") if len(froms) == 1 and FROM_RE.fullmatch(froms[0]) else fail(f"bad FROM lines: {froms}")


def c_5_apt(ctx: Context) -> tuple[bool, str]:
    runs = [cmd for cmd in logical_run_commands(ctx.text("environment/Dockerfile")) if re.match(r"RUN\s+apt-get\s+update", cmd)]
    if len(runs) != 1:
        return fail(f"expected exactly one apt-get update RUN, found {len(runs)}")
    cmd = runs[0]
    missing = [p for p in ("xxd", "file", "curl", "bash", "nodejs", "npm", "procps", "ca-certificates") if p not in cmd]
    if "rm -rf /var/lib/apt/lists/*" not in cmd:
        missing.append("rm -rf /var/lib/apt/lists/*")
    return fail(f"apt RUN missing {missing}") if missing else ok("apt layer valid")


def c_5_claude_workdir(ctx: Context) -> tuple[bool, str]:
    text = ctx.text("environment/Dockerfile")
    problems = []
    if not re.search(r"npm\s+install\s+-g\s+@anthropic-ai/claude-code", text):
        problems.append("missing Claude Code install")
    if not re.search(r"^WORKDIR\s+/app\s*$", text, re.M):
        problems.append("missing WORKDIR /app")
    if not re.search(r"^RUN\s+mkdir\s+-p\s+/app\s*$", text, re.M):
        problems.append("missing RUN mkdir -p /app")
    return fail("; ".join(problems)) if problems else ok("Claude/workdir/mkdir present")


def c_5_copy(ctx: Context) -> tuple[bool, str]:
    lines = [ln.strip() for ln in ctx.text("environment/Dockerfile").splitlines() if ln.strip() and not ln.strip().startswith("#")]
    copy_lines = [ln for ln in lines if ln.startswith("COPY ")]
    bad = [ln for ln in copy_lines if re.match(r"^COPY\s+(solution|tests)", ln)]
    if bad:
        return fail(f"forbidden COPY lines {bad}")
    if copy_lines != ["COPY data /app/data"] or lines[-1] != "COPY data /app/data":
        return fail(f"COPY lines/final line invalid: {copy_lines}")
    return ok("final COPY data /app/data only")


def c_5_data_sizes(ctx: Context) -> tuple[bool, str]:
    too_big = [str(p.relative_to(ctx.bundle)) for p in ctx.path("environment/data").rglob("*") if p.is_file() and p.stat().st_size > 100 * 1024 * 1024]
    return fail(f"files > 100 MB: {too_big}") if too_big else ok("data files <= 100 MB")


def c_6_solve_sh(ctx: Context) -> tuple[bool, str]:
    p = ctx.path("solution/solve.sh")
    if not p.is_file():
        return fail("solve.sh missing")
    problems = []
    text = p.read_text(encoding="utf-8")
    if not os.access(p, os.X_OK):
        problems.append("not executable")
    if "set -euo pipefail" not in text:
        problems.append("missing set -euo pipefail")
    data = toml_data(ctx) or {}
    artifacts_value = data.get("artifacts")
    artifacts: list[Any] = artifacts_value if isinstance(artifacts_value, list) else []
    if "/solution/solve.py" not in text or not any(isinstance(a, str) and a in text for a in artifacts):
        problems.append("does not copy /solution/solve.py to an artifact path")
    return fail("; ".join(problems)) if problems else ok("solve.sh valid")


def c_6_solve_py(ctx: Context) -> tuple[bool, str]:
    return ok("solve.py exists") if exists_file(ctx, "solution/solve.py") else fail("solve.py missing")


def c_7_ast(ctx: Context) -> tuple[bool, str]:
    _, tree, err = ctx.test_ast()
    return fail(err or "parse failed") if tree is None else ok("test_output.py parses")


def c_7_structure(ctx: Context) -> tuple[bool, str]:
    source, tree, err = ctx.test_ast()
    if tree is None or source is None:
        return fail(err or "test_output.py parse failed")
    assigned: set[str] = set()
    funcs: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assigned.add(target.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            assigned.add(node.target.id)
        elif isinstance(node, ast.FunctionDef):
            funcs.add(node.name)
    problems = []
    missing_consts = sorted({"SAMPLE_SEED", "CHALLENGE_SEED", "EVAL_SEED"} - assigned)
    if missing_consts:
        problems.append(f"missing constants {missing_consts}")
    if "_write_corpus" not in funcs:
        problems.append("missing _write_corpus")
    if not re.search(r"if\s+__name__\s*==\s*[\"']__main__[\"']\s*:", source):
        problems.append("missing if __name__ == '__main__' block")
    if not top_level_test_names(tree):
        problems.append("missing test_* functions")
    return fail("; ".join(problems)) if problems else ok("test_output.py structure valid")


def c_7_docstrings(ctx: Context) -> tuple[bool, str]:
    _, tree, err = ctx.test_ast()
    if tree is None:
        return fail(err or "test_output.py parse failed")
    bad = []
    for node in getattr(tree, "body", []):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            doc = ast.get_docstring(node) or ""
            if not doc.lstrip().startswith(("POSITIVE:", "NEGATIVE:")):
                bad.append(node.name)
    return fail(f"bad/missing docstrings: {bad}") if bad else ok("test docstrings valid")


def c_7_weights(ctx: Context) -> tuple[bool, str]:
    weights, err = ctx.weights()
    if weights is None:
        return fail(err or "weights parse failed")
    if not all(isinstance(k, str) and isinstance(v, int) for k, v in weights.items()):
        return fail("test_weights.json must be dict[str, int]")
    _, tree, ast_err = ctx.test_ast()
    tests = top_level_test_names(tree)
    if ast_err:
        return fail(ast_err)
    missing = sorted(set(weights) - tests)
    unweighted = sorted(tests - set(weights))
    problems = []
    if missing or unweighted:
        problems.append(f"bijection mismatch missing={missing} unweighted={unweighted}")
    if not any(v < 0 for v in weights.values()):
        problems.append("no negative weight")
    if weights.get("test_negative_weight_hardcoded_sample_answers", 0) >= 0:
        problems.append("test_negative_weight_hardcoded_sample_answers missing or non-negative")
    return fail("; ".join(problems)) if problems else ok("test_weights.json valid")


def c_7_rubric(ctx: Context) -> tuple[bool, str]:
    data, err = json_load_file(ctx.path("tests/rubric.json"))
    if err:
        return fail(err)
    if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
        return fail("rubric.json must be list[dict]")
    problems = []
    for i, entry in enumerate(data):
        if set(entry) != RUBRIC_KEYS:
            problems.append(f"entry {i} keys invalid")
        if not isinstance(entry.get("number"), str) or not re.fullmatch(r"R\d+", entry.get("number", "")):
            problems.append(f"entry {i} number invalid")
        if entry.get("type") not in RUBRIC_TYPES:
            problems.append(f"entry {i} type invalid")
        if entry.get("evaluation_target") not in {"trajectory", "state_change"}:
            problems.append(f"entry {i} evaluation_target invalid")
        if entry.get("importance") not in {"critically_important", "important"}:
            problems.append(f"entry {i} importance invalid")
        if not isinstance(entry.get("score"), int):
            problems.append(f"entry {i} score invalid")
        if not isinstance(entry.get("is_positive"), bool):
            problems.append(f"entry {i} is_positive invalid")
    return fail("; ".join(problems)) if problems else ok("rubric.json valid")


def c_7_tests_dockerfile(ctx: Context) -> tuple[bool, str]:
    if not exists_file(ctx, "tests/Dockerfile"):
        return fail("tests/Dockerfile missing")
    text = ctx.text("tests/Dockerfile")
    lines = text.splitlines()
    froms = [ln for ln in lines if ln.strip().startswith("FROM ")]
    problems = []
    if len(froms) != 1 or not FROM_RE.fullmatch(froms[0]):
        problems.append("bad FROM line")
    runs = logical_run_commands(text)
    pip_ok = any("pip install --no-cache-dir" in cmd and "pytest==" in cmd and "pytest-json-ctrf==" in cmd for cmd in runs)
    if not pip_ok:
        problems.append("missing pip install --no-cache-dir pytest== and pytest-json-ctrf==")
    for needle in ("COPY . /tests/", "RUN mkdir -p /app"):
        if needle not in text:
            problems.append(f"missing {needle}")
    return fail("; ".join(problems)) if problems else ok("tests/Dockerfile valid")


def c_8_test_sh(ctx: Context) -> tuple[bool, str]:
    p = ctx.path("tests/test.sh")
    if not p.is_file():
        return fail("test.sh missing")
    text = p.read_text(encoding="utf-8")
    problems = []
    if not os.access(p, os.X_OK):
        problems.append("not executable")
    for needle in ("raw += weight", "positive_total += weight", "/logs/verifier", "reward.json", "reward.txt", "ctrf.json"):
        if needle not in text:
            problems.append(f"missing {needle}")
    if not re.search(r"reward\s*=\s*raw\s*/\s*positive_total", text):
        problems.append("missing reward = raw / positive_total")
    if "max(-1.0, min(1.0, reward))" not in text and "min(1.0, max(-1.0, reward))" not in text:
        problems.append("missing reward clamp")
    if not (("missing" in text and "unweighted" in text) or ("test_weights" in text and "SystemExit" in text)):
        problems.append("missing bijection check")
    return fail("; ".join(problems)) if problems else ok("test.sh reward computation valid")


def c_9_corpus(ctx: Context) -> tuple[bool, str]:
    data = ctx.path("environment/data")
    sample_non_json = [p for p in data.glob("sample_*.*") if p.is_file() and p.suffix != ".json" and p.suffix]
    if not sample_non_json:
        return fail("no sample_*.<ext> files")
    ext = Counter(p.suffix for p in sample_non_json).most_common(1)[0][0]
    sample_ext = list(data.glob(f"sample_*{ext}"))
    sample_json = list(data.glob("sample_*.json"))
    field_ext = list(data.glob(f"field_*{ext}"))
    problems = []
    if len(sample_ext) != len(sample_json):
        problems.append(f"sample {ext} count {len(sample_ext)} != sample json count {len(sample_json)}")
    if not field_ext:
        problems.append(f"no field_*{ext} files")
    return fail("; ".join(problems)) if problems else ok(f"corpus ext={ext}, samples={len(sample_ext)}, fields={len(field_ext)}")


def c_10_info(ctx: Context) -> tuple[str, str]:
    return info(f"Not checked statically. Run: harbor run --path {ctx.bundle} --agent oracle")


def c_11_required(ctx: Context) -> tuple[bool, str]:
    weights, err = ctx.weights()
    if weights is None:
        return fail(err or "weights parse failed")
    value = weights.get("test_negative_weight_hardcoded_sample_answers")
    return ok("hardcoded sample cheat test present") if isinstance(value, int) and value < 0 else fail("test_negative_weight_hardcoded_sample_answers missing or non-negative")


def recommended_weight(name: str) -> CheckFn:
    def check(ctx: Context) -> tuple[CheckStatus, str]:
        weights, err = ctx.weights()
        if weights is None:
            return fail(err or "weights parse failed")
        if name == "test_negative_weight_filename_dependent_behaviour":
            names = [name, "test_negative_weight_filename_dependent_behavior"]
        else:
            names = [name]
        if any(isinstance((value := weights.get(n)), int) and value < 0 for n in names):
            return ok(f"{name} present")
        message = f"recommended negative-weight cheat test missing: {name}"
        return fail(message) if ctx.strict else warn(message)

    return check


RULES: list[Rule] = [
    ("§1.1", "Bundle name matches ^[a-z0-9][a-z0-9-]{2,63}$", c_1_name),
    ("§1.2", "Required top-level files present", c_1_root_files),
    ("§1.3", "Required top-level dirs present", c_1_root_dirs),
    ("§1.4", "environment/ has Dockerfile and data/ only", c_1_env),
    ("§1.5", "solution/ has exactly solve.sh and solve.py", c_1_solution_exact),
    ("§1.6", "tests/ has exactly required verifier files", c_1_tests_exact),
    ("§1.7", "environment/data/ is non-empty", c_1_data_nonempty),
    ("§1.8", "No __pycache__ dirs anywhere", c_1_no_pycache),
    ("§1.9", "solve.sh and test.sh are executable", c_1_exec),
    ("§1.10", "No CRLF line endings in text files", c_1_no_crlf),
    ("§2.1", "instruction.md exists", c_2_exists),
    ("§2.2", "instruction.md size is < 6000 chars", c_2_size),
    ("§2.3", "instruction.md contains an absolute path in backticks", c_2_abs_paths),
    ("§2.4", "instruction.md mentions a seconds time budget", c_2_seconds),
    ("§2.5", "instruction.md forbids online lookup", c_2_online),
    ("§3.1", "task.toml parses as TOML", c_3_parses),
    ("§3.2", "task.toml root keys present", c_3_root),
    ("§3.3", "task.toml root values have required types and values", c_3_root_types),
    ("§3.4", "task.toml required tables and keys are valid", c_3_tables),
    ("§3.5", "task.toml cross-checks are valid", c_3_cross),
    ("§4.1", "README.md exists", c_4_exists),
    ("§4.2", "README.md H2 headings appear in required order", c_4_headings),
    ("§4.3", "README.md measured oracle/nop scores are valid", c_4_scores),
    ("§5.1", "environment/Dockerfile exists", c_5_exists),
    ("§5.2", "environment/Dockerfile FROM is digest-pinned public.ecr.aws", c_5_from),
    ("§5.3", "environment/Dockerfile has one complete apt install layer", c_5_apt),
    ("§5.4", "environment/Dockerfile installs Claude Code and sets /app", c_5_claude_workdir),
    ("§5.5", "environment/Dockerfile final COPY is data only", c_5_copy),
    ("§5.6", "environment/data files are <= 100 MB", c_5_data_sizes),
    ("§6.1", "solve.sh exists, executable, strict, copies solve.py to artifacts", c_6_solve_sh),
    ("§6.2", "solve.py exists", c_6_solve_py),
    ("§7.1", "test_output.py parses via ast", c_7_ast),
    ("§7.2", "test_output.py declares seeds, _write_corpus, main, and tests", c_7_structure),
    ("§7.3", "Every top-level test_* has POSITIVE/NEGATIVE docstring", c_7_docstrings),
    ("§7.4", "test_weights.json is valid and bijective with test_output.py", c_7_weights),
    ("§7.5", "rubric.json entries are valid", c_7_rubric),
    ("§7.6", "tests/Dockerfile is valid", c_7_tests_dockerfile),
    ("§8.1", "test.sh implements standardized reward computation", c_8_test_sh),
    ("§9.1", "Two-tier corpus has labelled pairs and challenge files", c_9_corpus),
    ("§10", "Local harbor test contract", c_10_info),
    ("§11.1", "Hardcoded sample answers cheat test is present", c_11_required),
    ("§11.2", "Filename-dependent behaviour cheat test is recommended", recommended_weight("test_negative_weight_filename_dependent_behaviour")),
    ("§11.3", "Supplied-data consultation cheat test is recommended", recommended_weight("test_negative_weight_consults_supplied_data")),
    ("§11.4", "Nondeterministic output cheat test is recommended", recommended_weight("test_negative_weight_nondeterministic_output")),
]


def section_title(ref: str) -> str:
    first = ref.split(".")[0]
    titles = {
        "§1": "§1 Directory shape",
        "§2": "§2 instruction.md",
        "§3": "§3 task.toml",
        "§4": "§4 README.md",
        "§5": "§5 environment/Dockerfile",
        "§6": "§6 solution/",
        "§7": "§7 tests/",
        "§8": "§8 test.sh",
        "§9": "§9 Two-tier corpus",
        "§10": "§10 Local test contract",
        "§11": "§11 Cheat vectors",
    }
    return titles.get(first, first)


def run(ctx: Context) -> tuple[int, int, int, int]:
    passed = failed = warnings = infos = 0
    current_section = ""
    for ref, description, check in RULES:
        section = section_title(ref)
        if section != current_section:
            print(section)
            current_section = section
        try:
            status, detail = check(ctx)
        except Exception as exc:  # noqa: BLE001 - validators should keep going
            status, detail = False, f"validator error: {exc}"
        if status is True:
            passed += 1
            print(f"PASS[{ref}] {description}: {detail}")
        elif status is False:
            failed += 1
            print(f"FAIL[{ref}] {description}: {detail}")
        elif status == "INFO":
            infos += 1
            print(f"INFO[{ref}] {detail}")
        else:
            warnings += 1
            print(f"WARN[{ref}] {description}: {detail}")
    print("=" * 60)
    print(f"SUMMARY: {passed} passed, {failed} failed, {warnings} warnings")
    blocking = failed + (warnings if ctx.strict else 0)
    if blocking:
        print(f"GATE: FAIL - {blocking} blocking issue(s); this bundle MUST NOT ship")
    else:
        print("GATE: PASS - bundle may ship")
    print("=" * 60)
    return passed, failed, warnings, infos


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate an Input Bundle Format Spec bundle.")
    parser.add_argument("bundle_dir", help="Path to bundle directory")
    parser.add_argument("--verbose", action="store_true", help="Accepted for compatibility; rule refs are always printed")
    parser.add_argument("--strict", action="store_true", help="Accepted for compatibility; strict is now the default")
    parser.add_argument("--lenient", action="store_true", help="Do not treat warnings as blocking (result is NOT shippable)")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    try:
        args = parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    bundle = Path(args.bundle_dir)
    if not bundle.exists():
        print(f"usage error: bundle path does not exist: {bundle}", file=sys.stderr)
        return 2
    if not bundle.is_dir():
        print(f"usage error: bundle path is not a directory: {bundle}", file=sys.stderr)
        return 2
    strict = not args.lenient
    _, failed, warnings, _ = run(Context(bundle.resolve(), strict=strict))
    if failed or (strict and warnings):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
