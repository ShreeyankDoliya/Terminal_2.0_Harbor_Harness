#!/usr/bin/env python3
"""Validate bundles in the current graded delivery format without modifying them.

Usage:
    output_qc.py TARGET [--strict] [--json] [--quiet] [--sheet]
                 [--raw DIR] [--min-trajectory-bytes N] [--no-mask]
                 [--slug NAME | --manifest FILE]

Exit codes: 0 means no blocking finding, 1 means a blocking finding, and 2
means a usage error or that no bundle was discovered.

Levels: FAIL is objective and blocking; WARN needs an operator explanation;
INFO is context; SKIP means the check could not run. A skipped check is not a
passed check, and a check that neither runs nor skips is reported as NOT_RUN.

Groups: A checks internal consistency; R checks the reward chain; B checks
grading integrity; C checks delivery structure; E records explainable findings;
F reports score context; G compares raw graded runs; M checks final-delivery
masking.

The M group is self-contained and independent of Final Delivery Masking/
(it never imports mask_lib); its IDs are unrelated to verify_mask.py's M1-M10.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import tomllib
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

# A1 comparisons and R6 producer drift use rounded percentages. 0.011 admits
# the measured one-cent difference while rejecting the next representable cent.
TOL: Final = 0.011
# Partial-credit criterion values are recorded to four decimals while the
# component score is summed from the unrounded values, so each fractional value
# can contribute up to half a unit in the fourth decimal of error.
VALUE_ROUNDING: Final = 0.5e-4
FAIL: Final = "FAIL"
WARN: Final = "WARN"
INFO: Final = "INFO"
SKIP: Final = "SKIP"
PASS: Final = "PASS"
SKIPPED: Final = "SKIPPED"
NOT_RUN: Final = "NOT_RUN"
REQUIRED_JUDGE: Final = "gpt-5.6-sol"
# Claude arms must be exactly claude-opus-5; claude-opus-5-5 is deliberately
# absent and therefore fails even when every file inside that arm agrees.
ALLOWED_MODELS: Final = frozenset({"claude-opus-5", "glm-5.3", "gpt-5.6-sol"})

MASK_NAMESPACE: Final = uuid.uuid5(
    uuid.NAMESPACE_URL, "https://ethara.ai/anubis/final-delivery-masking"
)
CANONICAL_UUID_RE: Final = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
# Harbor forms trial names from task_name[:32] plus a stable __suffix. A masked
# 36-character UUID must therefore be truncated before the suffix is retained.
TRIAL_NAME_LIMIT: Final = 32
TRIAL_SUFFIX_RE: Final = r"(__[A-Za-z0-9]{5,12})"
# Byte-level masking scan for file:// or bare home paths. macOS /Users/<name>
# paths never belong in a delivery, so every payload file is scanned for them.
# Linux /home/<name> paths are also legitimate fictional task content (for
# example a file-share fixture under /home/shared), so they count as host paths
# only in the run metadata Harbor writes from the authoring machine. Container
# paths such as /app and /tmp, neutral delivery paths such as /delivery, and the
# macOS temp root /var/folders (left by local re-grades; accepted by decision)
# are excluded.
HOST_PATH_RE: Final = re.compile(rb'(?:file://)?/Users/[^/"\s,\\]+/[^"\s,\\]*')
LINUX_HOME_PATH_RE: Final = re.compile(rb'(?:file://)?/home/[^/"\s,\\]+/[^"\s,\\]*')
RUN_METADATA_FILES: Final = frozenset({"config.json", "result.json", "trajectory_usage.json"})

RUN_DIR_RE: Final = re.compile(r"^run_(\d+)$")
BAD_RUN_DIR_RE: Final = re.compile(r"^Run[ _](\d+)$", re.IGNORECASE)
PLACEHOLDER_RE: Final = re.compile(r"\b(TODO|FIXME|XXX|HACK|lorem ipsum)\b", re.IGNORECASE)

ROOT_ENTRIES: Final = frozenset(
    {"environment", "instruction.md", "solution", "task.toml", "tests", "trajectories"}
)
BUNDLE_REQUIRED: Final = (
    "environment/Dockerfile",
    "instruction.md",
    "solution/TRUTH.md",
    "solution/solve.sh",
    "task.toml",
    "tests/Dockerfile",
    "tests/judge.toml",
    "tests/reward.toml",
    "tests/test.sh",
    "tests/test_output.py",
)
TEST_ENTRIES: Final = frozenset(
    {"Dockerfile", "judge.toml", "reward.toml", "test.sh", "test_output.py"}
)
RUN_ROOT_ENTRIES: Final = frozenset(
    {
        "agent",
        "artifacts",
        "config.json",
        "report.json",
        "result.json",
        "trajectory_usage.json",
        "verifier",
    }
)
AGENT_ENTRIES: Final = frozenset({"trajectory.json"})
VERIFIER_ENTRIES: Final = frozenset(
    {
        "ctrf.json",
        "reward-details.json",
        "reward.json",
        "reward_raw.json",
        "score.json",
        "test-stdout.txt",
    }
)
RUN_REQUIRED_FILES: Final = (
    "config.json",
    "report.json",
    "result.json",
    "trajectory_usage.json",
    "agent/trajectory.json",
    "verifier/ctrf.json",
    "verifier/reward-details.json",
    "verifier/reward.json",
    "verifier/reward_raw.json",
    "verifier/score.json",
    "verifier/test-stdout.txt",
)

# Canonical JSON order follows the producer that writes each artifact:
# judge_trajectory writes report, package_rfp_bundles writes score,
# generate_pass_summary writes summaries, rewardkit_results writes CTRF, and
# Harbor writes result/usage. config.json is never order-checked because the
# corpus has three legitimate producer variants.
REPORT_ORDER: Final = (
    "model",
    "run_index",
    "include_multimodal",
    "pytest",
    "rubric",
    "final_reward",
    "test_weights_percentage",
    "rubric_weights_percentage",
    "judge_model",
    "judge_usage",
)
SCORE_ORDER: Final = (
    "model",
    "run_index",
    "rubric",
    "rubric_weights_percentage",
    "test_weights_percentage",
    "final_reward",
    "judge_model",
)
SUMMARY_ORDER: Final = (
    "model",
    "runs",
    "average_combined_score",
    "average_test_weights_percentage",
    "average_rubric_weights_percentage",
    "per_run",
)
PER_RUN_ORDER: Final = (
    "run_index",
    "include_multimodal",
    "test_weights_percentage",
    "rubric_weights_percentage",
    "combined_score",
)
USAGE_ORDER: Final = (
    "_diagnostics",
    "budget_type",
    "generated_at",
    "is_phase_based",
    "judge_lines",
    "model_name",
    "production_mode",
    "project_id",
    "project_type",
    "rfp_sub_type",
    "subscription_id",
    "task_id",
    "team_type",
    "trajectory_cost_usd",
    "trajectory_id",
    "trajectory_input_cache_tokens",
    "trajectory_input_tokens",
    "trajectory_output_cache_tokens",
    "trajectory_output_tokens",
)
DIAGNOSTICS_ORDER: Final = (
    "agent_name",
    "job_id",
    "run_index",
    "run_label",
    "task_path",
    "total_steps",
    "trajectory_cache_creation_tokens",
)
RESULT_ORDER: Final = (
    "id",
    "task_name",
    "trial_name",
    "trial_uri",
    "task_id",
    "source",
    "task_checksum",
    "config",
    "agent_info",
    "agent_result",
    "verifier_result",
    "verifier_environment_mode",
    "exception_info",
    "started_at",
    "finished_at",
    "environment_setup",
    "agent_setup",
    "agent_execution",
    "verifier",
    "step_results",
)
RUBRIC_ORDER: Final = (
    "number",
    "criterion",
    "type",
    "evaluation_target",
    "importance",
    "score",
    "is_positive",
    "passed",
    "justification",
)
PYTEST_ITEM_ORDER: Final = ("name", "weight", "passed")
CTRF_RESULTS_ORDER: Final = ("tool", "summary", "tests")
CTRF_TOOL_ORDER: Final = ("name", "version", "source")
# rewardkit writes version "unknown"; the masker deletes that placeholder
# (mask_lib drop_placeholder_tool_version), so version is optional on delivery.
CTRF_TOOL_REQUIRED: Final = ("name", "source")
CTRF_SUMMARY_ORDER: Final = (
    "tests",
    "passed",
    "failed",
    "overall_score",
    "weighted_percentage",
)
CTRF_TEST_ORDER: Final = ("name", "status", "weight")
REWARD_DETAIL_ORDER: Final = ("reward",)
REWARD_GROUP_ORDER: Final = ("kind", "score", "aggregation", "components")
COMPONENT_ORDER: Final = ("name", "weight", "detail")
LLM_DETAIL_ORDER: Final = ("score", "criteria", "kind", "judge", "judge_output")
PROGRAM_DETAIL_ORDER: Final = ("score", "criteria", "kind")
JUDGE_ORDER: Final = (
    "model",
    "reasoning_effort",
    "timeout",
    "files",
    "atif_trajectory",
    "reference",
    "mode",
)
LLM_CRITERION_ORDER: Final = (
    "id",
    "name",
    "value",
    "raw",
    "weight",
    "description",
    "reasoning",
    "error",
    "negate",
    "optional",
)
PROGRAM_CRITERION_ORDER: Final = (
    "name",
    "value",
    "raw",
    "weight",
    "description",
    "reasoning",
    "error",
    "negate",
    "optional",
)

# These names come from raw Harbor runs and finalize/agent working directories.
# Their presence means packaging copied build state rather than delivery evidence.
LEAK_FILES: Final = frozenset(
    {
        "judge_response.txt",
        "reward.txt",
        "lock.json",
        "trial.log",
        "trajectory_usage.sent.json",
        "job.log",
        "wrapper.log",
        "finalize.log",
        "instruction.txt",
        "openhands_sdk.txt",
        "run_agent.py",
    }
)
LEAK_DIRS: Final = frozenset(
    {"sessions", "setup", "__pycache__", ".pytest_cache", ".ipynb_checkpoints"}
)
JUNK_NAMES: Final = frozenset({".DS_Store"})
JUNK_SUFFIXES: Final = (".pyc", ".pyo", ".swp", ".swo")
MASK_SKIP_NAMES: Final = frozenset(
    {".DS_Store", "__pycache__", ".pytest_cache", ".git", ".gitignore", ".idea", ".vscode"}
)
MASK_SKIP_SUFFIXES: Final = (".pyc", ".pyo", ".orig", ".rej", ".swp")
PLACEHOLDER_FILES: Final = (
    "instruction.md",
    "task.toml",
    "solution/TRUTH.md",
    "solution/solve.py",
    "solution/solve.sh",
    "tests/test_output.py",
    "tests/test.sh",
    "tests/judge.toml",
    "tests/reward.toml",
)
JUDGE_INPUT_TOKEN_KEYS: Final = frozenset(
    {"input_tokens", "prompt_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"}
)


@dataclass(frozen=True, slots=True)
class CheckSpec:
    check: str
    scope: str
    statement: str


CATALOG: Final = (
    CheckSpec("A1", "arm", "pass_summary.json equals the aggregate of its run reports"),
    CheckSpec("A2", "run", "score.json is the exact ordered projection of report.json"),
    CheckSpec("A3", "run", "every recorded run index matches the run_N directory"),
    CheckSpec("A4", "run", "the report rubric matches tests/judge.toml criterion by criterion"),
    CheckSpec("A5", "run", "test names and weights agree across every scoring representation"),
    CheckSpec("A6", "arm", "every run in the arm is a distinct trial"),
    CheckSpec("A7", "run", "report percentages and channel scores recompute from their verdicts"),
    CheckSpec("A8", "run", "report rubric verdicts agree with judge values and weight polarity"),
    CheckSpec("R1", "run", "reward.json is the bounded raw reward rescaled by 100"),
    CheckSpec("R2", "run", "reward-details is the weighted-sum group recorded in reward_raw.json"),
    CheckSpec("R3", "run", "channel weights derive from positive totals and reproduce the raw reward"),
    CheckSpec("R4", "run", "reward-details judge criteria match tests/judge.toml in order"),
    CheckSpec("R5", "run", "ctrf.json exactly represents the programmatic reward channel"),
    CheckSpec("R6", "run", "the customer-facing report score agrees with the delivered reward"),
    CheckSpec("B1", "run", f"the judge is pinned everywhere to {REQUIRED_JUDGE}"),
    CheckSpec("B2", "bundle", "one judge graded every run in the bundle"),
    CheckSpec("B3", "run", "the judge produced complete measured evidence for every verdict"),
    CheckSpec("B4", "run", "no run was zeroed by an infrastructure failure"),
    CheckSpec("B5", "run", "no score is degenerate under the rerun policy"),
    CheckSpec("B6", "arm", "rubric-100 runs stay within the sample-size quota"),
    CheckSpec("B7", "run", "the judge saw a complete untruncated trajectory"),
    CheckSpec("B8", "run", "recorded judge usage proves that the judge consumed input"),
    CheckSpec("B9", "run", "the judge ran batched with the ATIF trajectory attached"),
    CheckSpec("B10", "arm", "the arm model is allowlisted and matches every recorded model field"),
    CheckSpec("C0", "bundle", "the delivery has exactly the required current-format tree"),
    CheckSpec("C1", "arm", "the arm contains only pass_summary.json and contiguous run_1..run_N"),
    CheckSpec("C2", "run", "the run carries the canonical root, agent and verifier evidence"),
    CheckSpec("C3", "bundle+run", "no raw-run intermediate or build junk escaped into delivery"),
    CheckSpec("C5", "run", "machine-generated JSON uses every canonical key in canonical order"),
    CheckSpec("C6", "run", "report tests and report/score rubric items use canonical field order"),
    CheckSpec("C7", "bundle+run", "no required delivery file is zero bytes"),
    CheckSpec("C8", "bundle", "no Git-LFS pointer stub shipped as task content"),
    CheckSpec("C9", "bundle", "no unambiguous authoring work marker remains"),
    CheckSpec("E1", "arm", "runs are not laid out best-score-first"),
    CheckSpec("E2", "bundle", "task.toml credits an author at ethara.ai"),
    CheckSpec("E3", "run", "the recorded verifier mode agrees with task.toml"),
    CheckSpec("E4", "run", "the trajectory reaches the configured evidence-size floor"),
    CheckSpec("E5", "run", "artifact collection has a manifest and no failed entry"),
    CheckSpec("F1", "arm", "the arm score mean and range are reported"),
    CheckSpec("F2", "arm", "a non-discriminating arm is identified"),
    CheckSpec("G1", "run", "the packaged run matches its raw graded source"),
    CheckSpec("M1", "bundle", "the delivery directory is a canonical lowercase UUIDv5"),
    CheckSpec("M2", "bundle", "every task and trial identity agrees with the masked directory"),
    CheckSpec("M3", "bundle", "no file contains an authoring-machine home path"),
    CheckSpec("M4", "bundle", "no spelling of the original task slug remains in content or paths"),
)
CATALOG_BY_ID: Final = {spec.check: spec for spec in CATALOG}


@dataclass(frozen=True, slots=True)
class Finding:
    level: str
    check: str
    message: str

    def __str__(self) -> str:
        return f"{self.level} [{self.check}] {self.message}"


@dataclass(frozen=True, slots=True)
class ManifestError(Exception):
    path: Path

    def __str__(self) -> str:
        return f"manifest {self.path} has no mappings array"


@dataclass(slots=True)
class BundleReport:
    path: Path
    shape: str = ""
    findings: list[Finding] = field(default_factory=list)
    executed: set[str] = field(default_factory=set)
    skipped: dict[str, str] = field(default_factory=dict)

    def add(self, level: str, check: str, message: str) -> None:
        self.findings.append(Finding(level, check, message))
        self.executed.add(check)

    def ran(self, *checks: str) -> None:
        self.executed.update(checks)

    def skip(self, check: str, message: str) -> None:
        if check in self.skipped:
            return
        self.findings.append(Finding(SKIP, check, message))
        self.skipped[check] = message

    def status(self, check: str) -> str:
        for level in (FAIL, WARN, INFO):
            if any(item.check == check and item.level == level for item in self.findings):
                return level
        if check in self.skipped:
            return SKIPPED
        if check in self.executed:
            return PASS
        return NOT_RUN

    def status_sheet(self) -> list[tuple[str, str, str]]:
        return [(spec.check, self.status(spec.check), spec.statement) for spec in CATALOG]

    def not_run(self) -> list[str]:
        return [spec.check for spec in CATALOG if self.status(spec.check) == NOT_RUN]

    def of(self, level: str) -> list[Finding]:
        return [item for item in self.findings if item.level == level]

    def blocking(self, strict: bool) -> int:
        count = len(self.of(FAIL))
        return count + len(self.of(WARN)) if strict else count


def load_json(path: Path) -> Any | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def load_toml(path: Path) -> dict[str, Any] | None:
    try:
        value = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    return value if isinstance(value, dict) else None


def fnum(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def close(left: float | None, right: float | None, tolerance: float = TOL) -> bool:
    return left is not None and right is not None and abs(left - right) <= tolerance


def short(value: Any, limit: int = 80) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def run_label(run: Path) -> str:
    return f"{run.parent.parent.name}/{run.parent.name}/{run.name}"


def discover_bundles(root: Path) -> list[Path]:
    if (root / "task.toml").is_file():
        return [root]
    found: list[Path] = []
    for task_toml in sorted(root.rglob("task.toml")):
        bundle = task_toml.parent
        if any(part in {".git", "_Backups", "node_modules"} for part in bundle.parts):
            continue
        if any(bundle.is_relative_to(existing) for existing in found):
            continue
        found.append(bundle)
    return found


def discover_arms(bundle: Path) -> list[Path]:
    trajectories = bundle / "trajectories"
    if not trajectories.is_dir():
        return []
    return sorted(path for path in trajectories.iterdir() if path.is_dir())


def discover_runs(arm: Path) -> tuple[list[tuple[int, Path]], list[Path], list[Path]]:
    runs: list[tuple[int, Path]] = []
    capitalized: list[Path] = []
    unknown: list[Path] = []
    if not arm.is_dir():
        return runs, capitalized, unknown
    for entry in sorted(arm.iterdir()):
        if entry.is_file() and entry.name == "pass_summary.json":
            continue
        if entry.is_dir() and (match := RUN_DIR_RE.fullmatch(entry.name)):
            runs.append((int(match.group(1)), entry))
            continue
        if entry.is_dir() and (match := BAD_RUN_DIR_RE.fullmatch(entry.name)):
            capitalized.append(entry)
            runs.append((int(match.group(1)), entry))
            continue
        unknown.append(entry)
    return sorted(runs, key=lambda item: (item[0], item[1].name)), capitalized, unknown


def build_raw_index(root: Path) -> dict[str, Path]:
    index: dict[str, Path] = {}
    for result_path in sorted(root.glob("*/trajectory/*/Run */result.json")):
        result = load_json(result_path)
        if not isinstance(result, dict) or not isinstance(result.get("id"), str):
            continue
        index.setdefault(result["id"], result_path.parent)
    return index


def parse_test_registrations(path: Path) -> list[tuple[str, int]] | None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, SyntaxError):
        return None
    registrations: list[tuple[str, int]] = []
    for statement in tree.body:
        if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call):
            continue
        call = statement.value
        function = call.func
        if not (
            isinstance(function, ast.Attribute)
            and isinstance(function.value, ast.Name)
            and function.value.id == "criteria"
        ):
            continue
        weight_node = next((item.value for item in call.keywords if item.arg == "weight"), None)
        weight: Any = None
        if isinstance(weight_node, ast.Constant):
            weight = weight_node.value
        elif (
            isinstance(weight_node, ast.UnaryOp)
            and isinstance(weight_node.op, (ast.USub, ast.UAdd))
            and isinstance(weight_node.operand, ast.Constant)
        ):
            raw = weight_node.operand.value
            if isinstance(raw, int) and not isinstance(raw, bool):
                weight = -raw if isinstance(weight_node.op, ast.USub) else raw
        if not isinstance(weight, int) or isinstance(weight, bool):
            return None
        registrations.append((function.attr, weight))
    return registrations


def recorded_test_values(details: Any) -> dict[str, float]:
    values: dict[str, float] = {}
    for name, component in components_by_name(details).items():
        detail = component.get("detail")
        if name == "judge" or not isinstance(detail, dict) or not isinstance(detail.get("criteria"), list):
            continue
        for item in detail["criteria"]:
            if isinstance(item, dict) and isinstance(item.get("name"), str):
                value = fnum(item.get("value"))
                if value is not None:
                    values[item["name"]] = value
    return values


def components_by_name(details: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(details, dict):
        return {}
    reward = details.get("reward")
    if not isinstance(reward, dict) or not isinstance(reward.get("components"), list):
        return {}
    result: dict[str, dict[str, Any]] = {}
    for component in reward["components"]:
        if isinstance(component, dict) and isinstance(component.get("name"), str):
            result[component["name"]] = component
    return result


def detail_is_synthesized(details: Any) -> bool:
    return (
        isinstance(details, dict)
        and isinstance(details.get("reward"), dict)
        and details["reward"].get("synthesized") is True
    )


def check_ordered_mapping(
    rep: BundleReport,
    check_id: str,
    label: str,
    value: Any,
    required: tuple[str, ...],
    canonical: tuple[str, ...] | None = None,
) -> None:
    """C5: A generated object carries required keys in canonical order.

    Producer-owned JSON is intentionally deterministic, so missing or reordered
    keys expose a hand rewrite or the wrong producer. Unknown keys warn because
    a future producer may add evidence without invalidating existing fields.
    """
    if not isinstance(value, dict):
        rep.add(FAIL, check_id, f"{label} is not a JSON object -- regenerate this JSON from its authoritative producer")
        return
    order = canonical or required
    keys = list(value)
    missing = [key for key in required if key not in value]
    if missing:
        rep.add(FAIL, check_id, f"{label} missing key(s) {missing} -- regenerate this JSON from its authoritative producer")
    extras = [key for key in keys if key not in order]
    if extras:
        rep.add(WARN, check_id, f"{label} has unexpected key(s) {extras} -- confirm the producer change before shipping")
    common = [key for key in keys if key in order]
    expected = [key for key in order if key in value]
    if common != expected:
        rep.add(FAIL, check_id, f"{label} key order is {common}, expected {expected} -- regenerate this JSON from its authoritative producer")


def check_bundle_tree(bundle: Path, rep: BundleReport) -> None:
    """C0/C7: The bundle tree is exact and every required file is non-empty.

    The current delivery builder emits six root entries and a five-file tests
    directory. Retired rubric.json and test_weights.json are second sources of
    truth, while arbitrary empty input data remains valid and is not checked.
    """
    rep.ran("C0", "C7")
    entries = {path.name for path in bundle.iterdir()}
    missing_root = sorted(ROOT_ENTRIES - entries)
    extra_root = sorted(entries - ROOT_ENTRIES)
    if missing_root:
        rep.add(FAIL, "C0", f"missing root entries: {missing_root} -- re-package")
    if extra_root:
        rep.add(FAIL, "C0", f"unexpected root entries: {extra_root} -- re-package")
    for relative in BUNDLE_REQUIRED:
        path = bundle / relative
        if not path.is_file():
            rep.add(FAIL, "C0", f"missing required bundle file: {relative} -- re-package")
        elif path.stat().st_size == 0:
            rep.add(FAIL, "C7", f"required bundle file is empty: {relative} -- re-package")
    tests = bundle / "tests"
    if tests.is_dir():
        test_entries = {path.name for path in tests.iterdir()}
        for retired in ("rubric.json", "test_weights.json"):
            if retired in test_entries:
                rep.add(
                    FAIL,
                    "C0",
                    f"tests/{retired} is retired in the current format and must not ship -- re-package",
                )
        extras = sorted(test_entries - TEST_ENTRIES)
        if extras:
            rep.add(FAIL, "C0", f"tests/ has unexpected current-format entries: {extras} -- re-package")


def check_lfs(bundle: Path, rep: BundleReport) -> None:
    """C8: No Git-LFS pointer stub ships in place of task content.

    A pointer is a small metadata file that satisfies an existence check while
    withholding the bytes the task reads. Only small files under environment/
    and tests/ are scanned; opaque agent artifacts are deliberately excluded.
    """
    rep.ran("C8")
    for root_name in ("environment", "tests"):
        root = bundle / root_name
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.stat().st_size > 400:
                continue
            try:
                head = path.read_bytes()[:64]
            except OSError as error:
                rep.add(WARN, "C8", f"could not read {path.relative_to(bundle)}: {error} -- restore readable task content and re-package")
                continue
            if head.startswith(b"version https://git-lfs"):
                rep.add(FAIL, "C8", f"{path.relative_to(bundle)} is a Git-LFS pointer stub -- fetch the LFS object and re-package")


def check_placeholders(bundle: Path, rep: BundleReport) -> None:
    """C9: No unambiguous authoring work marker remains in shipped sources.

    TODO, FIXME, XXX, HACK and lorem ipsum indicate unfinished authoring work.
    Lowercase Python identifiers such as ``todo`` are deliberately ignored, as
    are domain words such as placeholder and TBD that produced false positives.
    """
    rep.ran("C9")
    for relative in PLACEHOLDER_FILES:
        path = bundle / relative
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            rep.add(WARN, "C9", f"could not scan {relative}: {error} -- make the file readable and review it before shipping")
            continue
        for line_number, line in enumerate(text.splitlines(), 1):
            match = PLACEHOLDER_RE.search(line)
            if match:
                if path.suffix == ".py" and match.group(0).lower() != "lorem ipsum":
                    if match.group(0) != match.group(0).upper() and not line.lstrip().startswith("#"):
                        continue
                rep.add(
                    WARN,
                    "C9",
                    f"{relative}:{line_number} contains '{match.group(0)}': {line.strip()[:80]} -- resolve or explain the marker before shipping",
                )


def check_leaks(bundle: Path, rep: BundleReport) -> None:
    """C3: No raw-run intermediate or build junk escaped into delivery.

    The names come from Harbor, finalize and agent working directories and are
    removed by packaging. artifacts/ is opaque evidence and is not inspected
    except that .DS_Store is never valid delivery content.
    """
    rep.ran("C3")
    for path in bundle.rglob("*"):
        relative = path.relative_to(bundle)
        inside_artifacts = "artifacts" in relative.parts
        if inside_artifacts and path.name != ".DS_Store":
            continue
        if path.name in JUNK_NAMES or (path.is_file() and path.suffix in JUNK_SUFFIXES):
            rep.add(FAIL, "C3", f"build junk shipped: {relative} -- re-package")
        elif path.is_dir() and path.name in LEAK_DIRS:
            rep.add(FAIL, "C3", f"leaked internal directory: {relative}/ -- re-package")
        elif path.is_file() and path.name in LEAK_FILES:
            rep.add(FAIL, "C3", f"leaked internal file: {relative} -- re-package")


def check_authors(bundle: Path, rep: BundleReport) -> None:
    """E2: task.toml credits an author with an ethara.ai address.

    Attribution lives only in task.toml, so a missing identity leaves nobody
    answerable when a score is questioned. The accepted domain is ethara.ai or
    a subdomain; name-to-email similarity is left to Input Bundle QC.
    """
    rep.ran("E2")
    task = load_toml(bundle / "task.toml")
    if task is None:
        rep.add(FAIL, "E2", "task.toml does not parse -- one-line edit to restore valid author metadata")
        return
    authors = (task.get("task") or {}).get("authors")
    if not isinstance(authors, list) or not authors:
        rep.add(FAIL, "E2", "task.toml has no author entries -- one-line edit to add the author")
        return
    for index, author in enumerate(authors):
        if not isinstance(author, dict) or set(author) != {"name", "email"}:
            rep.add(FAIL, "E2", f"author {index} must contain exactly name and email -- one-line edit")
            continue
        name = author.get("name")
        email = author.get("email")
        if not isinstance(name, str) or not name.strip():
            rep.add(FAIL, "E2", f"author {index} has no name -- one-line edit")
        if not isinstance(email, str) or "@" not in email:
            rep.add(FAIL, "E2", f"author {index} has no valid email -- one-line edit")
            continue
        host = email.rsplit("@", 1)[1].lower()
        if host != "ethara.ai" and not host.endswith(".ethara.ai"):
            rep.add(FAIL, "E2", f"author {index} email must use ethara.ai or a subdomain: {email!r} -- one-line edit")


def check_run_naming(
    arm: Path,
    runs: list[tuple[int, Path]],
    capitalized: list[Path],
    unknown: list[Path],
    rep: BundleReport,
) -> None:
    """C1: An arm contains only pass_summary.json and contiguous run_1..run_N.

    Capitalized ``Run N`` is raw Harbor layout and proves reshaping was skipped.
    Any N >= 1 is valid, including a single run_1; gaps, run_0, duplicate indices
    and unrelated entries mean the published run set is not the graded set.
    """
    rep.ran("C1")
    label = f"{arm.parent.name}/{arm.name}"
    for path in capitalized:
        rep.add(FAIL, "C1", f"{label}: '{path.name}' is unreshaped raw naming; use run_N -- re-package")
    for path in unknown:
        rep.add(FAIL, "C1", f"{label}: unexpected arm entry {path.name!r} -- re-package")
    if not runs:
        rep.add(FAIL, "C1", f"{label}: empty arm with no run_N directories -- re-package")
        return
    indices = [index for index, _run in runs]
    expected = list(range(1, len(runs) + 1))
    if indices != expected:
        rep.add(FAIL, "C1", f"{label}: run indices {indices}, expected contiguous {expected} -- re-package")


def check_run_contents(run: Path, rep: BundleReport) -> None:
    """C2/C7: A run carries the canonical evidence tree and no empty requirement.

    Missing canonical evidence prevents independent review. Unknown agent,
    verifier or run-root entries warn for forward compatibility. artifacts/
    remains opaque here and is checked only through its manifest in E5.
    """
    label = run_label(run)
    rep.ran("C2", "C7")
    for relative in RUN_REQUIRED_FILES:
        path = run / relative
        if not path.is_file():
            rep.add(FAIL, "C2", f"{label}: missing {relative} -- re-package")
        elif path.stat().st_size == 0:
            rep.add(FAIL, "C7", f"{label}: required file is empty: {relative} -- re-package")
    for directory in ("agent", "artifacts", "verifier"):
        if not (run / directory).is_dir():
            rep.add(FAIL, "C2", f"{label}: missing {directory}/ -- re-package")
    if run.is_dir():
        extras = sorted(path.name for path in run.iterdir() if path.name not in RUN_ROOT_ENTRIES)
        for extra in extras:
            rep.add(WARN, "C2", f"{label}: unexpected run-root entry {extra} -- confirm or re-package")
    for directory, allowed in (("agent", AGENT_ENTRIES), ("verifier", VERIFIER_ENTRIES)):
        root = run / directory
        if not root.is_dir():
            continue
        entries = {path.name for path in root.iterdir()}
        missing = sorted(allowed - entries)
        extras = sorted(entries - allowed)
        for name in missing:
            rep.add(FAIL, "C2", f"{label}: missing {directory}/{name} -- re-package")
        for name in extras:
            rep.add(WARN, "C2", f"{label}: unexpected {directory}/{name} -- confirm or re-package")


def check_json_orders(arm: Path, run: Path, rep: BundleReport) -> None:
    """C5: Every generated JSON artifact uses its producer's canonical key order.

    The check covers report, score, summary, usage, CTRF, reward details, result
    and scalar reward files, including their generated nested objects. It never
    checks config.json because three legitimate key-order variants exist.
    """
    rep.ran("C5")
    label = run_label(run)
    report = load_json(run / "report.json")
    score = load_json(run / "verifier" / "score.json")
    summary = load_json(arm / "pass_summary.json")
    usage = load_json(run / "trajectory_usage.json")
    ctrf = load_json(run / "verifier" / "ctrf.json")
    details = load_json(run / "verifier" / "reward-details.json")
    result = load_json(run / "result.json")
    reward = load_json(run / "verifier" / "reward.json")
    reward_raw = load_json(run / "verifier" / "reward_raw.json")
    check_ordered_mapping(rep, "C5", f"{label}: report.json", report, REPORT_ORDER)
    check_ordered_mapping(rep, "C5", f"{label}: score.json", score, SCORE_ORDER)
    check_ordered_mapping(rep, "C5", f"{arm.name}: pass_summary.json", summary, SUMMARY_ORDER)
    if isinstance(summary, dict) and isinstance(summary.get("per_run"), list):
        for index, item in enumerate(summary["per_run"]):
            check_ordered_mapping(rep, "C5", f"{arm.name}: per_run[{index}]", item, PER_RUN_ORDER)
    if not isinstance(usage, list) or not usage:
        rep.add(FAIL, "C5", f"{label}: trajectory_usage.json is not a non-empty array -- regenerate from the usage producer")
    else:
        for index, item in enumerate(usage):
            check_ordered_mapping(rep, "C5", f"{label}: usage[{index}]", item, USAGE_ORDER)
            if isinstance(item, dict):
                check_ordered_mapping(
                    rep,
                    "C5",
                    f"{label}: usage[{index}]._diagnostics",
                    item.get("_diagnostics"),
                    DIAGNOSTICS_ORDER,
                    (*DIAGNOSTICS_ORDER, "synthesized", "source_files"),
                )
    check_ordered_mapping(rep, "C5", f"{label}: ctrf.json", ctrf, ("results",))
    if isinstance(ctrf, dict):
        results = ctrf.get("results")
        check_ordered_mapping(rep, "C5", f"{label}: ctrf.results", results, CTRF_RESULTS_ORDER)
        if isinstance(results, dict):
            check_ordered_mapping(
                rep, "C5", f"{label}: ctrf.tool", results.get("tool"), CTRF_TOOL_REQUIRED, CTRF_TOOL_ORDER
            )
            check_ordered_mapping(
                rep, "C5", f"{label}: ctrf.summary", results.get("summary"), CTRF_SUMMARY_ORDER
            )
            tests = results.get("tests")
            if isinstance(tests, list):
                for index, item in enumerate(tests):
                    check_ordered_mapping(
                        rep, "C5", f"{label}: ctrf.tests[{index}]", item, CTRF_TEST_ORDER
                    )
    check_ordered_mapping(rep, "C5", f"{label}: reward-details.json", details, REWARD_DETAIL_ORDER)
    if isinstance(details, dict):
        group = details.get("reward")
        if detail_is_synthesized(details):
            check_ordered_mapping(
                rep,
                "C5",
                f"{label}: reward-details.reward",
                group,
                ("kind", "score", "aggregation", "components", "synthesized", "source_files", "note"),
            )
        else:
            check_ordered_mapping(
                rep, "C5", f"{label}: reward-details.reward", group, REWARD_GROUP_ORDER
            )
        if isinstance(group, dict) and isinstance(group.get("components"), list):
            for component_index, component in enumerate(group["components"]):
                prefix = f"{label}: component[{component_index}]"
                check_ordered_mapping(rep, "C5", prefix, component, COMPONENT_ORDER)
                if not isinstance(component, dict):
                    continue
                detail = component.get("detail")
                kind = detail.get("kind") if isinstance(detail, dict) else None
                expected_detail = LLM_DETAIL_ORDER if kind == "llm" else PROGRAM_DETAIL_ORDER
                check_ordered_mapping(rep, "C5", f"{prefix}.detail", detail, expected_detail)
                if not isinstance(detail, dict):
                    continue
                if kind == "llm":
                    check_ordered_mapping(rep, "C5", f"{prefix}.judge", detail.get("judge"), JUDGE_ORDER)
                criteria = detail.get("criteria")
                if isinstance(criteria, list):
                    order = LLM_CRITERION_ORDER if kind == "llm" else PROGRAM_CRITERION_ORDER
                    required = order[:7] if kind == "llm" else order[:5]
                    for criterion_index, criterion in enumerate(criteria):
                        check_ordered_mapping(
                            rep,
                            "C5",
                            f"{prefix}.criteria[{criterion_index}]",
                            criterion,
                            required,
                            order,
                        )
    check_ordered_mapping(rep, "C5", f"{label}: result.json", result, RESULT_ORDER)
    check_ordered_mapping(rep, "C5", f"{label}: reward.json", reward, ("reward",))
    check_ordered_mapping(rep, "C5", f"{label}: reward_raw.json", reward_raw, ("reward",))


def check_item_orders(run: Path, rep: BundleReport) -> None:
    """C6: Report tests and report/score rubric items use canonical field order.

    These arrays are machine-generated and positional consumers rely on their
    stable shape. ``truncation_affected`` is accepted as judge evidence and is
    handled by B7 rather than treated as an unexpected field.
    """
    rep.ran("C6")
    label = run_label(run)
    for relative in ("report.json", "verifier/score.json"):
        value = load_json(run / relative)
        if not isinstance(value, dict) or not isinstance(value.get("rubric"), list):
            continue
        for index, item in enumerate(value["rubric"]):
            if not isinstance(item, dict):
                rep.add(FAIL, "C6", f"{label}: {relative} rubric[{index}] is not an object -- regenerate from report.json")
                continue
            keys = [key for key in item if key != "truncation_affected"]
            missing = [key for key in RUBRIC_ORDER[:8] if key not in item]
            if missing:
                rep.add(FAIL, "C6", f"{label}: {relative} rubric[{index}] missing {missing} -- regenerate from report.json")
            extras = [key for key in keys if key not in RUBRIC_ORDER]
            if extras:
                rep.add(FAIL, "C6", f"{label}: {relative} rubric[{index}] extras {extras} -- regenerate from report.json")
            common = [key for key in keys if key in RUBRIC_ORDER]
            expected = [key for key in RUBRIC_ORDER if key in item]
            if common != expected:
                rep.add(FAIL, "C6", f"{label}: {relative} rubric[{index}] key order {common} -- regenerate from report.json")
    report = load_json(run / "report.json")
    tests = report.get("pytest", {}).get("tests") if isinstance(report, dict) else None
    if isinstance(tests, list):
        for index, item in enumerate(tests):
            if not isinstance(item, dict) or list(item) != list(PYTEST_ITEM_ORDER):
                rep.add(FAIL, "C6", f"{label}: pytest.tests[{index}] fields are not canonical -- regenerate report.json from grader output")


def projected_score(report: dict[str, Any]) -> dict[str, Any]:
    projected: dict[str, Any] = {}
    for key in SCORE_ORDER:
        if key == "rubric":
            rubric: list[dict[str, Any]] = []
            for item in report.get("rubric") or []:
                if not isinstance(item, dict):
                    continue
                ordered = {field: item[field] for field in RUBRIC_ORDER if field in item}
                if item.get("passed") is not False:
                    ordered.pop("justification", None)
                rubric.append(ordered)
            projected["rubric"] = rubric
        elif key in report:
            projected[key] = report[key]
    return projected


def check_score_projection(run: Path, rep: BundleReport) -> None:
    """A2: score.json is the exact ordered projection of report.json.

    package_rfp_bundles copies seven report fields and strips justification from
    passed rubric items; it never recomputes scores. A mismatch means score.json
    was generated from another report or was left stale after re-judging.
    """
    rep.ran("A2")
    report = load_json(run / "report.json")
    score = load_json(run / "verifier" / "score.json")
    if not isinstance(report, dict) or not isinstance(score, dict):
        return
    expected = projected_score(report)
    if score != expected:
        rep.add(FAIL, "A2", f"{run_label(run)}: score.json is not the exact report projection -- regenerate score.json from report.json")


def check_run_indices(index: int, run: Path, rep: BundleReport) -> None:
    """A3: Every recorded run index matches the enclosing run_N directory.

    Stale indices collapse joins and can attach scores or usage to the wrong
    trial after runs are moved. The report, score and every usage diagnostics
    item must independently identify the same directory number.
    """
    rep.ran("A3")
    label = run_label(run)
    for relative in ("report.json", "verifier/score.json"):
        value = load_json(run / relative)
        actual = value.get("run_index") if isinstance(value, dict) else None
        if actual != index:
            rep.add(FAIL, "A3", f"{label}: {relative} run_index {actual!r}, expected {index} -- re-package from correctly indexed raw runs")
    usage = load_json(run / "trajectory_usage.json")
    if isinstance(usage, list):
        for item_index, item in enumerate(usage):
            diagnostics = item.get("_diagnostics") if isinstance(item, dict) else None
            actual = diagnostics.get("run_index") if isinstance(diagnostics, dict) else None
            if actual != index:
                rep.add(
                    FAIL,
                    "A3",
                    f"{label}: trajectory_usage[{item_index}] run_index {actual!r}, expected {index} -- re-package from correctly indexed raw runs",
                )


def check_pass_summary(arm: Path, runs: list[tuple[int, Path]], rep: BundleReport) -> None:
    """A1: pass_summary.json is the true aggregate of its run reports.

    generate_pass_summary derives every per-run value and rounded average from
    report.json. The discovered on-disk run count is authoritative, so stale,
    dropped or duplicated summary entries cannot silently change the headline.
    """
    rep.ran("A1")
    summary = load_json(arm / "pass_summary.json")
    label = f"{arm.parent.name}/{arm.name}"
    if not isinstance(summary, dict):
        rep.add(FAIL, "A1", f"{label}: pass_summary.json is missing or invalid -- regenerate it from report.json")
        return
    if summary.get("runs") != len(runs):
        rep.add(FAIL, "A1", f"{label}: summary runs={summary.get('runs')!r}, found {len(runs)} -- regenerate it from report.json")
    per_run = summary.get("per_run")
    if not isinstance(per_run, list):
        rep.add(FAIL, "A1", f"{label}: per_run is not an array -- regenerate pass_summary.json from report.json")
        return
    reports: dict[int, dict[str, Any]] = {}
    for index, run in runs:
        report = load_json(run / "report.json")
        if isinstance(report, dict):
            reports[index] = report
    if len(per_run) != len(runs):
        rep.add(FAIL, "A1", f"{label}: per_run has {len(per_run)} entries for {len(runs)} runs -- regenerate pass_summary.json from report.json")
    tests: list[float] = []
    rubrics: list[float] = []
    combined: list[float] = []
    seen: set[int] = set()
    for item in per_run:
        if not isinstance(item, dict) or not isinstance(item.get("run_index"), int):
            rep.add(FAIL, "A1", f"{label}: invalid per_run entry {short(item)} -- regenerate pass_summary.json from report.json")
            continue
        index = item["run_index"]
        report = reports.get(index)
        if report is None or index in seen:
            rep.add(FAIL, "A1", f"{label}: unknown or duplicate per_run index {index} -- regenerate pass_summary.json from report.json")
            continue
        seen.add(index)
        for field_name in ("include_multimodal", "test_weights_percentage", "rubric_weights_percentage"):
            if item.get(field_name) != report.get(field_name):
                rep.add(
                    FAIL,
                    "A1",
                    f"{label}: run_{index} {field_name} summary={item.get(field_name)!r} report={report.get(field_name)!r} -- regenerate pass_summary.json from report.json",
                )
        test_value = fnum(report.get("test_weights_percentage"))
        rubric_value = fnum(report.get("rubric_weights_percentage"))
        if test_value is None or rubric_value is None:
            continue
        expected_combined = round((test_value + rubric_value) / 2.0, 2)
        if not close(fnum(item.get("combined_score")), expected_combined):
            rep.add(FAIL, "A1", f"{label}: run_{index} combined score is stale -- regenerate pass_summary.json from report.json")
        tests.append(test_value)
        rubrics.append(rubric_value)
        combined.append(expected_combined)
    for key, values in (
        ("average_test_weights_percentage", tests),
        ("average_rubric_weights_percentage", rubrics),
        ("average_combined_score", combined),
    ):
        if values and not close(fnum(summary.get(key)), round(sum(values) / len(values), 2)):
            rep.add(FAIL, "A1", f"{label}: {key} does not equal its run-report average -- regenerate pass_summary.json from report.json")


def check_rubric_mapping(bundle: Path, run: Path, rep: BundleReport) -> None:
    """A4: The report rubric matches tests/judge.toml criterion by criterion.

    judge_trajectory maps number from id, criterion from description, type from
    criterion.type, annotations into target/importance, and weight into score
    and polarity. Drift means judge.toml changed after this run was graded.
    """
    rep.ran("A4")
    judge = load_toml(bundle / "tests" / "judge.toml")
    report = load_json(run / "report.json")
    criteria = judge.get("criterion") if isinstance(judge, dict) else None
    rubric = report.get("rubric") if isinstance(report, dict) else None
    label = run_label(run)
    if not isinstance(criteria, list) or not isinstance(rubric, list):
        rep.add(FAIL, "A4", f"{label}: judge criteria or report rubric is unreadable -- judge.toml changed after grading; re-grade, do not hand-edit")
        return
    if len(criteria) != len(rubric):
        rep.add(FAIL, "A4", f"{label}: {len(rubric)} report items for {len(criteria)} criteria -- judge.toml changed after grading; re-grade, do not hand-edit")
    for position, (criterion, item) in enumerate(zip(criteria, rubric), 1):
        if not isinstance(criterion, dict) or not isinstance(item, dict):
            rep.add(FAIL, "A4", f"{label}: criterion {position} is malformed -- judge.toml changed after grading; re-grade, do not hand-edit")
            continue
        annotations = criterion.get("annotations")
        if not isinstance(annotations, dict):
            annotations = {}
        criterion_id = criterion.get("id")
        try:
            number = int(str(criterion_id)[1:])
        except (ValueError, TypeError):
            rep.add(FAIL, "A4", f"{label}: invalid judge criterion id {criterion_id!r} -- judge.toml changed after grading; re-grade, do not hand-edit")
            continue
        weight = fnum(criterion.get("weight"))
        expected = {
            "number": number,
            "criterion": criterion.get("description", criterion.get("name", "")),
            "type": criterion.get("type", "binary"),
            "evaluation_target": annotations.get("evaluation_target", "trajectory"),
            "importance": annotations.get("importance", "important"),
            "score": weight,
            "is_positive": weight is not None and weight >= 0,
        }
        for key, expected_value in expected.items():
            if item.get(key) != expected_value:
                rep.add(
                    FAIL,
                    "A4",
                    f"{label}: {criterion_id} {key}={item.get(key)!r}, expected {expected_value!r} -- judge.toml changed after grading; re-grade, do not hand-edit",
                )


def list_name_weights(items: Any) -> list[tuple[str, float]] | None:
    if not isinstance(items, list):
        return None
    result: list[tuple[str, float]] = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            return None
        weight = fnum(item.get("weight"))
        if weight is None:
            return None
        result.append((item["name"], weight))
    return result


def check_test_alignment(bundle: Path, run: Path, details: Any, rep: BundleReport) -> None:
    """A5: Test names and weights agree across every scoring representation.

    The AST registrations in test_output.py are the source of truth. Reward
    details, CTRF and report pytest entries must preserve that ordered bijection;
    a missing or renamed test changes both credit and the positive denominator.
    """
    rep.ran("A5")
    registrations = parse_test_registrations(bundle / "tests" / "test_output.py")
    components = components_by_name(details)
    program_detail = components.get("test_output", {}).get("detail")
    reward_items = program_detail.get("criteria") if isinstance(program_detail, dict) else None
    ctrf = load_json(run / "verifier" / "ctrf.json")
    ctrf_items = (
        ctrf.get("results", {}).get("tests") if isinstance(ctrf, dict) else None
    )
    report = load_json(run / "report.json")
    report_items = report.get("pytest", {}).get("tests") if isinstance(report, dict) else None
    label = run_label(run)
    if registrations is None:
        rep.add(FAIL, "A5", f"{label}: test_output.py registrations do not parse -- test_output.py changed after grading; re-grade, do not hand-edit")
        return
    expected = [(name, float(weight)) for name, weight in registrations]
    if len({name for name, _weight in expected}) != len(expected):
        rep.add(FAIL, "A5", f"{label}: duplicate test registration names -- test_output.py changed after grading; re-grade, do not hand-edit")
    for source, items in (
        ("reward-details test_output", reward_items),
        ("ctrf tests", ctrf_items),
        ("report pytest.tests", report_items),
    ):
        actual = list_name_weights(items)
        if actual is None:
            rep.add(FAIL, "A5", f"{label}: {source} is missing names or weights -- test_output.py changed after grading; re-grade, do not hand-edit")
        elif actual != expected:
            rep.add(FAIL, "A5", f"{label}: {source} names/weights {actual}, expected {expected} -- test_output.py changed after grading; re-grade, do not hand-edit")


def check_unique_trials(arm: Path, runs: list[tuple[int, Path]], rep: BundleReport) -> None:
    """A6: Every run in an arm is a distinct result.json trial id.

    Copying one trial into several run directories invalidates pass@N while
    leaving every score internally consistent. With one run there is nothing to
    compare, so uniqueness passes vacuously rather than skipping or warning.
    """
    rep.ran("A6")
    if len(runs) < 2:
        return
    seen: dict[str, int] = {}
    for index, run in runs:
        result = load_json(run / "result.json")
        trial_id = result.get("id") if isinstance(result, dict) else None
        if not isinstance(trial_id, str) or not trial_id:
            rep.add(FAIL, "A6", f"{run_label(run)}: result.json has no trial id -- re-run it")
            continue
        if trial_id in seen:
            rep.add(FAIL, "A6", f"{arm.name}: run_{seen[trial_id]} and run_{index} share id {trial_id} -- re-run it")
        seen[trial_id] = index


def check_recomputed_scores(run: Path, details: Any, rep: BundleReport) -> None:
    """A7: Report percentages and component scores recompute from verdicts.

    Test percentages use the CTRF max(0) rule and producer rounding, crediting
    each test with its recorded reward-details value so partial-credit tests
    are not collapsed to their >= 0.5 pass flag; rubric
    percentages apply positive credit and triggered negative penalties; final
    reward averages the rounded halves. Each detail score is its weighted sum.
    """
    rep.ran("A7")
    report = load_json(run / "report.json")
    label = run_label(run)
    if not isinstance(report, dict):
        return
    tests = report.get("pytest", {}).get("tests")
    if isinstance(tests, list):
        recorded = recorded_test_values(details)
        positive = 0.0
        earned = 0.0
        rounding_slack = 0.0
        for item in tests:
            if not isinstance(item, dict) or (weight := fnum(item.get("weight"))) is None:
                continue
            if weight > 0:
                positive += weight
            value = recorded.get(item.get("name"))
            if value is None:
                value = 1.0 if item.get("passed") is True else 0.0
            elif not value.is_integer():
                rounding_slack += abs(weight) * VALUE_ROUNDING
            earned += weight * value
        expected = round(round(max(0.0, earned / positive * 100.0), 4), 2) if positive else 0.0
        slack = TOL + (rounding_slack / positive * 100.0 if positive else 0.0)
        if not close(fnum(report.get("test_weights_percentage")), expected, tolerance=slack):
            rep.add(FAIL, "A7", f"{label}: test percentage does not recompute to {expected} -- re-grade from the recorded verdicts, do not hand-edit")
    rubric = report.get("rubric")
    if isinstance(rubric, list):
        positive = sum(
            fnum(item.get("score")) or 0.0
            for item in rubric
            if isinstance(item, dict) and item.get("is_positive") is True
        )
        earned = sum(
            fnum(item.get("score")) or 0.0
            for item in rubric
            if isinstance(item, dict)
            and bool(item.get("is_positive")) == bool(item.get("passed"))
        )
        expected = round(earned / positive * 100.0, 2) if positive else 0.0
        if not close(fnum(report.get("rubric_weights_percentage")), expected):
            rep.add(FAIL, "A7", f"{label}: rubric percentage does not recompute to {expected} -- re-grade from the recorded verdicts, do not hand-edit")
    test_percentage = fnum(report.get("test_weights_percentage"))
    rubric_percentage = fnum(report.get("rubric_weights_percentage"))
    final = fnum(report.get("final_reward"))
    if test_percentage is not None and rubric_percentage is not None:
        expected = round((test_percentage + rubric_percentage) / 2.0, 2)
        if not close(final, expected):
            rep.add(FAIL, "A7", f"{label}: final_reward does not recompute to {expected} -- re-grade from the recorded verdicts, do not hand-edit")
    for name, component in components_by_name(details).items():
        detail = component.get("detail")
        if not isinstance(detail, dict):
            continue
        criteria = detail.get("criteria")
        if not isinstance(criteria, list):
            continue
        expected = 0.0
        slack = 1e-9
        for item in criteria:
            if not isinstance(item, dict):
                continue
            weight = fnum(item.get("weight")) or 0.0
            value = fnum(item.get("value")) or 0.0
            expected += weight * value
            if not value.is_integer():
                slack += abs(weight) * VALUE_ROUNDING
        if not close(fnum(detail.get("score")), expected, tolerance=slack):
            rep.add(FAIL, "A7", f"{label}: {name} detail.score does not equal {expected} -- re-grade from the recorded verdicts, do not hand-edit")


def check_rubric_verdicts(bundle: Path, run: Path, details: Any, rep: BundleReport) -> None:
    """A8: Report verdicts agree with judge values and judge.toml weight signs.

    Positive criteria pass when value is one; negative criteria pass when the
    bad condition is absent and value is zero. A sign or verdict mismatch means
    the report was built against a different judged criterion definition.
    """
    rep.ran("A8")
    report = load_json(run / "report.json")
    judge = load_toml(bundle / "tests" / "judge.toml")
    rubric = report.get("rubric") if isinstance(report, dict) else None
    criteria = judge.get("criterion") if isinstance(judge, dict) else None
    component = components_by_name(details).get("judge")
    detail = component.get("detail") if isinstance(component, dict) else None
    values = detail.get("criteria") if isinstance(detail, dict) else None
    label = run_label(run)
    if not isinstance(rubric, list) or not isinstance(criteria, list) or not isinstance(values, list):
        rep.add(FAIL, "A8", f"{label}: rubric verdict inputs are incomplete -- judge.toml changed after grading; re-grade, do not hand-edit")
        return
    by_id = {
        item.get("id"): item for item in values if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    for criterion, item in zip(criteria, rubric):
        if not isinstance(criterion, dict) or not isinstance(item, dict):
            continue
        criterion_id = criterion.get("id")
        value_item = by_id.get(criterion_id)
        weight = fnum(criterion.get("weight"))
        if weight is None or not isinstance(value_item, dict):
            rep.add(FAIL, "A8", f"{label}: no judge value for {criterion_id} -- judge.toml changed after grading; re-grade, do not hand-edit")
            continue
        is_positive = weight >= 0
        if item.get("is_positive") is not is_positive:
            rep.add(FAIL, "A8", f"{label}: {criterion_id} sign disagrees with is_positive -- judge.toml changed after grading; re-grade, do not hand-edit")
        value = fnum(value_item.get("value"))
        expected_passed = value is not None and (value >= 0.5 if is_positive else value < 0.5)
        if item.get("passed") is not expected_passed:
            rep.add(FAIL, "A8", f"{label}: {criterion_id} report verdict disagrees with judge value -- judge.toml changed after grading; re-grade, do not hand-edit")


def check_reward_chain(bundle: Path, run: Path, details: Any, rep: BundleReport) -> None:
    """R1-R3: Scalar rewards, group structure and channel weights form one chain.

    R1 proves reward.json is reward_raw multiplied by 100 and raw stays in
    [-1, 1]. R2 binds the weighted-sum group to that raw scalar. R3 derives each
    0.5/positive-total channel weight and recomputes the rounded group score.
    Synthesized details lack criteria, so only the scalar portion can run.
    """
    label = run_label(run)
    reward = load_json(run / "verifier" / "reward.json")
    raw = load_json(run / "verifier" / "reward_raw.json")
    raw_value = fnum(raw.get("reward")) if isinstance(raw, dict) else None
    reward_value = fnum(reward.get("reward")) if isinstance(reward, dict) else None
    rep.ran("R1")
    if raw_value is None or reward_value is None:
        rep.add(FAIL, "R1", f"{label}: reward or reward_raw has no numeric reward -- re-grade to regenerate verifier rewards")
    else:
        if not -1.0 <= raw_value <= 1.0:
            rep.add(FAIL, "R1", f"{label}: raw reward {raw_value} is outside [-1,1] -- re-grade to regenerate verifier rewards")
        expected = round(raw_value * 100.0, 4)
        if not close(reward_value, expected, tolerance=1e-9):
            rep.add(FAIL, "R1", f"{label}: reward {reward_value}, expected raw x100 = {expected} -- re-run the reward rescaler")
    if detail_is_synthesized(details):
        return
    group = details.get("reward") if isinstance(details, dict) else None
    rep.ran("R2")
    if not isinstance(group, dict):
        rep.add(FAIL, "R2", f"{label}: reward-details has no reward group -- re-grade to regenerate reward-details.json")
        return
    if group.get("kind") != "group" or group.get("aggregation") != "weighted-sum":
        rep.add(FAIL, "R2", f"{label}: reward-details must be group/weighted-sum -- re-grade to regenerate reward-details.json")
    components = components_by_name(details)
    if set(components) != {"judge", "test_output"}:
        rep.add(FAIL, "R2", f"{label}: components are {sorted(components)}, expected judge and test_output -- re-grade to regenerate reward-details.json")
    if not close(fnum(group.get("score")), raw_value, tolerance=1e-9):
        rep.add(FAIL, "R2", f"{label}: reward-details score differs from reward_raw -- re-grade to regenerate both files")
    rep.ran("R3")
    registrations = parse_test_registrations(bundle / "tests" / "test_output.py")
    judge_toml = load_toml(bundle / "tests" / "judge.toml")
    reward_toml = load_toml(bundle / "tests" / "reward.toml")
    judge_criteria = judge_toml.get("criterion") if isinstance(judge_toml, dict) else None
    rewards = reward_toml.get("reward") if isinstance(reward_toml, dict) else None
    spec = rewards[0] if isinstance(rewards, list) and len(rewards) == 1 else None
    configured = spec.get("weights") if isinstance(spec, dict) else None
    if registrations is None or not isinstance(judge_criteria, list) or not isinstance(configured, dict):
        rep.add(FAIL, "R3", f"{label}: channel weight inputs are unreadable -- judge.toml/test_output.py changed after grading; re-grade, do not hand-edit")
    else:
        positive_test = sum(weight for _name, weight in registrations if weight > 0)
        positive_judge = sum(
            fnum(item.get("weight")) or 0.0
            for item in judge_criteria
            if isinstance(item, dict) and (fnum(item.get("weight")) or 0.0) > 0
        )
        expected_weights = {
            "test_output": 0.5 / positive_test if positive_test else None,
            "judge": 0.5 / positive_judge if positive_judge else None,
        }
        for name, expected in expected_weights.items():
            configured_weight = fnum(configured.get(name))
            component_weight = fnum(components.get(name, {}).get("weight"))
            if not close(configured_weight, expected, tolerance=1e-15):
                rep.add(FAIL, "R3", f"{label}: reward.toml {name} weight {configured_weight}, expected {expected} -- judge.toml/test_output.py changed after grading; re-grade, do not hand-edit")
            if not close(component_weight, expected, tolerance=1e-15):
                rep.add(FAIL, "R3", f"{label}: reward-details {name} weight {component_weight}, expected {expected} -- judge.toml/test_output.py changed after grading; re-grade, do not hand-edit")
    recomputed = sum(
        (fnum(component.get("weight")) or 0.0)
        * (fnum(component.get("detail", {}).get("score")) or 0.0)
        for component in components.values()
        if isinstance(component.get("detail"), dict)
    )
    if not close(raw_value, round(recomputed, 4), tolerance=1e-9):
        rep.add(FAIL, "R3", f"{label}: component weighted sum {recomputed} does not reproduce raw {raw_value} -- judge.toml/test_output.py changed after grading; re-grade, do not hand-edit")


def check_judge_criteria(bundle: Path, run: Path, details: Any, rep: BundleReport) -> None:
    """R4: Reward-details judge criteria match judge.toml in order.

    Rewardkit serializes id, name, signed weight and description directly from
    judge.toml, with binary values. A mismatch proves the delivered grade used a
    different rubric; synthesized details are skipped rather than guessed.
    """
    rep.ran("R4")
    judge_toml = load_toml(bundle / "tests" / "judge.toml")
    expected = judge_toml.get("criterion") if isinstance(judge_toml, dict) else None
    component = components_by_name(details).get("judge")
    detail = component.get("detail") if isinstance(component, dict) else None
    actual = detail.get("criteria") if isinstance(detail, dict) else None
    label = run_label(run)
    if not isinstance(expected, list) or not isinstance(actual, list):
        rep.add(FAIL, "R4", f"{label}: judge criteria are unavailable -- judge.toml changed after grading; re-grade, do not hand-edit")
        return
    if len(expected) != len(actual):
        rep.add(FAIL, "R4", f"{label}: reward-details has {len(actual)} judge criteria, expected {len(expected)} -- judge.toml changed after grading; re-grade, do not hand-edit")
    for source, recorded in zip(expected, actual):
        if not isinstance(source, dict) or not isinstance(recorded, dict):
            rep.add(FAIL, "R4", f"{label}: malformed judge criterion -- judge.toml changed after grading; re-grade, do not hand-edit")
            continue
        for field_name, expected_value in (
            ("id", source.get("id")),
            ("name", source.get("name")),
            ("weight", fnum(source.get("weight"))),
            ("description", source.get("description")),
        ):
            if recorded.get(field_name) != expected_value:
                rep.add(FAIL, "R4", f"{label}: {source.get('id')} {field_name} drifted -- judge.toml changed after grading; re-grade, do not hand-edit")
        value = fnum(recorded.get("value"))
        if value not in {0.0, 1.0}:
            rep.add(FAIL, "R4", f"{label}: {source.get('id')} value {value!r} is not binary -- judge.toml changed after grading; re-grade, do not hand-edit")


def check_ctrf(run: Path, details: Any, rep: BundleReport) -> None:
    """R5: ctrf.json exactly represents the programmatic reward channel.

    rewardkit_results marks status passed whenever raw value >= 0.5, regardless
    of     weight sign. Therefore an untriggered negative criterion correctly shows
    ``failed`` and must not be flagged. Weighted percentage includes signed
    weights, clamps only below at zero, then rounds to four decimals. The tool
    version is rewardkit's placeholder "unknown" before masking and absent
    after it, because the masker drops the placeholder; both are accepted.
    """
    rep.ran("R5")
    label = run_label(run)
    component = components_by_name(details).get("test_output")
    detail = component.get("detail") if isinstance(component, dict) else None
    criteria = detail.get("criteria") if isinstance(detail, dict) else None
    ctrf = load_json(run / "verifier" / "ctrf.json")
    results = ctrf.get("results") if isinstance(ctrf, dict) else None
    tests = results.get("tests") if isinstance(results, dict) else None
    summary = results.get("summary") if isinstance(results, dict) else None
    tool = results.get("tool") if isinstance(results, dict) else None
    if not isinstance(criteria, list) or not isinstance(tests, list) or not isinstance(summary, dict):
        rep.add(FAIL, "R5", f"{label}: CTRF or test-channel criteria are incomplete -- regenerate ctrf.json from reward-details.json")
        return
    expected_tests = []
    for item in criteria:
        if not isinstance(item, dict):
            continue
        value = fnum(item.get("value")) or 0.0
        expected_tests.append(
            {
                "name": item.get("name", ""),
                "status": "passed" if value >= 0.5 else "failed",
                "weight": fnum(item.get("weight")),
            }
        )
    if tests != expected_tests:
        rep.add(FAIL, "R5", f"{label}: CTRF tests do not exactly represent test criteria -- regenerate ctrf.json from reward-details.json")
    passed = sum(1 for item in expected_tests if item["status"] == "passed")
    positive = sum(
        fnum(item.get("weight")) or 0.0
        for item in criteria
        if isinstance(item, dict) and (fnum(item.get("weight")) or 0.0) > 0
    )
    earned = sum(
        (fnum(item.get("weight")) or 0.0) * (fnum(item.get("value")) or 0.0)
        for item in criteria
        if isinstance(item, dict)
    )
    percentage = max(0.0, earned / positive * 100.0) if positive else 0.0
    expected_summary = {
        "tests": len(expected_tests),
        "passed": passed,
        "failed": len(expected_tests) - passed,
        "overall_score": round(percentage / 100.0, 4),
        "weighted_percentage": round(percentage, 4),
    }
    if summary != expected_summary:
        rep.add(FAIL, "R5", f"{label}: CTRF summary {summary}, expected {expected_summary} -- regenerate ctrf.json from reward-details.json")
    version = tool.get("version") if isinstance(tool, dict) else None
    tool_ok = (
        isinstance(tool, dict)
        and tool.get("name") == "pytest"
        and tool.get("source") == "rewardkit"
        and set(tool) <= set(CTRF_TOOL_ORDER)
        and ("version" not in tool or (isinstance(version, str) and bool(version.strip())))
    )
    if not tool_ok:
        rep.add(FAIL, "R5", f"{label}: CTRF tool metadata is not the rewardkit synthesizer shape -- regenerate ctrf.json from reward-details.json")


def check_customer_reward(run: Path, rep: BundleReport) -> None:
    """R6: The customer-facing report score agrees with reward.json.

    Report halves are rounded before averaging while rewardkit rounds the final
    weighted sum, producing at most 0.01 drift across the measured 51 runs; TOL
    admits that. Larger divergence warns, especially when CTRF's max(0) clamp
    makes the displayed test half differ materially from the raw reward.
    """
    rep.ran("R6")
    report = load_json(run / "report.json")
    reward = load_json(run / "verifier" / "reward.json")
    report_value = fnum(report.get("final_reward")) if isinstance(report, dict) else None
    reward_value = fnum(reward.get("reward")) if isinstance(reward, dict) else None
    if report_value is not None and reward_value is not None and not close(report_value, reward_value):
        rep.add(
            WARN,
            "R6",
            f"{run_label(run)}: report final_reward {report_value} and reward {reward_value} diverge by {abs(report_value - reward_value):.4f} -- inspect clamp/rounding provenance before shipping",
        )


def check_judges(bundle: Path, arms: list[Path], rep: BundleReport) -> None:
    """B2: One judge graded every run in every arm.

    Scores from different judges are not comparable, so mixing judges can create
    a false model gap while every run remains internally consistent. A one-arm
    bundle passes vacuously when all of its runs name one judge.
    """
    rep.ran("B2")
    recorded: dict[str, set[str]] = {}
    for arm in arms:
        judges: set[str] = set()
        runs, _capitalized, _unknown = discover_runs(arm)
        for _index, run in runs:
            report = load_json(run / "report.json")
            if isinstance(report, dict) and isinstance(report.get("judge_model"), str):
                judges.add(report["judge_model"])
        if judges:
            recorded[arm.name] = judges
        if len(judges) > 1:
            rep.add(FAIL, "B2", f"{arm.name}: multiple judges within arm: {sorted(judges)} -- re-judge the arm with {REQUIRED_JUDGE}")
    all_judges = set().union(*recorded.values()) if recorded else set()
    if len(all_judges) > 1:
        rep.add(FAIL, "B2", f"bundle arms were graded by different judges: {recorded} -- re-judge every arm with {REQUIRED_JUDGE}")


def check_pinned_judge(bundle: Path, run: Path, details: Any, rep: BundleReport) -> None:
    """B1: The judge is pinned everywhere to gpt-5.6-sol.

    report, score, reward details and judge.toml independently record the judge.
    Missing or conflicting values make the grade unauditable; judge.toml alone
    uses the provider-qualified ``openai/gpt-5.6-sol`` spelling.
    """
    rep.ran("B1")
    label = run_label(run)
    report = load_json(run / "report.json")
    score = load_json(run / "verifier" / "score.json")
    judge_toml = load_toml(bundle / "tests" / "judge.toml")
    component = components_by_name(details).get("judge")
    detail = component.get("detail") if isinstance(component, dict) else None
    judge_meta = detail.get("judge") if isinstance(detail, dict) else None
    values = {
        "report.json": report.get("judge_model") if isinstance(report, dict) else None,
        "score.json": score.get("judge_model") if isinstance(score, dict) else None,
        "reward-details": judge_meta.get("model") if isinstance(judge_meta, dict) else None,
        "judge.toml": (judge_toml.get("judge") or {}).get("judge") if isinstance(judge_toml, dict) else None,
    }
    expected = {
        "report.json": REQUIRED_JUDGE,
        "score.json": REQUIRED_JUDGE,
        "reward-details": REQUIRED_JUDGE,
        "judge.toml": f"openai/{REQUIRED_JUDGE}",
    }
    for source, value in values.items():
        if value != expected[source]:
            rep.add(FAIL, "B1", f"{label}: {source} judge {value!r}, expected {expected[source]!r} -- re-judge with {REQUIRED_JUDGE}")


def check_judge_evidence(run: Path, details: Any, rep: BundleReport) -> None:
    """B3: The judge produced complete measured evidence for every verdict.

    Dead-model markers, criterion errors, blank reasoning or empty judge output
    mean no defensible evaluation occurred. Failed report items without a reason
    warn; empty justification on passed items is normal producer behavior.
    Empty report judge_usage is handled separately by B8 and is not a failure.
    """
    rep.ran("B3")
    label = run_label(run)
    report = load_json(run / "report.json")
    if isinstance(report, dict):
        model = str(report.get("judge_model") or "")
        if any(marker in model for marker in ("SKIPPED", "(FAILED)", "(TIMEOUT)")):
            rep.add(FAIL, "B3", f"{label}: judge model carries a dead-judge marker: {model!r} -- re-judge")
        rubric = report.get("rubric")
        if isinstance(rubric, list):
            unexplained = sum(
                1
                for item in rubric
                if isinstance(item, dict)
                and item.get("passed") is False
                and not str(item.get("justification") or "").strip()
            )
            if unexplained:
                rep.add(WARN, "B3", f"{label}: {unexplained} failed rubric items have no justification -- re-judge")
    component = components_by_name(details).get("judge")
    detail = component.get("detail") if isinstance(component, dict) else None
    if not isinstance(detail, dict):
        rep.add(FAIL, "B3", f"{label}: no judge detail exists -- re-judge")
        return
    criteria = detail.get("criteria")
    if not str(detail.get("judge_output") or "").strip():
        rep.add(FAIL, "B3", f"{label}: judge_output is empty -- re-judge")
    if isinstance(criteria, list):
        for item in criteria:
            if not isinstance(item, dict):
                continue
            if item.get("error"):
                rep.add(FAIL, "B3", f"{label}: {item.get('id')} judge error: {item.get('error')} -- re-judge")
            if not str(item.get("reasoning") or "").strip():
                rep.add(FAIL, "B3", f"{label}: {item.get('id')} judge reasoning is empty -- re-judge")


def check_infrastructure(run: Path, rep: BundleReport) -> None:
    """B4: No run was zeroed by an infrastructure failure.

    Exceptions that coincide with zero score halves and no passing test measure
    infrastructure rather than the model. An exception after real results only
    warns because the failure may have occurred during post-grade bookkeeping.
    """
    rep.ran("B4")
    result = load_json(run / "result.json")
    report = load_json(run / "report.json")
    if not isinstance(result, dict) or not result.get("exception_info"):
        return
    test = fnum(report.get("test_weights_percentage")) if isinstance(report, dict) else None
    rubric = fnum(report.get("rubric_weights_percentage")) if isinstance(report, dict) else None
    passed = report.get("pytest", {}).get("passed") if isinstance(report, dict) else None
    detail = result.get("exception_info")
    if test == 0.0 and rubric == 0.0 and not passed:
        rep.add(FAIL, "B4", f"{run_label(run)}: {short(detail)} zeroed both score halves -- re-run it")
    else:
        rep.add(WARN, "B4", f"{run_label(run)}: recorded {short(detail)} after producing real results -- re-run it")


def check_degenerate(run: Path, rep: BundleReport) -> None:
    """B5: No score is degenerate under the team's rerun policy.

    Test 0, rubric 0, test 100 and overall 0/100 carry no useful discrimination
    and require another sample. Negative individual halves are valid; a negative
    overall score warns because penalties exceeded earned credit.
    """
    rep.ran("B5")
    report = load_json(run / "report.json")
    if not isinstance(report, dict):
        return
    label = run_label(run)
    test = fnum(report.get("test_weights_percentage"))
    rubric = fnum(report.get("rubric_weights_percentage"))
    final = fnum(report.get("final_reward"))
    if test == 0.0:
        rep.add(FAIL, "B5", f"{label}: test score is exactly 0 -- re-run it")
    if rubric == 0.0:
        rep.add(FAIL, "B5", f"{label}: rubric score is exactly 0 -- re-run it")
    if test == 100.0:
        rep.add(FAIL, "B5", f"{label}: test score is exactly 100 -- re-run it")
    if final in {0.0, 100.0}:
        rep.add(FAIL, "B5", f"{label}: overall score is exactly {final:g} -- re-run it")
    elif final is not None and final < 0:
        rep.add(WARN, "B5", f"{label}: overall score is negative ({final}) -- re-run it")


def rubric_saturation_quota(run_count: int) -> int:
    """Return the B6 rubric-100 allowance: 0 for 1-3, 1 for 4-7, 2 for 8+."""
    # Small samples cannot defend a perfect judge score; larger pass@N samples
    # retain a bounded allowance while still surfacing every perfect result.
    if run_count < 4:
        return 0
    if run_count < 8:
        return 1
    return 2


def check_saturation(arm: Path, runs: list[tuple[int, Path]], rep: BundleReport) -> None:
    """B6: Rubric-100 runs stay within the sample-size quota.

    Perfect judge scores are easy to produce accidentally and carry little
    discrimination in a small sample. Earlier over-quota runs fail while the
    final allowed runs warn, preserving the legacy rerun ladder per arm.
    """
    rep.ran("B6")
    saturated = []
    for _index, run in runs:
        report = load_json(run / "report.json")
        if isinstance(report, dict) and fnum(report.get("rubric_weights_percentage")) == 100.0:
            saturated.append(run)
    quota = rubric_saturation_quota(len(runs))
    over_count = max(0, len(saturated) - quota)
    for position, run in enumerate(saturated):
        if position < over_count:
            rep.add(FAIL, "B6", f"{run_label(run)}: rubric is exactly 100; quota {quota} across {len(runs)} runs, {len(saturated)} hit 100 -- re-run it")
        else:
            rep.add(WARN, "B6", f"{run_label(run)}: rubric is exactly 100; quota {quota} across {len(runs)} runs, {len(saturated)} hit 100 -- re-run it")


def check_truncation(run: Path, rep: BundleReport) -> None:
    """B7: The judge saw a complete, untruncated trajectory.

    ``truncation_affected`` means the verdict was reached without all evidence,
    so either credit or penalty may be wrong. The only valid repair is re-judging
    the full trajectory; deleting the marker or editing the score destroys proof.
    """
    rep.ran("B7")
    report = load_json(run / "report.json")
    rubric = report.get("rubric") if isinstance(report, dict) else None
    if not isinstance(rubric, list):
        return
    affected = [item.get("number") for item in rubric if isinstance(item, dict) and item.get("truncation_affected")]
    if affected:
        rep.add(FAIL, "B7", f"{run_label(run)}: truncation affected rubric items {affected} -- re-judge")


def check_judge_usage(run: Path, rep: BundleReport) -> None:
    """B8: Recorded judge usage proves that the judge consumed input.

    Exactly zero input across direct and cache token fields cannot produce a real
    verdict. ``judge_usage: {}`` is legitimate on the in-verifier RewardKit route
    when no bridge ledger is configured, so that shape skips instead of failing.
    """
    report = load_json(run / "report.json")
    usage = report.get("judge_usage") if isinstance(report, dict) else None
    if usage == {}:
        rep.skip("B8", f"{run_label(run)}: rewardkit judge usage is legitimately unavailable without a ledger")
        return
    rep.ran("B8")
    if not isinstance(usage, dict):
        rep.skip("B8", f"{run_label(run)}: no judge usage was recorded")
        return
    total = sum(
        value
        for key, value in usage.items()
        if key in JUDGE_INPUT_TOKEN_KEYS and isinstance(value, int) and not isinstance(value, bool)
    )
    if total == 0:
        rep.add(FAIL, "B8", f"{run_label(run)}: judge recorded zero input tokens -- re-judge")


def check_batched_judge(bundle: Path, run: Path, details: Any, rep: BundleReport) -> None:
    """B9: The judge ran batched with the ATIF trajectory attached.

    Batched mode sends all criteria once; individual mode resends the trajectory
    per criterion. The pinned ATIF path is what gives the judge the transcript.
    Both judge.toml and recorded reward details must preserve those settings.
    """
    rep.ran("B9")
    judge_toml = load_toml(bundle / "tests" / "judge.toml")
    source = judge_toml.get("judge") if isinstance(judge_toml, dict) else None
    component = components_by_name(details).get("judge")
    detail = component.get("detail") if isinstance(component, dict) else None
    recorded = detail.get("judge") if isinstance(detail, dict) else None
    for origin, value in (("judge.toml", source), ("reward-details", recorded)):
        if not isinstance(value, dict):
            rep.add(FAIL, "B9", f"{run_label(run)}: {origin} judge settings missing -- re-grade with batched ATIF judging")
            continue
        if value.get("mode") != "batched":
            rep.add(FAIL, "B9", f"{run_label(run)}: {origin} mode is {value.get('mode')!r} -- re-grade with batched ATIF judging")
        atif_key = "atif-trajectory" if origin == "judge.toml" else "atif_trajectory"
        if value.get(atif_key) != "/logs/agent/trajectory.json":
            rep.add(FAIL, "B9", f"{run_label(run)}: {origin} has no canonical ATIF trajectory -- re-grade with batched ATIF judging")


def check_arm_model(arm: Path, runs: list[tuple[int, Path]], rep: BundleReport) -> None:
    """B10: The arm model is allowlisted and matches every model field.

    The only Claude arm allowed is exactly claude-opus-5; claude-opus-5-5 fails.
    Arm name, pass summary, report and usage model_name must agree so results are
    not attributed to a different model during packaging.
    """
    rep.ran("B10")
    if arm.name not in ALLOWED_MODELS:
        rep.add(FAIL, "B10", f"{arm.name}: arm model is not allowlisted -- re-run with claude-opus-5 or drop the arm")
    summary = load_json(arm / "pass_summary.json")
    if not isinstance(summary, dict) or summary.get("model") != arm.name:
        rep.add(FAIL, "B10", f"{arm.name}: pass_summary model does not match arm -- re-run with claude-opus-5 or drop the arm")
    for _index, run in runs:
        report = load_json(run / "report.json")
        if not isinstance(report, dict) or report.get("model") != arm.name:
            rep.add(FAIL, "B10", f"{run_label(run)}: report model does not match arm -- re-run with claude-opus-5 or drop the arm")
        usage = load_json(run / "trajectory_usage.json")
        if isinstance(usage, list):
            for item in usage:
                if not isinstance(item, dict) or item.get("model_name") != arm.name:
                    rep.add(FAIL, "B10", f"{run_label(run)}: usage model_name does not match arm -- re-run with claude-opus-5 or drop the arm")


def check_ordering(arm: Path, runs: list[tuple[int, Path]], rep: BundleReport) -> None:
    """E1: Runs are not laid out strictly best-score-first.

    A descending sequence of at least three distinct scores reads as selective
    ordering and needs an explanation. Two runs are descending by chance half
    the time, and chronological order is deliberately not treated as a rule.
    """
    rep.ran("E1")
    if len(runs) < 3:
        return
    scores: list[float] = []
    for _index, run in runs:
        report = load_json(run / "report.json")
        score = fnum(report.get("final_reward")) if isinstance(report, dict) else None
        if score is not None:
            scores.append(score)
    if len(scores) == len(runs) and scores == sorted(scores, reverse=True) and scores[0] != scores[-1]:
        rep.add(WARN, "E1", f"{arm.name}: runs are ordered best-score-first ({scores}) -- explain the ordering or re-package in run order")


def resolve_verifier_mode(bundle: Path) -> str | None:
    task = load_toml(bundle / "task.toml")
    if task is None:
        return None
    verifier = task.get("verifier")
    if not isinstance(verifier, dict):
        return "shared"
    declared = verifier.get("environment_mode")
    if isinstance(declared, str):
        return declared
    return "separate" if "environment" in verifier else "shared"


def check_verifier_mode(bundle: Path, run: Path, rep: BundleReport) -> None:
    """E3: The recorded verifier mode agrees with the shipped task.toml.

    A disagreement proves task configuration changed after grading, so the score
    describes another execution environment. Historical absence is not drift
    and remains unflagged rather than guessed.
    """
    rep.ran("E3")
    expected = resolve_verifier_mode(bundle)
    result = load_json(run / "result.json")
    actual = result.get("verifier_environment_mode") if isinstance(result, dict) else None
    if actual is not None and expected is not None and actual != expected:
        rep.add(FAIL, "E3", f"{run_label(run)}: verifier mode {actual!r}, task.toml says {expected!r} -- re-grade after restoring the shipped task configuration")


def check_trajectory_size(run: Path, min_bytes: int, rep: BundleReport) -> None:
    """E4: The trajectory reaches the configured evidence-size floor.

    Very small trajectories often mean the agent barely ran and the judge had
    little evidence. A short successful run is possible, so the configurable
    50,000-byte default is advisory and only warns.
    """
    rep.ran("E4")
    trajectory = run / "agent" / "trajectory.json"
    if trajectory.is_file() and trajectory.stat().st_size < min_bytes:
        rep.add(
            WARN,
            "E4",
            f"{run_label(run)}: trajectory is {trajectory.stat().st_size:,} bytes, below {min_bytes:,} -- confirm the short run is real or re-run it",
        )


def check_manifest(run: Path, rep: BundleReport) -> None:
    """E5: Artifact collection has a manifest and no failed entry.

    The manifest distinguishes an attempted empty capture from one never made.
    Status ``empty`` is normal for /logs/artifacts; ``failed`` loses requested
    evidence and ``skipped`` needs a human explanation.
    """
    rep.ran("E5")
    path = run / "artifacts" / "manifest.json"
    if not path.is_file():
        rep.add(WARN, "E5", f"{run_label(run)}: artifacts/manifest.json is absent -- re-collect artifacts and re-package")
        return
    entries = load_json(path)
    if not isinstance(entries, list):
        rep.add(WARN, "E5", f"{run_label(run)}: artifacts manifest is not an array -- re-collect artifacts and re-package")
        return
    for item in entries:
        if not isinstance(item, dict):
            continue
        if item.get("status") == "failed":
            rep.add(FAIL, "E5", f"{run_label(run)}: artifact {item.get('source')!r} failed to collect -- re-collect artifacts and re-package")
        elif item.get("status") == "skipped":
            rep.add(WARN, "E5", f"{run_label(run)}: artifact {item.get('source')!r} was skipped -- resolve the collision and re-package")


def report_arm_scores(arm: Path, runs: list[tuple[int, Path]], rep: BundleReport) -> None:
    """F1/F2: Report each arm's score spread and identify a very low ceiling.

    F1 is operator context, not a defect. F2 reports a best score below 10 as a
    task-discrimination observation; it never blocks because broken-run checks
    must be interpreted before judging task quality.
    """
    values: list[float] = []
    for _index, run in runs:
        report = load_json(run / "report.json")
        value = fnum(report.get("final_reward")) if isinstance(report, dict) else None
        if value is not None:
            values.append(value)
    rep.ran("F1", "F2")
    if not values:
        return
    rep.add(
        INFO,
        "F1",
        f"{arm.name}: {len(values)} run(s), mean {round(sum(values) / len(values), 2)}, range {min(values):g} to {max(values):g}",
    )
    if max(values) < 10.0:
        rep.add(INFO, "F2", f"{arm.name}: best run scored {max(values):g}/100")


def rubric_verdicts(report: Any) -> dict[str, Any]:
    if not isinstance(report, dict) or not isinstance(report.get("rubric"), list):
        return {}
    return {
        str(item.get("number")): item.get("passed")
        for item in report["rubric"]
        if isinstance(item, dict)
    }


def check_raw_match(run: Path, raw_index: dict[str, Path], rep: BundleReport) -> None:
    """G1: The packaged run matches the raw graded run with the same result id.

    Self-consistent delivery files can still be changed by packaging. This
    cross-source check compares report scores, judge, verdicts and raw reward
    evidence. Without --raw or a matching id it skips rather than claiming pass.
    """
    result = load_json(run / "result.json")
    trial_id = result.get("id") if isinstance(result, dict) else None
    if not isinstance(trial_id, str):
        rep.skip("G1", f"{run_label(run)}: result.json has no trial id")
        return
    raw_run = raw_index.get(trial_id)
    if raw_run is None:
        rep.skip("G1", f"{run_label(run)}: no raw graded run matches id {trial_id}")
        return
    rep.ran("G1")
    packaged_report = load_json(run / "report.json")
    raw_report = load_json(raw_run / "report.json")
    for field_name in (
        "test_weights_percentage",
        "rubric_weights_percentage",
        "final_reward",
        "judge_model",
    ):
        packaged = packaged_report.get(field_name) if isinstance(packaged_report, dict) else None
        source = raw_report.get(field_name) if isinstance(raw_report, dict) else None
        if packaged != source:
            rep.add(FAIL, "G1", f"{run_label(run)}: packaged {field_name} {packaged!r}, raw {source!r} -- re-package from the raw graded run")
    if rubric_verdicts(packaged_report) != rubric_verdicts(raw_report):
        rep.add(FAIL, "G1", f"{run_label(run)}: packaged rubric verdicts differ from raw -- re-package from the raw graded run")
    for relative, field_name in (
        ("verifier/reward_raw.json", "reward"),
        ("verifier/reward-details.json", "score"),
    ):
        packaged = load_json(run / relative)
        source = load_json(raw_run / relative)
        if field_name == "score":
            packaged_value = packaged.get("reward", {}).get("score") if isinstance(packaged, dict) else None
            source_value = source.get("reward", {}).get("score") if isinstance(source, dict) else None
        else:
            packaged_value = packaged.get(field_name) if isinstance(packaged, dict) else None
            source_value = source.get(field_name) if isinstance(source, dict) else None
        if packaged_value != source_value:
            rep.add(FAIL, "G1", f"{run_label(run)}: packaged {relative} differs from raw -- re-package from the raw graded run")


def iter_payload_files(bundle: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(bundle.rglob("*")):
        relative = path.relative_to(bundle)
        if any(part in MASK_SKIP_NAMES for part in relative.parts):
            continue
        if path.suffix in MASK_SKIP_SUFFIXES:
            continue
        if path.is_file():
            files.append(path)
    return files


def build_variant_needles(slug: str) -> list[tuple[str, bytes]]:
    variants = [
        ("slug", slug),
        ("underscored", slug.replace("-", "_")),
        ("title-case", slug.replace("-", " ").title()),
        ("spaced", slug.replace("-", " ")),
        ("truncated", slug[:TRIAL_NAME_LIMIT]),
    ]
    result: list[tuple[str, bytes]] = []
    for label, value in variants:
        encoded = value.encode("utf-8")
        if value and encoded not in {existing for _name, existing in result}:
            result.append((label, encoded))
    return result


def is_run_metadata(bundle: Path, path: Path) -> bool:
    parts = path.relative_to(bundle).parts
    return (
        len(parts) == 4
        and parts[0] == "trajectories"
        and RUN_DIR_RE.fullmatch(parts[2]) is not None
        and parts[3] in RUN_METADATA_FILES
    )


def check_masking(bundle: Path, runs: list[tuple[int, Path]], rep: BundleReport, mask: bool, slug: str | None) -> None:
    """M1-M4: The final delivery is consistently masked and leaks no source identity.

    M1 requires a canonical lowercase UUIDv5. M2 binds task fields and Harbor's
    ``identifier[:32]__suffix`` trial names to it. M3 byte-scans every payload
    file for macOS home paths, and run config/result/usage files for Linux home
    paths as well. M4 uses --slug or the internal mapping manifest to
    find dashed, underscored, spaced, title-case and truncated slug variants.
    --no-mask skips the whole group for a deliberate pre-mask review.
    """
    if not mask:
        for check_id in ("M1", "M2", "M3", "M4"):
            rep.skip(check_id, "pre-masking bundle")
        return
    rep.ran("M1", "M2", "M3")
    identifier = bundle.name
    if not CANONICAL_UUID_RE.fullmatch(identifier):
        rep.add(FAIL, "M1", f"directory {identifier!r} is not a canonical lowercase UUID -- re-mask")
    else:
        try:
            version = uuid.UUID(identifier).version
        except ValueError:
            version = None
        if version != 5:
            rep.add(FAIL, "M1", f"directory UUID version is {version}, expected 5 -- re-mask")
    task = load_toml(bundle / "task.toml")
    task_name = (task.get("task") or {}).get("name") if isinstance(task, dict) else None
    if not isinstance(task_name, str) or task_name.rsplit("/", 1)[-1] != identifier:
        rep.add(FAIL, "M2", f"task.toml name {task_name!r} does not end in {identifier} -- re-mask")
    trial_pattern = re.compile(re.escape(identifier[:TRIAL_NAME_LIMIT]) + TRIAL_SUFFIX_RE)
    for _index, run in runs:
        result = load_json(run / "result.json")
        config = load_json(run / "config.json")
        usage = load_json(run / "trajectory_usage.json")
        result_task = result.get("task_name") if isinstance(result, dict) else None
        result_trial = result.get("trial_name") if isinstance(result, dict) else None
        config_trial = config.get("trial_name") if isinstance(config, dict) else None
        if not isinstance(result_task, str) or result_task.rsplit("/", 1)[-1] != identifier:
            rep.add(FAIL, "M2", f"{run_label(run)}: result task_name does not match directory -- re-mask")
        if not isinstance(result_trial, str) or not trial_pattern.fullmatch(result_trial):
            rep.add(FAIL, "M2", f"{run_label(run)}: trial_name {result_trial!r} is not masked Harbor form -- re-mask")
        if config_trial != result_trial:
            rep.add(FAIL, "M2", f"{run_label(run)}: config and result trial_name disagree -- re-mask")
        if isinstance(usage, list):
            for item in usage:
                if not isinstance(item, dict) or item.get("task_id") != identifier:
                    rep.add(FAIL, "M2", f"{run_label(run)}: trajectory_usage task_id differs -- re-mask")
    for path in iter_payload_files(bundle):
        try:
            raw = path.read_bytes()
        except OSError as error:
            rep.add(FAIL, "M3", f"could not read {path.relative_to(bundle)} as bytes: {error} -- re-mask")
            continue
        matches = list(HOST_PATH_RE.finditer(raw))
        if is_run_metadata(bundle, path):
            matches.extend(LINUX_HOME_PATH_RE.finditer(raw))
        if matches:
            sample = matches[0].group(0).decode("utf-8", errors="replace")
            rep.add(
                FAIL,
                "M3",
                f"{path.relative_to(bundle)}: {len(matches)} host path hit(s), first {sample!r} -- re-mask",
            )
    if slug is None:
        rep.skip("M4", "no --slug or --manifest mapping supplied")
        return
    rep.ran("M4")
    if not slug:
        rep.add(FAIL, "M4", f"{identifier}: no slug mapping exists in the supplied manifest -- re-mask")
        return
    needles = build_variant_needles(slug)
    for path in iter_payload_files(bundle):
        try:
            raw = path.read_bytes()
        except OSError as error:
            rep.add(FAIL, "M4", f"could not scan {path.relative_to(bundle)}: {error} -- re-mask")
            continue
        for label, needle in needles:
            count = raw.count(needle)
            if count:
                rep.add(FAIL, "M4", f"{path.relative_to(bundle)}: {label} {needle.decode()!r} x{count} -- re-mask")
    for path in sorted(bundle.rglob("*")):
        relative = path.relative_to(bundle).as_posix().encode("utf-8")
        for label, needle in needles:
            if needle in relative:
                rep.add(FAIL, "M4", f"path {relative.decode()}: {label} {needle.decode()!r} -- re-mask")


def check_bundle(
    bundle: Path,
    min_bytes: int = 50_000,
    raw_index: dict[str, Path] | None = None,
    mask: bool = True,
    slug: str | None = None,
) -> BundleReport:
    """A/R/B/C/E/U/F/G/M: Run the complete catalogue against one bundle.

    Bundle, arm and run checks execute in dependency order. Synthesized reward
    details explicitly skip criteria-dependent checks, and missing --raw or
    masking inputs remain visible as SKIPPED rather than becoming silent passes.
    """
    rep = BundleReport(path=bundle)
    if raw_index is None:
        rep.skip("G1", "no --raw directory given")
    check_bundle_tree(bundle, rep)
    check_lfs(bundle, rep)
    check_placeholders(bundle, rep)
    check_leaks(bundle, rep)
    check_authors(bundle, rep)
    arms = discover_arms(bundle)
    if not arms:
        rep.shape = "no model arms"
        rep.add(FAIL, "C0", "trajectories/ contains no model arm directories -- re-package")
        check_masking(bundle, [], rep, mask, slug)
        return rep
    check_judges(bundle, arms, rep)
    all_runs: list[tuple[int, Path]] = []
    shape: list[str] = []
    for arm in arms:
        runs, capitalized, unknown = discover_runs(arm)
        all_runs.extend(runs)
        shape.append(f"{arm.name}={len(runs)}")
        check_run_naming(arm, runs, capitalized, unknown, rep)
        check_pass_summary(arm, runs, rep)
        check_unique_trials(arm, runs, rep)
        check_ordering(arm, runs, rep)
        check_saturation(arm, runs, rep)
        check_arm_model(arm, runs, rep)
        report_arm_scores(arm, runs, rep)
        for index, run in runs:
            check_run_contents(run, rep)
            check_json_orders(arm, run, rep)
            check_item_orders(run, rep)
            check_score_projection(run, rep)
            check_run_indices(index, run, rep)
            check_rubric_mapping(bundle, run, rep)
            details = load_json(run / "verifier" / "reward-details.json")
            synthesized_detail = detail_is_synthesized(details)
            if synthesized_detail:
                for check_id in ("A5", "A7", "A8", "R2", "R3", "R4", "R5", "B3", "B9"):
                    rep.skip(check_id, f"{run_label(run)}: reward-details is synthesized without criteria")
                check_reward_chain(bundle, run, details, rep)
            else:
                check_test_alignment(bundle, run, details, rep)
                check_recomputed_scores(run, details, rep)
                check_rubric_verdicts(bundle, run, details, rep)
                check_reward_chain(bundle, run, details, rep)
                check_judge_criteria(bundle, run, details, rep)
                check_ctrf(run, details, rep)
                check_judge_evidence(run, details, rep)
                check_batched_judge(bundle, run, details, rep)
            check_customer_reward(run, rep)
            check_pinned_judge(bundle, run, details, rep)
            check_infrastructure(run, rep)
            check_degenerate(run, rep)
            check_truncation(run, rep)
            check_judge_usage(run, rep)
            check_verifier_mode(bundle, run, rep)
            check_trajectory_size(run, min_bytes, rep)
            check_manifest(run, rep)
            if raw_index is not None:
                check_raw_match(run, raw_index, rep)
    check_masking(bundle, all_runs, rep, mask, slug)
    rep.shape = f"{len(arms)} arm(s): " + ", ".join(shape)
    return rep


def load_manifest(path: Path) -> dict[str, str]:
    value = load_json(path)
    if not isinstance(value, dict) or not isinstance(value.get("mappings"), list):
        raise ManifestError(path)
    mappings: dict[str, str] = {}
    for entry in value["mappings"]:
        if not isinstance(entry, dict):
            continue
        identifier = entry.get("identifier")
        slug = entry.get("slug")
        if isinstance(identifier, str) and isinstance(slug, str):
            mappings[identifier] = slug
    return mappings


def print_report(rep: BundleReport, quiet: bool) -> None:
    print(f"\n{rep.path.name}")
    print("-" * max(60, len(rep.path.name)))
    if rep.shape:
        print(f"shape: {rep.shape}")
    levels = (FAIL, WARN) if quiet else (FAIL, WARN, SKIP, INFO)
    for level in levels:
        for finding in rep.of(level):
            print(f"  {finding}")
    not_run = rep.not_run()
    if not_run:
        print(f"  NOT RUN: {len(not_run)} check(s): {', '.join(not_run)}")
        print("           these are not passes; nothing about them was verified")
    counts = " ".join(f"{len(rep.of(level))} {level.lower()}" for level in (FAIL, WARN, INFO, SKIP))
    print(f"  SUMMARY: {counts}")


def print_status_sheet(rep: BundleReport) -> None:
    print(f"\n{rep.path.name} -- status sheet")
    print("-" * max(60, len(rep.path.name) + 16))
    for check_id, status, statement in rep.status_sheet():
        print(f"  {status:8} {check_id:4} {statement}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate current-format graded delivery bundles without modifying them.",
        epilog="Masking checks run by default; use --no-mask when reviewing a deliberate pre-mask bundle.",
    )
    parser.add_argument("target", help="bundle or directory containing bundles")
    parser.add_argument("--strict", action="store_true", help="treat WARN as blocking")
    parser.add_argument("--json", action="store_true", help="emit JSON")
    parser.add_argument("--quiet", action="store_true", help="suppress INFO and SKIP in text")
    parser.add_argument("--sheet", action="store_true", help="print every check status")
    parser.add_argument("--raw", metavar="DIR", help="raw Output root for G1")
    parser.add_argument(
        "--min-trajectory-bytes",
        type=int,
        default=50_000,
        help="advisory trajectory-size floor for E4 (default: 50000)",
    )
    parser.add_argument("--no-mask", action="store_true", help="skip masking checks")
    identity = parser.add_mutually_exclusive_group()
    identity.add_argument("--slug", help="original slug for M4")
    identity.add_argument("--manifest", metavar="FILE", help="mask_batch mapping manifest for M4")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.target).expanduser().resolve()
    if not root.is_dir():
        print(f"usage error: {root} is not a directory", file=sys.stderr)
        return 2
    bundles = discover_bundles(root)
    if not bundles:
        print(f"nothing to validate: no task.toml found under {root}", file=sys.stderr)
        return 2
    raw_index: dict[str, Path] | None = None
    if args.raw:
        raw_root = Path(args.raw).expanduser().resolve()
        if not raw_root.is_dir():
            print(f"usage error: raw root {raw_root} is not a directory", file=sys.stderr)
            return 2
        raw_index = build_raw_index(raw_root)
    manifest: dict[str, str] | None = None
    if args.manifest:
        try:
            manifest = load_manifest(Path(args.manifest).expanduser().resolve())
        except ManifestError as error:
            print(f"usage error: {error}", file=sys.stderr)
            return 2
    reports = []
    for bundle in bundles:
        slug = args.slug
        if manifest is not None:
            slug = manifest.get(bundle.name, "")
        reports.append(
            check_bundle(
                bundle,
                min_bytes=args.min_trajectory_bytes,
                raw_index=raw_index,
                mask=not args.no_mask,
                slug=slug,
            )
        )
    if args.json:
        payload = [
            {
                "bundle": str(report.path),
                "shape": report.shape,
                "blocking": report.blocking(args.strict),
                "findings": [
                    {"level": finding.level, "check": finding.check, "message": finding.message}
                    for finding in report.findings
                ],
                "status": {
                    check_id: status for check_id, status, _statement in report.status_sheet()
                },
                "not_run": report.not_run(),
            }
            for report in reports
        ]
        print(json.dumps(payload, indent=2))
    else:
        print(f"output_qc: {len(reports)} bundle(s) under {root}")
        print("=" * 72)
        for report in reports:
            print_report(report, args.quiet)
            if args.sheet:
                print_status_sheet(report)
        print("\n" + "=" * 72)
        blocked = [report for report in reports if report.blocking(args.strict)]
        total_fail = sum(len(report.of(FAIL)) for report in reports)
        total_warn = sum(len(report.of(WARN)) for report in reports)
        print(
            f"TOTAL: {len(reports)} bundle(s), {total_fail} fail, {total_warn} warn, "
            f"{len(blocked)} bundle(s) blocked"
        )
        print("VERDICT:", "FAIL" if blocked else ("PASS" if not total_warn else "PASS - with warnings"))
    return 1 if any(report.blocking(args.strict) for report in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
