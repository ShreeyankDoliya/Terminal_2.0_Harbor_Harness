#!/usr/bin/env python3
"""Output QC: deterministic checks on a GRADED task bundle (input + trajectories).

WHAT THIS IS FOR
----------------
Input_Bundle_QC/ already covers the authored half of a task -- structure,
instruction prose, tests, rubric. Nothing covered the GRADED half: the
trajectories, the judge output, and the score bookkeeping that is derived from
them. That is the gap this fills.

Every check below exists because the failure it detects actually occurred in a
shipped bundle. None of them are hypothetical. The "seen in the wild" note on
each check names the real defect.

SEVERITY MODEL
--------------
The point of this gate is to be comprehensive without being restrictive, so a
finding is not automatically a blocker:

    FAIL   Objective and provable, no judgement involved. Blocks the ship.
    WARN   A real finding that may have a legitimate reason. Needs a human
           sentence of explanation, but does NOT block.
    INFO   Context for the reviewer. Never blocks, never needs explaining.
    SKIP   Not applicable to this bundle's shape, stated out loud so nobody
           mistakes an unchecked thing for a checked-and-passed thing.

Promotion rule for whoever maintains this: a check only earns FAIL status once
it is green across the whole cohort. Ship a gate that red-lights most bundles
and people will route around it. Until then, leave it at WARN.

SHAPE INDEPENDENCE
------------------
Bundles vary and the gate must not fight that. Three things are never assumed:

    Bundle directory name   Never validated. UUID-named or task-named, both fine.
                            A bundle is any directory containing task.toml.
    Number of runs          Discovered. Works at 1 run or 8. Only requires that
                            run numbering is contiguous starting at 1.
    Number of model arms    Discovered. Works at 1 arm or 5.

Checks that are meaningless at a given shape report SKIP with the reason, never
a silent pass. This matters most for A6 and B2: a single-arm bundle genuinely
cannot be checked for a cross-arm judge mismatch, and that mismatch was the most
consequential defect ever found in this cohort.

WHAT THIS DELIBERATELY DOES NOT DO
----------------------------------
No task_checksum / directory-hash check. Such a check compares the shipped input
tree against a digest recorded at grading time, so it fires on every legitimate
post-grading correction -- fixing a typo in a README would "fail" QC. It punishes
correct work and teaches people to ignore the gate.

This script NEVER modifies a bundle. It only reports.

WHAT A SCRIPT CANNOT CHECK
--------------------------
Keep a human on these; they are invisible to every check below:
  - Are the rubric justifications real reasoning, or plausible-sounding filler?
    ("Judge hung" was caught by string match. A fluent empty justification is not.)
  - Does solution/TRUTH.md actually solve the task?
  - Does the rubric measure what instruction.md asks for?
  - Is the task discriminating, or is every model scoring ~3/100?
  - Semantic provenance leaks. A paraphrase will not match a regex.

USAGE
-----
    output_qc.py <bundle-or-parent-dir>     # one bundle, or every bundle beneath
    output_qc.py <dir> --json               # machine-readable findings
    output_qc.py <dir> --strict             # WARN also blocks (for CI later)
    output_qc.py <dir> --quiet              # findings only, suppress INFO/SKIP

EXIT CODES
    0  no blocking findings
    1  at least one blocking finding
    2  usage error, or nothing found to validate
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# --------------------------------------------------------------------------
# Canonical shapes.
#
# These come from the packaging step that generates these files, cross-checked
# against delivered bundles -- not from a written spec.
# --------------------------------------------------------------------------

# Files every run directory must carry. artifacts/ is a directory whose contents
# are task-specific, so it is checked for existence only -- never for content.
RUN_REQUIRED_FILES = (
    "config.json",
    "report.json",
    "result.json",
    "agent/trajectory.json",
    "verifier/ctrf.json",
    "verifier/reward.json",
    "verifier/score.json",
    "verifier/test-stdout.txt",
)
RUN_REQUIRED_DIRS = ("agent", "artifacts", "verifier")

# Intermediates the publish step exists to strip. Any of these inside a shipped
# run means internal material escaped into the delivery.
LEAK_FILES = (
    "judge_response.txt",
    "reward_raw.json",
    "reward_raw.txt",
    "reward.txt",
    "lock.json",
    "claude-code.txt",
    "job.log",
    "wrapper.log",
    "finalize.log",
    "trial.log",
    "trajectory_usage.sent.json",
    "instruction.md",
    "metrics.json",
)
# Directories that must not appear at a run root or inside agent/.
# NOTE: 'logs' is deliberately NOT checked inside artifacts/ -- an empty
# artifacts/logs/ is documented harness output, not a leak.
LEAK_DIRS = ("sessions", "setup", "logs", "__pycache__", "report")

JUNK_FILE_SUFFIXES = (".pyc", ".pyo", ".swp", ".swo")
JUNK_FILE_NAMES = (".DS_Store",)
JUNK_DIR_NAMES = ("__pycache__", ".pytest_cache", ".ipynb_checkpoints")

# Required key ORDER, not merely key presence. Order is checked because these
# files are machine-generated; a hand edit that reorders keys is a reliable
# signal the file was written by something other than the harness.
REPORT_KEY_ORDER = (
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
SCORE_KEY_ORDER = (
    "model",
    "run_index",
    "rubric",
    "rubric_weights_percentage",
    "test_weights_percentage",
    "final_reward",
    "judge_model",
)
SUMMARY_KEY_ORDER = (
    "model",
    "runs",
    "average_combined_score",
    "average_test_weights_percentage",
    "average_rubric_weights_percentage",
    "per_run",
)
PER_RUN_KEY_ORDER = (
    "run_index",
    "include_multimodal",
    "test_weights_percentage",
    "rubric_weights_percentage",
    "combined_score",
)
RUBRIC_ITEM_KEY_ORDER = (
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

# Bundle-root files carried by every bundle in the cohort.
BUNDLE_REQUIRED = (
    "README.md",
    "instruction.md",
    "task.toml",
    "environment/Dockerfile",
    "solution/TRUTH.md",
    "solution/solve.sh",
    "tests/rubric.json",
    "tests/test.sh",
    "tests/test_output.py",
    "tests/test_weights.json",
)

RUN_DIR_RE = re.compile(r"^run_(\d+)$")
BAD_RUN_DIR_RE = re.compile(r"^Run[\s_]*(\d+)$", re.IGNORECASE)

PLACEHOLDER_RE = re.compile(r"\b(TODO|FIXME|XXX|HACK|lorem ipsum)\b", re.IGNORECASE)
PLACEHOLDER_SCAN_FILES = (
    "README.md",
    "instruction.md",
    "task.toml",
    "solution/TRUTH.md",
    "solution/solve.py",
    "solution/solve.sh",
    "tests/test_output.py",
    "tests/test.sh",
    "tests/rubric.json",
)

# Markers a dead judge leaves in judge_model, e.g. "gpt-5.6-sol (SKIPPED)".
DEAD_JUDGE_MODEL_MARKERS = ("SKIPPED", "(FAILED)", "(TIMEOUT)")

# Markers a dead judge leaves in EVERY rubric justification. These must be whole
# distinctive phrases: a bare "not evaluated" matches ordinary judge prose such
# as "which subsequent rules were not evaluated" and produced a false positive on
# a perfectly healthy run.
DEAD_JUDGE_JUSTIFICATIONS = (
    "Judge hung",
    "rubric not evaluated",
    "judge did not run",
)

# Scores are percentages. Exactly 0 or exactly 100 means the run carries no
# signal and the team's standing rule is to re-run it rather than ship it.
DEGENERATE_SCORES = (0.0, 100.0)

# The judge the cohort is standardised on. Scores from different judges are not
# comparable, and normalising to this one is already established practice in the
# repo -- an earlier commit re-judged a whole arm to reach it. Verified green
# across all 400 runs of the current cohort before being made a blocker.
REQUIRED_JUDGE = "gpt-5.6-sol"

# pass_summary values are written with round(x, 2), so anything beyond half a
# unit in the last decimal place is a real disagreement rather than float noise.
TOL = 0.011

FAIL, WARN, INFO, SKIP = "FAIL", "WARN", "INFO", "SKIP"


@dataclass
class CheckSpec:
    """One row of the catalogue: what a check asserts when it passes.

    The statement is phrased positively and in the present tense, so the status
    sheet reads as a list of things that are TRUE about the bundle rather than a
    list of rule names nobody can evaluate.
    """

    check: str
    scope: str
    statement: str


CATALOG: tuple[CheckSpec, ...] = (
    CheckSpec("A1", "arm", "pass_summary.json equals the aggregate of its own report.json files"),
    CheckSpec("A2", "run", "score.json agrees with report.json"),
    CheckSpec("A3", "run", "run_index matches the directory number"),
    CheckSpec("A4", "run", "graded rubric matches tests/rubric.json field for field"),
    CheckSpec("A5", "run", "weighted tests and executed tests are the same set"),
    CheckSpec("A6", "arm", "every run in the arm is a distinct trial"),
    CheckSpec("A7", "run", "every score recomputes from its own rubric and test results"),
    CheckSpec("A8", "bundle", "each rubric criterion's score sign matches is_positive"),
    CheckSpec("A9", "bundle", "declared difficulty matches the band the pooled score falls in"),
    CheckSpec("B1", "run", f"judge_model is recorded in both files and is {REQUIRED_JUDGE}"),
    CheckSpec("B2", "bundle", "one judge graded every run in every arm"),
    CheckSpec("B3", "run", "the judge actually evaluated the trajectory"),
    CheckSpec("B4", "run", "no run was zeroed by an infrastructure failure"),
    CheckSpec("B5", "run", "no score half is degenerate (0, or 100 on the test half)"),
    CheckSpec("B6", "arm", "rubric-100 runs are within the allowance for the sample size"),
    CheckSpec("B7", "run", "the judge saw a complete, untruncated trajectory"),
    CheckSpec("B8", "run", "the judge prompt actually carried the transcript"),
    CheckSpec("C0", "bundle", "every required bundle file is present and non-empty"),
    CheckSpec("C1", "arm", "run directories are contiguous run_1..run_N"),
    CheckSpec("C2", "run", "the run holds exactly the canonical file set, none empty"),
    CheckSpec("C3", "run", "no build intermediates leaked into the delivery"),
    CheckSpec("C4", "run", "no build junk shipped"),
    CheckSpec("C5", "run", "report.json and score.json use the harness key order"),
    CheckSpec("C6", "run", "rubric items carry the canonical fields in order"),
    CheckSpec("C7", "bundle", "no required file is zero bytes"),
    CheckSpec("C8", "bundle", "no Git-LFS pointer stub shipped in place of real content"),
    CheckSpec("C9", "bundle", "no authoring placeholder markers remain"),
    CheckSpec("D2", "bundle", "STRUCTURE.md is not shipped"),
    CheckSpec("E1", "arm", "runs are not laid out best-score-first"),
    CheckSpec("E2", "bundle", "task.toml names an author with an identity and an email"),
    CheckSpec("E3", "arm", "the graded verifier mode still matches task.toml"),
    CheckSpec("E4", "run", "the trajectory is large enough to be real"),
    CheckSpec("E5", "run", "artifacts/manifest.json is present and nothing failed to collect"),
    CheckSpec("F1", "arm", "score mean and spread reported"),
    CheckSpec("F2", "bundle", "task discrimination reported"),
    CheckSpec("G1", "run", "the packaged run matches the raw graded run it came from"),
)

CATALOG_BY_ID = {spec.check: spec for spec in CATALOG}

PASS = "PASS"
NOT_RUN = "NOT_RUN"
SKIPPED = "SKIPPED"


@dataclass
class Finding:
    """One observation about one bundle.

    Attributes:
        level: FAIL, WARN, INFO or SKIP. Only FAIL blocks by default.
        check: Short stable identifier (A1, B3, ...) so findings can be
            grepped, counted and selectively promoted or demoted over time.
        message: What was observed, in concrete terms. Always names the actual
            value seen and the value expected, because a finding nobody can act
            on is worse than no finding.
    """

    level: str
    check: str
    message: str

    def __str__(self) -> str:
        return f"{self.level} [{self.check}] {self.message}"


@dataclass
class BundleReport:
    """All findings for a single bundle, plus the shape that was discovered.

    `shape` is recorded separately from the findings because it explains why
    certain checks reported SKIP -- a reviewer reading the output needs to know
    the bundle had one arm before they can interpret "cross-arm check skipped".
    """

    path: Path
    shape: str = ""
    findings: list[Finding] = field(default_factory=list)
    executed: set[str] = field(default_factory=set)
    skipped: dict[str, str] = field(default_factory=dict)

    def add(self, level: str, check: str, message: str) -> None:
        self.findings.append(Finding(level, check, message))
        self.executed.add(check)

    def ran(self, *checks: str) -> None:
        """Record that a check reached the point of actually comparing something.

        This is the difference between "nothing was wrong" and "nothing was
        looked at". A finding-driven report cannot tell those apart, and the
        distinction is not academic: a single-run bundle once reported one
        naming failure while discovery had silently dropped the run, so the
        score checks ran against an empty list and the bundle looked almost
        clean. Marking execution at the comparison site -- rather than at the
        call site -- is what makes an early return visible as NOT_RUN.
        """
        self.executed.update(checks)

    def skip(self, check: str, message: str) -> None:
        self.findings.append(Finding(SKIP, check, message))
        self.skipped[check] = message

    def status(self, check: str) -> str:
        """Resolve one catalogue row to a status for this bundle."""
        for level in (FAIL, WARN, INFO):
            if any(f.check == check and f.level == level for f in self.findings):
                return level
        if check in self.skipped:
            return SKIPPED
        if check in self.executed:
            return PASS
        return NOT_RUN

    def status_sheet(self) -> list[tuple[str, str, str]]:
        return [(s.check, self.status(s.check), s.statement) for s in CATALOG]

    def not_run(self) -> list[str]:
        return [s.check for s in CATALOG if self.status(s.check) == NOT_RUN]

    def of(self, level: str) -> list[Finding]:
        return [f for f in self.findings if f.level == level]

    def blocking(self, strict: bool) -> int:
        """Count findings that should stop the ship.

        Under --strict a WARN also blocks. That mode is meant for CI once the
        cohort is clean; it is not the default because a gate that blocks on
        every explainable finding stops being used.
        """
        n = len(self.of(FAIL))
        return n + len(self.of(WARN)) if strict else n


# --------------------------------------------------------------------------
# Loading helpers
# --------------------------------------------------------------------------


def load_json(path: Path) -> Any | None:
    """Read a JSON file, returning None if it is absent or unparseable.

    Returns None rather than raising so that a single corrupt file produces one
    targeted finding instead of a traceback that hides every other result.
    """
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def load_json_ordered_keys(path: Path) -> list[str] | None:
    """Return a JSON object's top-level keys in the order they appear on disk.

    Python dicts preserve insertion order and json.loads inserts in file order,
    so this is exact. Used by the key-order checks, which exist because these
    files are machine-generated: a reordered key set is evidence the file was
    rewritten by hand or by a non-harness tool.
    """
    obj = load_json(path)
    return list(obj.keys()) if isinstance(obj, dict) else None


def fnum(value: Any) -> float | None:
    """Coerce a JSON value to float, or None if it is not numeric.

    Used everywhere scores are compared, so that a null or a string in a numeric
    field surfaces as a comparison failure rather than crashing the run.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def close(a: float | None, b: float | None) -> bool:
    """True when two numbers agree within the 2-decimal rounding tolerance."""
    if a is None or b is None:
        return False
    return abs(a - b) <= TOL


# --------------------------------------------------------------------------
# Discovery -- the part that makes the gate shape-independent
# --------------------------------------------------------------------------


def discover_bundles(root: Path) -> list[Path]:
    """Find every bundle at or beneath `root`.

    A bundle is defined as any directory containing task.toml. The directory's
    NAME is never inspected, so UUID-named and task-named bundles are treated
    identically -- naming is a cataloguing decision, not a quality signal.

    Recursion stops as soon as a bundle is found, so a bundle that happens to
    contain nested fixtures is reported once rather than many times. Version
    control and backup directories are skipped outright.
    """
    if (root / "task.toml").is_file():
        return [root]
    found: list[Path] = []
    for path in sorted(root.rglob("task.toml")):
        bundle = path.parent
        if any(part in {".git", "_Backups", "node_modules"} for part in bundle.parts):
            continue
        if any(bundle.is_relative_to(seen) for seen in found):
            continue
        found.append(bundle)
    return found


def find_trajectories_dir(bundle: Path) -> Path | None:
    """Locate the graded half of the bundle.

    Accepts both `trajectories/` (current convention) and `trajectory/` (older
    publish layout) so the gate can be pointed at historical deliveries without
    reporting a false structural failure.
    """
    for name in ("trajectories", "trajectory"):
        candidate = bundle / name
        if candidate.is_dir():
            return candidate
    return None


def discover_arms(traj_dir: Path) -> list[Path]:
    """Return one directory per model arm, sorted by name.

    The arm COUNT is never constrained. A bundle graded on a single model is as
    valid as one graded on five; the only consequence is that cross-arm checks
    report SKIP instead of running.
    """
    return sorted(d for d in traj_dir.iterdir() if d.is_dir())


def discover_runs(arm: Path) -> tuple[list[tuple[int, Path]], list[Path]]:
    """Return (runs, capitalised-run directories) for one arm.

    Runs come back as (index, path) sorted by index. The run COUNT is never
    constrained -- a k=1 bundle is as valid as a pass@8 bundle.

    BOTH spellings are returned as runs. `Run 1` is the single-run deliverable
    convention and is legitimate; `Run 1..Run 8` is the raw harness layout that
    should have been reshaped. Whether the capitalised form is a defect depends
    on how many there are, which is a judgement for check_run_naming -- but
    either way the runs must be discovered, because a run this function drops is
    a run that NOTHING else inspects.

    That is not hypothetical: while these directories were being skipped, a
    single-run bundle reported one naming failure and silently ran zero score
    checks, which reads like a small problem and is actually no analysis at all.
    """
    runs: list[tuple[int, Path]] = []
    capitalised: list[Path] = []
    for entry in sorted(arm.iterdir()):
        if not entry.is_dir():
            continue
        if match := RUN_DIR_RE.match(entry.name):
            runs.append((int(match.group(1)), entry))
        elif match := BAD_RUN_DIR_RE.match(entry.name):
            capitalised.append(entry)
            if match.groups():
                runs.append((int(match.group(1)), entry))
    return sorted(runs), capitalised


# --------------------------------------------------------------------------
# Group C -- structural checks
# --------------------------------------------------------------------------


def check_bundle_files(bundle: Path, rep: BundleReport) -> None:
    """C0: the authored half of the bundle carries its required files.

    A light existence sweep only. Input_Bundle_QC owns the deep checks on these
    files; duplicating them here would mean two tools disagreeing over the same
    bundle, which is worse than one tool checking less.
    """
    rep.ran("C0", "C7")
    for rel in BUNDLE_REQUIRED:
        path = bundle / rel
        if not path.exists():
            rep.add(FAIL, "C0", f"missing required bundle file: {rel}")
        elif path.is_file() and path.stat().st_size == 0:
            rep.add(FAIL, "C7", f"required bundle file is empty: {rel}")


def check_lfs_pointers(bundle: Path, rep: BundleReport) -> None:
    """C8: no shipped file is a Git-LFS pointer stub instead of its content.

    A pointer is ~130 bytes of text standing in for the real file. It appears
    when a bundle is copied out of an LFS repository without the objects being
    fetched, and it is silent: the path exists, the tests run, and the task
    fails for reasons that look like a model failure rather than a missing
    input.

    Only files under environment/ and tests/ are scanned -- those are the ones
    the task actually reads. artifacts/ is deliberately excluded, since it is
    recorded output and must never be judged by content.
    """
    rep.ran("C8")
    for sub in ("environment", "tests"):
        root = bundle / sub
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.stat().st_size > 400:
                continue
            try:
                head = path.read_bytes()[:64]
            except OSError:
                continue
            if head.startswith(b"version https://git-lfs"):
                rep.add(
                    FAIL,
                    "C8",
                    f"{path.relative_to(bundle)} is a Git-LFS pointer stub, "
                    f"not the real file -- the task will read {path.stat().st_size} "
                    f"bytes of metadata instead of its data",
                )


def check_placeholder_markers(bundle: Path, rep: BundleReport) -> None:
    """C9: no authoring marker was left in a shipped file.

    A TODO or FIXME surviving into a delivered bundle means the file was handed
    over mid-edit, and whatever it marks is by definition unfinished.

    The pattern is deliberately narrow. An earlier draft also matched
    "placeholder" and "TBD", which found four hits in this cohort -- every one
    of them ordinary prose describing placeholder values inside the task's own
    data ("frame index column holds a dump-local placeholder"). Those are
    domain vocabulary, not leftovers, so only unambiguous editing markers are
    matched now.
    """
    rep.ran("C9")
    for rel in PLACEHOLDER_SCAN_FILES:
        path = bundle / rel
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line_no, line in enumerate(text.splitlines(), 1):
            if match := PLACEHOLDER_RE.search(line):
                rep.add(
                    WARN,
                    "C9",
                    f"{rel}:{line_no} contains the authoring marker "
                    f"'{match.group(0)}': {line.strip()[:80]}",
                )


def check_run_naming(
    arm: Path, runs: list[tuple[int, Path]], bad: list[Path], rep: BundleReport
) -> None:
    """C1: run directories are named run_1..run_N with no gaps.

    Two distinct defects are covered.

    Wrong casing across MULTIPLE runs (`Run 1`..`Run 8`) means the bundle never
    went through the reshape step and is still in raw harness layout. Seen in
    the wild: three bundles, 48 directories, all of which also turned out to
    carry the wrong score.json schema underneath -- the naming was the visible
    symptom of a skipped step.

    A SINGLE `Run 1` is not that. It is the single-run deliverable convention,
    which also nests under `trajectory/` rather than `trajectories/` and puts
    pass_summary.json one level above the model directory. That layout ships
    as-is and is accepted here.

    Non-contiguous numbering (run_1, run_2, run_4) means a run was dropped after
    the summary was written, so every average in pass_summary.json is computed
    over a set of runs that no longer exists.
    """
    label = f"{arm.parent.name}/{arm.name}"
    rep.ran("C1")
    if bad and len(runs) > 1:
        for entry in bad:
            rep.add(
                FAIL,
                "C1",
                f"{label}: run directory '{entry.name}' must be lowercase 'run_N' "
                f"(raw harness layout -- the reshape step was skipped)",
            )
    if not runs:
        rep.add(FAIL, "C1", f"{label}: contains no run directories")
        return
    indices = [i for i, _ in runs]
    expected = list(range(1, len(indices) + 1))
    if indices != expected:
        rep.add(
            FAIL,
            "C1",
            f"{label}: run numbering is not contiguous from 1 -- "
            f"found {indices}, expected {expected}",
        )


def check_run_contents(run: Path, rep: BundleReport) -> None:
    """C2: each run carries exactly the canonical file set.

    Missing files are FAIL: something the grader produced did not survive to the
    delivery, so the run cannot be independently re-verified.

    Extra files are WARN, not FAIL. Harness versions differ in what they emit --
    `verifier/trajectory_usage.json` is a real example of a harmless fifth file.
    Blocking on unknown-but-benign extras would make the gate hostile to future
    harness changes for no safety gain.
    """
    label = run_label(run)
    rep.ran("C2", "C7")
    for rel in RUN_REQUIRED_FILES:
        path = run / rel
        if not path.is_file():
            rep.add(FAIL, "C2", f"{label}: missing {rel}")
        elif path.stat().st_size == 0:
            rep.add(
                FAIL,
                "C7",
                f"{label}: {rel} exists but is empty -- a zero-byte file "
                f"passes an existence check while carrying no evidence",
            )
    for rel in RUN_REQUIRED_DIRS:
        if not (run / rel).is_dir():
            rep.add(FAIL, "C2", f"{label}: missing directory {rel}/")

    verifier = run / "verifier"
    if verifier.is_dir():
        allowed = {Path(p).name for p in RUN_REQUIRED_FILES if p.startswith("verifier/")}
        for entry in sorted(verifier.iterdir()):
            if entry.is_file() and entry.name not in allowed:
                rep.add(WARN, "C2", f"{label}: unexpected file verifier/{entry.name}")

    agent = run / "agent"
    if agent.is_dir():
        for entry in sorted(agent.iterdir()):
            if entry.is_file() and entry.name != "trajectory.json":
                rep.add(WARN, "C2", f"{label}: unexpected file agent/{entry.name}")


def check_leaks_and_junk(run: Path, rep: BundleReport) -> None:
    """C3/C4: no internal intermediates and no build junk inside a run.

    C3 covers files the publish step exists to strip -- judge_response.txt,
    lock.json, trial.log, agent/sessions/ and friends. Their presence means raw
    working material escaped into a delivery.

    C4 covers build junk. Seen in the wild: a compiled `.pyc` of test_output.py
    was tracked and shipped, which leaks the test implementation to anyone
    reading the bundle.

    artifacts/ is scanned for junk but NOT for leak directories, because an
    empty artifacts/logs/ is documented harness output rather than an escape.
    """
    label = run_label(run)
    rep.ran("C3", "C4")
    for path in run.rglob("*"):
        rel = path.relative_to(run)
        inside_artifacts = rel.parts and rel.parts[0] == "artifacts"

        if path.is_dir():
            if path.name in JUNK_DIR_NAMES:
                rep.add(FAIL, "C4", f"{label}: junk directory {rel}/")
            elif path.name in LEAK_DIRS and not inside_artifacts:
                rep.add(FAIL, "C3", f"{label}: leaked internal directory {rel}/")
            continue

        if path.name in JUNK_FILE_NAMES or path.suffix in JUNK_FILE_SUFFIXES:
            rep.add(FAIL, "C4", f"{label}: junk file {rel}")
        elif path.name in LEAK_FILES and not inside_artifacts:
            rep.add(FAIL, "C3", f"{label}: leaked internal file {rel}")


def check_key_order(run: Path, rep: BundleReport) -> None:
    """C5: machine-generated JSON still has its keys in harness order.

    report.json and verifier/score.json are written by the harness with a fixed
    key sequence. A different sequence means the file was regenerated by
    something else, which is exactly when silent field loss happens.

    Seen in the wild, twice, both from regeneration rather than corruption:
      - 48 score.json files carrying an entirely different schema (no
        test_weights_percentage, no final_reward, extra total/passed/failed).
      - 32 report.json files silently missing judge_model and judge_usage
        because the regenerating helper simply did not emit them.

    Missing trailing keys are reported as FAIL; a merely reordered prefix is
    reported as WARN, since order alone changes no value.
    """
    label = run_label(run)
    rep.ran("C5")
    for rel, expected in (
        ("report.json", REPORT_KEY_ORDER),
        ("verifier/score.json", SCORE_KEY_ORDER),
    ):
        path = run / rel
        if not path.is_file():
            continue
        keys = load_json_ordered_keys(path)
        if keys is None:
            rep.add(FAIL, "C5", f"{label}: {rel} does not parse as a JSON object")
            continue
        missing = [k for k in expected if k not in keys]
        if missing:
            rep.add(FAIL, "C5", f"{label}: {rel} missing key(s) {missing}")
        extra = [k for k in keys if k not in expected]
        if extra:
            rep.add(WARN, "C5", f"{label}: {rel} has unexpected key(s) {extra}")
        common = [k for k in keys if k in expected]
        if common != [k for k in expected if k in keys]:
            rep.add(
                FAIL,
                "C5",
                f"{label}: {rel} key order differs from harness order "
                f"(found {common}, expected {[k for k in expected if k in keys]})",
            )


def check_rubric_item_order(run: Path, rep: BundleReport) -> None:
    """C6: graded rubric items carry the canonical fields in the canonical order.

    Blocks. These items are machine-written by the judge in a fixed sequence, so
    a different sequence or an unexpected key means something other than the
    harness rewrote the file -- which is exactly the situation where fields get
    silently dropped or values get attached to the wrong criterion.

    `truncation_affected` is the one deliberate exemption. It is a real harness
    annotation, and the run it appears on is failed by B7 with an instruction to
    re-judge. Flagging it here as well would report one underlying problem twice
    and invite someone to "fix" it by deleting the evidence.
    """
    report = load_json(run / "report.json")
    if not isinstance(report, dict):
        return
    items = report.get("rubric")
    if not isinstance(items, list):
        return
    label = run_label(run)
    reported: set[str] = set()
    rep.ran("C6")
    for item in items:
        if not isinstance(item, dict):
            continue
        keys = [k for k in item if k != "truncation_affected"]
        for key in keys:
            if key not in RUBRIC_ITEM_KEY_ORDER and key not in reported:
                reported.add(key)
                rep.add(
                    FAIL,
                    "C6",
                    f"{label}: rubric items carry unexpected field '{key}'",
                )
        canonical = [k for k in keys if k in RUBRIC_ITEM_KEY_ORDER]
        expected = [k for k in RUBRIC_ITEM_KEY_ORDER if k in canonical]
        if canonical != expected and "__order__" not in reported:
            reported.add("__order__")
            rep.add(
                FAIL,
                "C6",
                f"{label}: rubric item fields are out of order -- got "
                f"{', '.join(canonical)}",
            )


# --------------------------------------------------------------------------
# Group A -- internal consistency
# --------------------------------------------------------------------------


def check_score_matches_report(run: Path, rep: BundleReport) -> None:
    """A2: verifier/score.json agrees with report.json.

    score.json is DERIVED from report.json. Nothing regenerates it on demand, so
    when someone edits or re-judges a run and updates only one of the two, the
    contradiction sits there permanently with no other check comparing them.

    Seen in the wild, twice:
      - 14 of 16 runs in one bundle where score.json was never regenerated.
      - An upstream re-judge that fixed report.json and left score.json holding
        the original hung-judge artifact: rubric 0.0, no judge_model, and twenty
        justifications all reading "Judge hung -- rubric not evaluated".

    This is the single highest-value check in the file.
    """
    label = run_label(run)
    report = load_json(run / "report.json")
    score = load_json(run / "verifier" / "score.json")
    if not isinstance(report, dict) or not isinstance(score, dict):
        return
    rep.ran("A2")
    for key in ("rubric_weights_percentage", "test_weights_percentage", "final_reward"):
        a, b = fnum(report.get(key)), fnum(score.get(key))
        if a is None or b is None:
            rep.add(FAIL, "A2", f"{label}: {key} missing or non-numeric in report/score")
        elif not close(a, b):
            rep.add(
                FAIL,
                "A2",
                f"{label}: {key} disagrees -- report.json {a}, score.json {b} "
                f"(score.json is derived from report.json and was not regenerated)",
            )
    for key in ("model", "run_index", "judge_model"):
        if key in report and key in score and report[key] != score[key]:
            rep.add(
                FAIL,
                "A2",
                f"{label}: {key} disagrees -- report.json {report[key]!r}, "
                f"score.json {score[key]!r}",
            )


def check_scores_recomputed(bundle: Path, run: Path, rep: BundleReport) -> None:
    """A7: every score in report.json recomputes from its own raw ingredients.

    This is the strongest check in the file. Everything else asks whether two
    files agree with each other; this asks whether the numbers are REAL.

    All three formulas are lifted from the harness itself
    (scripts/judge_trajectory.py, lines 690-763 and 833):

      test_weights_percentage
          = sum(weight of each PASSED test) / sum(all POSITIVE weights) * 100
          recomputed from the run's own pytest block

      rubric_weights_percentage
          = sum(score of each EARNED item) / sum(score of POSITIVE items) * 100
          where an item is earned when it is positive and passed, OR negative
          and NOT passed. Negative items encode "bad behaviour avoided": passed
          means the agent avoided it and no penalty applies; not-passed means it
          happened and the negative score is added. This is why a run can reach
          100.0 while containing -5 items.

      final_reward = round((test_pct + rubric_pct) / 2, 2)

    Verified against 400 runs before being promoted to FAIL: all three reproduce
    exactly, 400/400, so a mismatch here is a real defect and not a formula I
    guessed at.

    What it catches that nothing else can: a hand-edited or fabricated score. A
    stale score left behind after test_weights.json or rubric.json changed. A
    re-judge that updated the rubric verdicts but not the percentage. In every
    one of those cases the file is still internally well-formed and every
    file-to-file comparison still passes.
    """
    report = load_json(run / "report.json")
    if not isinstance(report, dict):
        return
    label = run_label(run)

    pytest_section = report.get("pytest")
    rep.ran("A7")
    if isinstance(pytest_section, dict) and isinstance(
        pytest_section.get("tests"), list
    ):
        tests = pytest_section["tests"]
        positive = sum(
            w for w in (fnum(t.get("weight")) or 0.0 for t in tests) if w > 0
        )
        if positive > 0:
            earned = sum(
                fnum(t.get("weight")) or 0.0 for t in tests if t.get("passed")
            )
            expected = round(earned / positive * 100.0, 2)
            actual = fnum(report.get("test_weights_percentage"))
            if actual is not None and not close(expected, actual):
                rep.add(
                    FAIL,
                    "A7",
                    f"{label}: test_weights_percentage is {actual} but its own "
                    f"pytest results compute to {expected} -- the score does not "
                    f"match the tests it claims to summarise",
                )

    rubric = report.get("rubric")
    if isinstance(rubric, list) and rubric:
        positive = sum(
            fnum(r.get("score")) or 0.0 for r in rubric if r.get("is_positive")
        )
        if positive > 0:
            earned = 0.0
            for item in rubric:
                is_pos = bool(item.get("is_positive"))
                passed = bool(item.get("passed"))
                if is_pos == passed:
                    # positive+passed earns the score; negative+not-passed
                    # applies the penalty. Both are the "is_pos == passed" case.
                    earned += fnum(item.get("score")) or 0.0
            expected = round(earned / positive * 100.0, 2)
            actual = fnum(report.get("rubric_weights_percentage"))
            if actual is not None and not close(expected, actual):
                rep.add(
                    FAIL,
                    "A7",
                    f"{label}: rubric_weights_percentage is {actual} but its own "
                    f"rubric verdicts compute to {expected} -- the score does not "
                    f"match the judgements it claims to summarise",
                )

    test_pct = fnum(report.get("test_weights_percentage"))
    rubric_pct = fnum(report.get("rubric_weights_percentage"))
    final = fnum(report.get("final_reward"))
    if test_pct is not None and rubric_pct is not None and final is not None:
        expected = round((test_pct + rubric_pct) / 2.0, 2)
        if not close(expected, final):
            rep.add(
                FAIL,
                "A7",
                f"{label}: final_reward is {final} but (test {test_pct} + rubric "
                f"{rubric_pct}) / 2 = {expected}",
            )


def check_run_index(index: int, run: Path, rep: BundleReport) -> None:
    """A3: the run_index recorded inside a run matches its directory number.

    When runs are reordered after grading, the embedded index goes stale. Seen
    in the wild: 12 of 16 runs in one bundle disagreed with their folder, and
    four separate directories all claimed to be run_index 1 -- so any tool
    joining on run_index would silently collapse them.

    That bundle turned out to have been sorted best-score-first rather than by
    start time, which is also flagged separately as E1.
    """
    label = run_label(run)
    rep.ran("A3")
    for rel in ("report.json", "verifier/score.json"):
        obj = load_json(run / rel)
        if not isinstance(obj, dict) or "run_index" not in obj:
            continue
        if obj["run_index"] != index:
            rep.add(
                FAIL,
                "A3",
                f"{label}: {rel} says run_index {obj['run_index']} but the "
                f"directory is run_{index}",
            )


def check_pass_summary(
    arm: Path, runs: list[tuple[int, Path]], rep: BundleReport
) -> None:
    """A1: pass_summary.json is exactly the aggregate of its own report.json files.

    The harness computes this file, and the formula is fixed:
        combined_score = round((test_pct + rubric_pct) / 2, 2)
        average_*      = round(sum(...) / n, 2)

    So pass_summary is by definition derived from report.json. When the two
    disagree, report.json wins -- this is provable from the generator, not a
    matter of opinion.

    Seen in the wild: one bundle's summary claimed an average of 42.75 while its
    own reports averaged 28.35. It inflated the headline enough to reverse which
    model appeared to win the task.

    The run COUNT is taken from what is on disk, so this works identically for a
    single-run bundle and an eight-run one.
    """
    label = f"{arm.parent.name}/{arm.name}"
    path = arm / "pass_summary.json"
    if not path.is_file():
        # Single-run deliverables place it one level up, beside the model dir
        # rather than inside it. Same schema either way.
        path = arm.parent / "pass_summary.json"
    rep.ran("A1")
    if not path.is_file():
        rep.add(FAIL, "A1", f"{label}: missing pass_summary.json")
        return
    summary = load_json(path)
    if not isinstance(summary, dict):
        rep.add(FAIL, "A1", f"{label}: pass_summary.json does not parse")
        return

    keys = list(summary.keys())
    missing = [k for k in SUMMARY_KEY_ORDER if k not in keys]
    if missing:
        rep.add(FAIL, "A1", f"{label}: pass_summary.json missing key(s) {missing}")
    elif [k for k in keys if k in SUMMARY_KEY_ORDER] != list(SUMMARY_KEY_ORDER):
        rep.add(WARN, "A1", f"{label}: pass_summary.json key order is {keys}")

    declared = summary.get("runs")
    if declared != len(runs):
        rep.add(
            FAIL,
            "A1",
            f"{label}: pass_summary says runs={declared} but {len(runs)} run "
            f"director{'y' if len(runs) == 1 else 'ies'} exist",
        )

    per_run = summary.get("per_run")
    if not isinstance(per_run, list):
        rep.add(FAIL, "A1", f"{label}: pass_summary.per_run is not a list")
        return
    if len(per_run) != len(runs):
        rep.add(
            FAIL,
            "A1",
            f"{label}: per_run has {len(per_run)} entries for {len(runs)} runs",
        )

    tests: list[float] = []
    rubrics: list[float] = []
    combos: list[float] = []
    by_index = {i: p for i, p in runs}

    for entry in per_run:
        if not isinstance(entry, dict):
            continue
        idx = entry.get("run_index")
        run = by_index.get(idx) if isinstance(idx, int) else None
        if run is None:
            rep.add(FAIL, "A1", f"{label}: per_run references unknown run_index {idx!r}")
            continue
        report = load_json(run / "report.json")
        if not isinstance(report, dict):
            continue

        s_test, s_rub = fnum(entry.get("test_weights_percentage")), fnum(
            entry.get("rubric_weights_percentage")
        )
        r_test, r_rub = fnum(report.get("test_weights_percentage")), fnum(
            report.get("rubric_weights_percentage")
        )
        for name, a, b in (
            ("test_weights_percentage", s_test, r_test),
            ("rubric_weights_percentage", s_rub, r_rub),
        ):
            if not close(a, b):
                rep.add(
                    FAIL,
                    "A1",
                    f"{label}: run_{idx} {name} -- pass_summary {a}, report.json {b}",
                )

        if r_test is not None and r_rub is not None:
            expected = round((r_test + r_rub) / 2.0, 2)
            got = fnum(entry.get("combined_score"))
            if not close(got, expected):
                rep.add(
                    FAIL,
                    "A1",
                    f"{label}: run_{idx} combined_score is {got}, but "
                    f"round((test {r_test} + rubric {r_rub}) / 2, 2) = {expected}",
                )
            tests.append(r_test)
            rubrics.append(r_rub)
            combos.append(expected)

        extra = [k for k in entry if k not in PER_RUN_KEY_ORDER]
        if extra:
            rep.add(WARN, "A1", f"{label}: run_{idx} per_run has extra key(s) {extra}")

    for key, values in (
        ("average_test_weights_percentage", tests),
        ("average_rubric_weights_percentage", rubrics),
        ("average_combined_score", combos),
    ):
        if not values:
            continue
        expected = round(sum(values) / len(values), 2)
        got = fnum(summary.get(key))
        if not close(got, expected):
            rep.add(
                FAIL,
                "A1",
                f"{label}: {key} is {got}, but the {len(values)} report.json "
                f"files average to {expected}",
            )


RUBRIC_ALIGN_FIELDS = (
    "criterion",
    "score",
    "is_positive",
    "type",
    "evaluation_target",
    "importance",
)


def check_rubric_alignment(bundle: Path, run: Path, rep: BundleReport) -> None:
    """A4: the graded rubric IS the rubric shipped beside it, field for field.

    Counting items only proves the two lists are the same length. It cannot see
    a criterion that was reworded, an importance downgraded, or a score changed
    from 5 to 3 after grading -- and a changed score silently moves
    rubric_weights_percentage, because that number is a ratio over the item
    scores. The shipped rubric would then no longer explain the shipped result
    while looking perfectly consistent.

    Items are matched on `number` rather than position, so a reordered rubric
    reports the real difference instead of every row after the first.

    Verified against 400 graded runs before being promoted to FAIL: zero drift
    on all six fields, so any hit is a real defect rather than harness
    normalisation.
    """
    defined = load_json(bundle / "tests" / "rubric.json")
    report = load_json(run / "report.json")
    if not isinstance(defined, list) or not isinstance(report, dict):
        return
    graded = report.get("rubric")
    if not isinstance(graded, list):
        return

    label = run_label(run)
    rep.ran("A4")
    if len(graded) != len(defined):
        rep.add(
            FAIL,
            "A4",
            f"{label}: graded {len(graded)} rubric items but "
            f"tests/rubric.json defines {len(defined)} -- the run was graded "
            f"against a different rubric than the one shipped",
        )

    by_number = {
        str(d.get("number")): d for d in defined if isinstance(d, dict)
    }
    for item in graded:
        if not isinstance(item, dict):
            continue
        number = str(item.get("number"))
        source = by_number.get(number)
        if source is None:
            rep.add(
                FAIL,
                "A4",
                f"{label}: graded item {number} does not exist in "
                f"tests/rubric.json",
            )
            continue
        for field in RUBRIC_ALIGN_FIELDS:
            if field not in source:
                continue
            if item.get(field) != source.get(field):
                rep.add(
                    FAIL,
                    "A4",
                    f"{label}: item {number} was graded with a different "
                    f"'{field}' than tests/rubric.json defines -- "
                    f"shipped {short(source.get(field))}, "
                    f"graded {short(item.get(field))}",
                )


def check_test_weights(bundle: Path, run: Path, rep: BundleReport) -> None:
    """A5: the weighted test names and the tests that actually ran are the same
    set, compared by exact name in both directions.

    A weighted name that never ran is a FAIL. The denominator of
    test_weights_percentage is the sum of every positive weight whether or not
    its test executed, so a weight with no test caps the achievable score below
    100 for reasons the bundle never states -- a rename in tests/ that was not
    mirrored into test_weights.json does exactly this.

    A test that ran but carries no weight is a WARN. It contributes nothing to
    the score, so the suite is grading something the weights ignore. That is
    sometimes deliberate (a smoke test nobody meant to score) and sometimes a
    new test whose weight was forgotten, and the two are indistinguishable from
    the files alone -- so it is reported for a human rather than blocked.

    Names are compared after stripping any `file.py::` node-id prefix, which is
    a genuine identity normalisation rather than a loosening: it never fires on
    current data (0 of 400 runs) and only matters if ctrf starts recording full
    pytest node ids.
    """
    weights = load_json(bundle / "tests" / "test_weights.json")
    ctrf = load_json(run / "verifier" / "ctrf.json")
    if not isinstance(weights, dict) or not isinstance(ctrf, dict):
        return
    tests = ctrf.get("results", {}).get("tests")
    if not isinstance(tests, list) or not tests:
        return
    label = run_label(run)
    ran = {str(t.get("name", "")).split("::")[-1] for t in tests if isinstance(t, dict)}

    missing = sorted(set(weights) - ran)
    rep.ran("A5")
    if missing:
        shown = ", ".join(missing[:4]) + ("..." if len(missing) > 4 else "")
        rep.add(
            FAIL,
            "A5",
            f"{label}: {len(missing)} weighted test(s) never ran: {shown} -- "
            f"the weight still counts toward the denominator, so a full pass "
            f"cannot reach 100",
        )

    orphan = sorted(ran - set(weights))
    if orphan:
        shown = ", ".join(orphan[:4]) + ("..." if len(orphan) > 4 else "")
        rep.add(
            WARN,
            "A5",
            f"{label}: {len(orphan)} test(s) ran with no weight in "
            f"test_weights.json: {shown} -- they contribute nothing to the "
            f"score; confirm that is intended",
        )


def check_criterion_semantics(bundle: Path, rep: BundleReport) -> None:
    """A8: in tests/rubric.json, the sign of `score` agrees with `is_positive`.

    These two fields are redundant by design and the scoring formula reads BOTH:
    the denominator sums the scores of positive items, and the numerator credits
    a positive item when it passed but a negative item when it did NOT. An item
    whose sign disagrees with its flag is therefore counted in one direction and
    credited in the other, which silently corrupts every score computed from the
    rubric while every individual file still looks well formed.

    Checked once per bundle rather than per run: rubric.json is a single shipped
    file, so a defect here is a property of the bundle, not of a run.

    Verified across 516 rubric items before being promoted to FAIL: zero
    disagreements.
    """
    defined = load_json(bundle / "tests" / "rubric.json")
    if not isinstance(defined, list):
        return
    rep.ran("A8")
    for item in defined:
        if not isinstance(item, dict):
            continue
        score = item.get("score")
        positive = item.get("is_positive")
        if not isinstance(score, (int, float)) or not isinstance(positive, bool):
            continue
        if (score > 0) != positive:
            rep.add(
                FAIL,
                "A8",
                f"tests/rubric.json item {item.get('number')}: score {score} "
                f"does not agree with is_positive={positive} -- the scoring "
                f"formula reads both fields, so this item is counted in one "
                f"direction and credited in the other",
            )


DIFFICULTY_BANDS = (
    ("expert", 0.0, 25.0),
    ("hard", 25.0, 37.5),
    ("medium", 37.5, 50.0),
    ("easy", 50.0, 87.5),
)


def difficulty_for_score(score: float) -> str | None:
    """The difficulty band a pooled score falls in, or None if above the table.

    Bands are lower-inclusive and upper-exclusive, except the top of `easy`.
    A score above 87.5 has no band: the task was solved so comfortably that it
    no longer separates models, which is a different problem from being
    mislabelled and is reported as such.
    """
    if score < 0:
        return DIFFICULTY_BANDS[0][0]
    for name, low, high in DIFFICULTY_BANDS:
        if low <= score < high:
            return name
    return "easy" if score <= 87.5 else None


def check_declared_difficulty(bundle: Path, arms: list[Path], rep: BundleReport) -> None:
    """A9: the difficulty in task.toml matches what the runs actually show.

    Difficulty is assigned when the task is written, before anyone has watched a
    model attempt it. The trajectories are the first real evidence, so this is
    the one place the original estimate can be tested rather than trusted.

    HOW THE OBSERVED FIGURE IS DERIVED -- read this before changing it.

    pass_summary.json holds two levels of score, and it matters which one is
    used:

        per_run[].combined_score    one value per run
        average_combined_score      the mean of those, already computed

    This check reads `average_combined_score` and NOTHING ELSE. It does not sum
    per_run and divide, even though that would usually give the same answer.
    Two reasons:

    1. Re-deriving a number the file already states invites the two to disagree,
       and then nothing says which is authoritative. A1 already verifies that
       the stored average matches its runs; that is A1's job, not this one's.
    2. The per-run values are themselves rounded to 2dp, so re-averaging them
       rounds a second time. Averaging 8 values whose sum lands on a .xx5
       boundary can shift the result by 0.01 purely through float
       representation -- observed in real data at 215.56/8 = 26.945, which reads
       as 26.94 or 26.95 depending on accumulation order.

    With both arms present, the two arm averages are averaged again to pool
    them. That weighs each MODEL equally rather than each RUN, which is what is
    wanted: the question is how hard the task is, not which model supplied more
    samples. The two only differ when arms have unequal run counts.

    The pooled figure is rounded to 2dp to match the precision the file already
    uses. This cannot change a verdict in practice -- the closest any observed
    pooled score sits to a band boundary is 0.44, far outside a 0.01 wobble.

    Blocking by instruction. This is the one FAIL in the file that was NOT
    promoted after measuring green -- most of the cohort disagreed with its own
    results when it was added, so it red-lights bundles on contact. That is
    deliberate: a difficulty label is what a customer selects a task by, so a
    wrong one misrepresents the product even though every number in the bundle
    is correct.

    The score is the evidence and the label follows it. On a mismatch the fix is
    to restate the declared difficulty as the observed band in all three places
    it appears -- task.toml, README.md and solution/TRUTH.md -- not to argue the
    number down. The one exception is a score depressed by infrastructure rather
    than by the task, which is why B4, B5 and B7 should be read first.
    """
    path = bundle / "task.toml"
    if not path.is_file():
        return
    try:
        config = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return
    declared = config.get("metadata", {}).get("difficulty")

    labelled: list[tuple[str, float]] = []
    for arm in arms:
        summary = load_json(arm / "pass_summary.json")
        if not isinstance(summary, dict):
            continue
        mean = summary.get("average_combined_score")
        if isinstance(mean, (int, float)) and not isinstance(mean, bool):
            labelled.append((arm.name, float(mean)))

    if not labelled:
        rep.skip("A9", "no arm reported an average score, difficulty not checkable")
        return
    if not isinstance(declared, str):
        rep.skip(
            "A9",
            "task.toml declares no [metadata] difficulty, so there is nothing to "
            "compare the results against (Input_Bundle_QC owns requiring it)",
        )
        return
    rep.ran("A9")

    pooled = round(sum(mean for _, mean in labelled) / len(labelled), 2)
    implied = difficulty_for_score(pooled)
    detail = ", ".join(f"{name} {mean}" for name, mean in labelled)

    if implied is None:
        rep.add(
            FAIL,
            "A9",
            f"pooled score {pooled} is above 87.5 ({detail}) -- the task no "
            f"longer separates models, whatever difficulty it claims",
        )
    elif implied != declared.strip().lower():
        rep.add(
            FAIL,
            "A9",
            f"task.toml declares difficulty '{declared}' but the pooled score "
            f"{pooled} ({detail}) falls in the '{implied}' band -- change the "
            f"declared difficulty to '{implied}' in task.toml, README.md and "
            f"solution/TRUTH.md",
        )


def check_unique_trials(
    arm: Path, runs: list[tuple[int, Path]], rep: BundleReport
) -> None:
    """A6: every run in an arm is a genuinely distinct trial.

    Guards against the worst possible bookkeeping error -- the same trial copied
    into several run directories, which would make a pass@N result meaningless
    while looking perfectly well-formed.

    Reports SKIP at a single run, where the check cannot say anything. That is
    deliberate: a silent pass would let a reviewer believe uniqueness had been
    verified when no comparison was possible.
    """
    label = f"{arm.parent.name}/{arm.name}"
    rep.ran("A6")
    if len(runs) < 2:
        rep.skip("A6", f"{label}: only {len(runs)} run, uniqueness not checkable")
        return
    seen: dict[str, int] = {}
    for index, run in runs:
        result = load_json(run / "result.json")
        if not isinstance(result, dict):
            continue
        trial = result.get("id") or result.get("trial_name")
        if not trial:
            continue
        if trial in seen:
            rep.add(
                FAIL,
                "A6",
                f"{label}: run_{index} and run_{seen[trial]} are the SAME trial "
                f"({trial}) -- a duplicated run invalidates the pass@N result",
            )
        else:
            seen[str(trial)] = index


# --------------------------------------------------------------------------
# Group B -- grading integrity
# --------------------------------------------------------------------------


def check_judge_recorded(run: Path, rep: BundleReport) -> None:
    """B1: the judge model is recorded in both report.json and score.json.

    Without it there is no way to tell, after the fact, what graded the rubric
    half of the score.

    Seen in the wild: two bundles were quarantined by a reviewer for exactly
    this. The field was present in score.json but absent from all 16
    report.json files, because the helper used to regenerate the reports simply
    did not emit judge_model or judge_usage.
    """
    label = run_label(run)
    rep.ran("B1")
    for rel in ("report.json", "verifier/score.json"):
        obj = load_json(run / rel)
        if not isinstance(obj, dict):
            continue
        value = obj.get("judge_model")
        if not value:
            rep.add(FAIL, "B1", f"{label}: {rel} does not record judge_model")
        elif value != REQUIRED_JUDGE:
            rep.add(
                FAIL,
                "B1",
                f"{label}: {rel} was judged by '{value}', not {REQUIRED_JUDGE} -- "
                f"scores from a different judge are not comparable with the cohort "
                f"and the run must be re-judged",
            )


def check_judge_ran(run: Path, rep: BundleReport) -> None:
    """B3: the judge actually evaluated this trajectory.

    A judge that times out can still leave a complete-looking report: the rubric
    items keep their template scores, every `passed` is false, the rubric
    percentage computes to 0.0, and that fabricated zero flows into final_reward
    and on into the bundle average.

    Seen in the wild: one run recorded judge_model "gpt-5.6-sol (SKIPPED)", an
    empty judge_usage, and twenty justifications all reading "Judge hung --
    rubric not evaluated". Its 0.0 was averaged in as though real. Note the
    agent had succeeded on that run -- the test half was a genuine pytest
    result -- so nothing else in the bundle looked wrong.

    Three independent signals are checked, because any one alone can be absent.
    """
    label = run_label(run)
    report = load_json(run / "report.json")
    if not isinstance(report, dict):
        return

    model = str(report.get("judge_model") or "")
    rep.ran("B3")
    if any(marker in model for marker in DEAD_JUDGE_MODEL_MARKERS):
        rep.add(FAIL, "B3", f"{label}: judge_model is {model!r} -- the judge never ran")

    if "judge_usage" in report and not report.get("judge_usage"):
        rep.add(
            FAIL,
            "B3",
            f"{label}: judge_usage is empty -- no tokens were spent, so the "
            f"judge produced no evaluation",
        )

    items = report.get("rubric")
    if isinstance(items, list) and items:
        dead = sum(
            1
            for it in items
            if isinstance(it, dict)
            and any(
                m in str(it.get("justification") or "") for m in DEAD_JUDGE_JUSTIFICATIONS
            )
        )
        if dead:
            rep.add(
                FAIL,
                "B3",
                f"{label}: {dead} of {len(items)} rubric justifications are "
                f"judge-failure placeholders, not evaluations",
            )
        # Measured over 8,256 graded items: passed=False ALWAYS carries a
        # justification, passed=True is ALWAYS empty, zero exceptions. Blank-on-
        # passed is therefore harness convention; flagging it gave 399 false
        # positives. Only the inverse -- a penalty with no stated reason -- is real.
        unexplained = sum(
            1
            for it in items
            if isinstance(it, dict)
            and not it.get("passed")
            and not str(it.get("justification") or "").strip()
        )
        if unexplained:
            rep.add(
                WARN,
                "B3",
                f"{label}: {unexplained} of {len(items)} rubric items were marked "
                f"FAILED with no justification -- points deducted without a reason",
            )


def check_no_exception(run: Path, rep: BundleReport) -> None:
    """B4: no run was zeroed by an infrastructure failure.

    A run killed before the agent could work still produces a full set of files
    and a perfectly valid-looking score of 0.0. That zero measures the
    infrastructure, not the model, and averaging it in silently understates the
    model.

    Seen in the wild: one arm had half its runs zeroed by NetworkConnectionError
    and AgentTimeoutError, one after 69 minutes with a single turn. The judge's
    own note read "The agent timed out immediately with no tool calls, no
    analysis, and no output." That arm's mean was 2.06 against the other arm's
    3.20 -- a broken sample compared against a working one.

    The presence of an exception is NOT sufficient on its own, which is why this
    check tests two things. Measured across this cohort: 14 runs recorded a
    PermissionError while keeping entirely real scores (5 passed / 17 failed
    pytest), because the error struck a log write on the grading host AFTER
    verification completed. Even AgentTimeoutError left 4 of 6 runs with genuine
    work. Blocking on the exception alone would have condemned 14 sound runs.

    So the finding is an exception that coincided with the run producing
    nothing. Anything else is reported as WARN for a human to read.

    A zeroed run is not repairable by editing. The only fix is to re-run.
    """
    result = load_json(run / "result.json")
    report = load_json(run / "report.json")
    if not isinstance(result, dict):
        return
    rep.ran("B4")
    exc = result.get("exception_info")
    if not exc:
        return

    detail = ""
    if isinstance(exc, dict):
        detail = str(
            exc.get("exception_type") or exc.get("result") or exc.get("terminal_reason") or ""
        )
    detail = detail or "see result.json"
    label = run_label(run)

    produced_nothing = False
    if isinstance(report, dict):
        test = fnum(report.get("test_weights_percentage")) or 0.0
        rubric = fnum(report.get("rubric_weights_percentage")) or 0.0
        passed = (report.get("pytest") or {}).get("passed")
        produced_nothing = test == 0.0 and rubric == 0.0 and not passed

    rep.ran("B4")
    if produced_nothing:
        rep.add(
            FAIL,
            "B4",
            f"{label}: {detail} left the run with a zero on both halves and no "
            f"passing test -- the score measures infrastructure, not the model. Re-run it",
        )
    else:
        rep.add(
            WARN,
            "B4",
            f"{label}: recorded {detail}, but the run still produced real results "
            f"-- confirm the failure was after grading and did not truncate the work",
        )


def check_degenerate_score(run: Path, rep: BundleReport) -> None:
    """B5: no half of the score is exactly 0 or exactly 100.

    The team's standing rule. A run pinned at either extreme carries no signal
    about the model and is re-run rather than shipped. Encoding it here makes
    the rule executable instead of remembered.
    """
    report = load_json(run / "report.json")
    if not isinstance(report, dict):
        return
    label = run_label(run)
    test = fnum(report.get("test_weights_percentage"))
    rubric = fnum(report.get("rubric_weights_percentage"))
    final = fnum(report.get("final_reward"))

    rep.ran("B5")
    if test == 0.0:
        rep.add(FAIL, "B5", f"{label}: test score is exactly 0 -- re-run it")
    if rubric == 0.0:
        rep.add(FAIL, "B5", f"{label}: rubric score is exactly 0 -- re-run it")
    if test == 100.0:
        rep.add(
            FAIL,
            "B5",
            f"{label}: test score is exactly 100 -- a full pass leaves no headroom "
            f"to measure, re-run it",
        )
    if final in DEGENERATE_SCORES:
        rep.add(
            FAIL,
            "B5",
            f"{label}: overall score is exactly {final:g} -- re-run it",
        )
    elif final is not None and final < 0:
        rep.add(
            WARN,
            "B5",
            f"{label}: overall score is negative ({final}) -- the run earned "
            f"penalties beyond what it earned in credit; confirm this is real",
        )


def rubric_saturation_quota(run_count: int) -> int:
    """How many rubric-100 runs an arm of this size may carry."""
    if run_count < 4:
        return 0
    if run_count < 8:
        return 1
    return 2


def check_rubric_saturation(
    arm: Path, runs: list[tuple[int, Path]], rep: BundleReport
) -> None:
    """B6: a rubric of exactly 100 is rationed per arm, by sample size.

    A perfect rubric is not automatically wrong, but it is the single easiest
    score to produce by accident -- a judge that liked the trajectory, a rubric
    too shallow to separate anything, or a run that was graded generously. The
    smaller the sample, the less a 100 tells you, so the allowance scales with
    the number of runs in the arm:

        1-3 runs   no 100 permitted at all
        4-7 runs   at most one
        8+ runs    at most two

    Quota is per ARM, not per bundle: eight runs means eight runs of one model,
    so a two-arm bundle may hold two apiece.

    When the quota is exceeded the EARLIER runs are failed and the last one is
    kept, so the surviving 100 is the final run rather than an arbitrary pick.
    Even a within-quota 100 is reported, because it should be a deliberate,
    defended result rather than something nobody noticed.
    """
    rep.ran("B6")
    saturated = [
        (index, run)
        for index, run in runs
        if (report := load_json(run / "report.json")) is not None
        and isinstance(report, dict)
        and fnum(report.get("rubric_weights_percentage")) == 100.0
    ]
    if not saturated:
        return

    label = f"{arm.parent.name}/{arm.name}"
    quota = rubric_saturation_quota(len(runs))
    over = saturated[:-quota] if quota else saturated
    kept = saturated[len(over) :]

    for _, run in over:
        rep.add(
            FAIL,
            "B6",
            f"{run_label(run)}: rubric is exactly 100 and {label} already allows "
            f"only {quota} across {len(runs)} runs ({len(saturated)} runs hit 100) "
            f"-- re-run it",
        )
    for _, run in kept:
        rep.add(
            WARN,
            "B6",
            f"{run_label(run)}: rubric is exactly 100 -- within the allowance for "
            f"{len(runs)} runs, but confirm the rubric actually discriminates",
        )


def check_judge_truncation(run: Path, rep: BundleReport) -> None:
    """B7: the judge saw a complete trajectory.

    `truncation_affected` on a rubric item means the judge reached its verdict
    without the whole trajectory -- the conversation was cut off, or the agent
    stopped partway. Whatever it concluded about that item is unreliable, in
    either direction: it may have missed work the agent did, or credited work it
    could not see.

    This is not repairable by editing. The verdict has to be REGENERATED by
    re-judging the run against the full trajectory; hand-correcting the score or
    deleting the flag produces a number nobody can defend and destroys the only
    record that the judgement was compromised.

    The field lives only in report.json. build_deliverables._strip_rubric()
    removes it from score.json by design, so its absence there is correct and is
    not treated as the two files disagreeing.
    """
    report = load_json(run / "report.json")
    if not isinstance(report, dict):
        return
    rubric = report.get("rubric")
    if not isinstance(rubric, list):
        return
    hits = [r for r in rubric if isinstance(r, dict) and r.get("truncation_affected")]
    rep.ran("B7")
    if hits:
        numbers = ", ".join(str(r.get("number")) for r in hits[:5])
        more = f" and {len(hits) - 5} more" if len(hits) > 5 else ""
        rep.add(
            FAIL,
            "B7",
            f"{run_label(run)}: judge saw a truncated trajectory on {len(hits)} of "
            f"{len(rubric)} rubric items ({numbers}{more}) -- the verdict is "
            f"unreliable and the run must be RE-JUDGED, not hand-corrected",
        )


JUDGE_INPUT_TOKEN_KEYS = (
    "input_tokens",
    "prompt_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)


def check_judge_consumed_input(run: Path, rep: BundleReport) -> None:
    """B8: the judge actually consumed a prompt before producing verdicts.

    A judge that recorded zero input tokens cannot have read the trajectory,
    the rubric or anything else, so whatever verdicts sit beside it were not
    derived from this run. B3 catches a judge that ANNOUNCED its failure in the
    justification text; this catches the silent case where the output looks
    ordinary.

    Only exactly zero is treated as proof. A "suspiciously low" threshold was
    measured and rejected: the lowest genuine total in the cohort is 4,297
    tokens, on a run whose agent timed out after one turn and so legitimately
    produced a short prompt. Any floor above zero would fail that run for being
    short rather than for being ungraded.

    Cache fields are summed, and that is the whole reason this check is safe.
    Reading `input_tokens` alone would have flagged eight healthy opus runs that
    report `input_tokens: 3` with ~11,400 more under
    `cache_creation_input_tokens` -- the prompt arrived through the cache, which
    Anthropic bills separately. Their justifications quote the transcript in
    detail.
    """
    report = load_json(run / "report.json")
    if not isinstance(report, dict):
        return
    graded = report.get("rubric")
    if not isinstance(graded, list) or not graded:
        return
    usage = report.get("judge_usage")
    if not isinstance(usage, dict):
        return
    total = sum(
        v
        for k, v in usage.items()
        if k in JUDGE_INPUT_TOKEN_KEYS and isinstance(v, int)
    )
    rep.ran("B8")
    if total == 0:
        rep.add(
            FAIL,
            "B8",
            f"{run_label(run)}: the judge recorded zero input tokens but "
            f"produced {len(graded)} rubric verdicts -- it cannot have read "
            f"the trajectory, so this run must be re-judged",
        )


def check_judge_consistency(bundle: Path, arms: list[Path], rep: BundleReport) -> None:
    """B2: one judge graded the whole bundle.

    This is the most consequential check in the file, and the least obvious.

    Scores from two different judges are not comparable, so a bundle graded by
    two judges produces a model comparison that is partly an artefact of judge
    choice. Nothing else in the bundle reveals it; each arm is internally
    perfectly consistent.

    Seen in the wild: one arm was graded by claude-sonnet-4-6 and the other by
    gpt-5.6-sol. After re-grading both with the same judge, the apparent lead of
    one model over the other collapsed from +10.00 to +1.19 -- roughly 88% of
    the headline gap had been judge choice rather than model capability.

    Reports SKIP with a reason at a single arm, where no cross-arm comparison is
    possible. A silent pass here would be actively misleading.
    """
    per_arm: dict[str, set[str]] = {}
    rep.ran("B2")
    for arm in arms:
        runs, _ = discover_runs(arm)
        models: set[str] = set()
        for _, run in runs:
            report = load_json(run / "report.json")
            if isinstance(report, dict) and report.get("judge_model"):
                models.add(str(report["judge_model"]))
        if models:
            per_arm[arm.name] = models

    for name, models in per_arm.items():
        if len(models) > 1:
            rep.add(
                FAIL,
                "B2",
                f"{name}: runs within this arm were graded by different judges "
                f"{sorted(models)} -- their scores are not comparable",
            )

    if len(per_arm) < 2:
        rep.skip(
            "B2",
            f"only {len(per_arm)} model arm present, cross-arm judge comparison "
            f"not possible (this is the check that catches an unfair comparison)",
        )
        return

    everything = set().union(*per_arm.values())
    if len(everything) > 1:
        detail = ", ".join(f"{a}={sorted(m)}" for a, m in sorted(per_arm.items()))
        rep.add(
            FAIL,
            "B2",
            f"arms were graded by DIFFERENT judges ({detail}) -- cross-model "
            f"comparison is invalid until both are graded by the same judge",
        )


# --------------------------------------------------------------------------
# Group D -- provenance and hygiene
# --------------------------------------------------------------------------


def check_provenance(bundle: Path, rep: BundleReport) -> None:
    """D2: the internal authoring guide is not shipped.

    STRUCTURE.md documents how to build a bundle. It is written for the people
    producing the corpus, not for the customer receiving it, and it was copied
    into most bundles by accident.

    This is the only provenance check left in the script, because it is the only
    one that is a pure file-existence test. The rest of the D group -- generator
    fingerprints, archetype taxonomy, attribution in prose, stale judge names,
    and models outside the allowlist -- moved to LLM_Review.md.

    They were removed rather than kept in weakened form. Every one of them is a
    question about MEANING, and a regex answers it only for the exact phrasing
    someone thought of in advance: "archetype" is caught, "this family of
    generated tasks" is not. A check that passes on a paraphrase is worse than
    no check, because the pass gets trusted.

    Note the packaging step re-adds STRUCTURE.md on every repackage, so this can
    reappear in a bundle that was previously clean.
    """
    rep.ran("D2")
    if (bundle / "STRUCTURE.md").exists():
        rep.add(
            FAIL,
            "D2",
            "STRUCTURE.md is an internal authoring guide and must not ship -- delete it",
        )


# --------------------------------------------------------------------------
# Group E -- explainable findings
# --------------------------------------------------------------------------


def check_run_ordering(arm: Path, runs: list[tuple[int, Path]], rep: BundleReport) -> None:
    """E1: runs are not laid out best-score-first.

    A bundle whose runs descend monotonically from the best score to the worst
    reads as cherry-picking to anyone reviewing the delivery, so it needs a
    sentence of explanation. Seen in the wild: one bundle had both arms sorted
    strictly descending by final_reward, which also left every embedded
    run_index stale because nothing renumbered them after the sort.

    Deliberately does NOT check for started_at ordering. That was measured and
    rejected: the bundle the team designated as the ideal reference has its own
    runs in scrambled time order, so chronological layout is not a convention
    and warning about it fired on 46 of 50 arms -- a rule the reference itself
    does not follow is not a rule.

    Needs at least three runs; two runs are descending half the time by chance.
    """
    label = f"{arm.parent.name}/{arm.name}"
    if len(runs) < 3:
        rep.skip("E1", f"{label}: only {len(runs)} run(s), ordering is not meaningful")
        return
    rewards: list[float] = []
    for _, run in runs:
        report = load_json(run / "report.json")
        if isinstance(report, dict):
            value = fnum(report.get("final_reward"))
            if value is not None:
                rewards.append(value)

    rep.ran("E1")
    if (
        len(rewards) == len(runs)
        and rewards == sorted(rewards, reverse=True)
        and rewards[0] != rewards[-1]
    ):
        rep.add(
            WARN,
            "E1",
            f"{label}: runs are ordered best-score-first ({rewards[0]} down to "
            f"{rewards[-1]}) -- reads as cherry-picking, and leaves run_index stale",
        )


def check_authors(bundle: Path, rep: BundleReport) -> None:
    """E2: task.toml identifies who is answerable for the task.

    task.toml is the ONLY place attribution is allowed to live (see D3), which
    makes it the only place it can be checked. Each entry needs something to
    identify the person -- either a `role` such as Task creator / Trajectory QC
    / Bundle QC, or a `name` -- plus an email. Either key satisfies it; what is
    not acceptable is blank.

    A missing or empty author list BLOCKS. An unattributed bundle has nobody
    answerable for it, and a task nobody owns is one nobody can be asked about
    when a score is questioned. Note this is a deliberately expensive rule: 10
    of 25 bundles in the cohort ship with `authors = []` and all ten block on
    it. That is the intended cost -- the fix is one line of task.toml each.
    """
    path = bundle / "task.toml"
    if not path.is_file():
        return
    rep.ran("E2")
    try:
        config = tomllib.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        rep.add(FAIL, "E2", f"task.toml does not parse: {exc}")
        return

    authors = config.get("task", {}).get("authors")
    if not isinstance(authors, list) or not authors:
        rep.add(
            FAIL,
            "E2",
            "task.toml declares no authors -- nobody is answerable for this task",
        )
        return
    for entry in authors:
        if not isinstance(entry, dict):
            rep.add(FAIL, "E2", f"task.toml author entry is not a table: {entry!r}")
            continue
        identity = str(entry.get("role") or entry.get("name") or "").strip()
        if not identity:
            rep.add(
                FAIL,
                "E2",
                f"task.toml author has neither a role nor a name: {entry!r}",
            )
        if not str(entry.get("email") or "").strip():
            rep.add(
                FAIL,
                "E2",
                f"task.toml author {identity or entry!r} has no email",
            )


def check_verifier_mode(
    bundle: Path, arm: Path, runs: list[tuple[int, Path]], rep: BundleReport
) -> None:
    """E3: the mode a run was verified in still matches what task.toml declares.

    This is a genuine cross-file check, not a cosmetic one. `task.toml` declares
    the verifier environment mode, and the harness resolves it per trial and
    records the answer in result.json as `verifier_environment_mode`. Resolution
    is (harbor/models/task/verifier_mode.py):

        explicit [verifier] environment_mode, else
        "separate" if a [verifier.environment] section exists, else
        "shared"

    So a run whose result.json disagrees with what task.toml resolves to today
    was graded under a DIFFERENT task configuration than the one being shipped.
    That is a staleness signal: someone edited task.toml after grading. The
    scores in that bundle describe a task that no longer exists.

    Measured before promoting to FAIL: 194 runs across the cohort carry the
    field and 194 agree with their task.toml. Zero violations, so a failure here
    is real rather than a convention I assumed.

    The field itself was added to the harness on 2026-07-21 (commit b3d5f5af).
    Runs graded before that date omit it entirely -- 206 of 400 in the cohort --
    which is absence of evidence, not disagreement, and is skipped rather than
    flagged. It is only reported when a bundle's two arms disagree about it,
    because that means the arms were graded on different harness versions and
    are not strictly comparable.
    """
    expected = resolve_verifier_mode(bundle)
    label = f"{arm.parent.name}/{arm.name}"
    present = 0
    rep.ran("E3")
    for _, run in runs:
        result = load_json(run / "result.json")
        if not isinstance(result, dict):
            continue
        actual = result.get("verifier_environment_mode")
        if actual is None:
            continue
        present += 1
        if expected is not None and actual != expected:
            rep.add(
                FAIL,
                "E3",
                f"{run_label(run)}: verified in '{actual}' mode but task.toml now "
                f"resolves to '{expected}' -- task.toml was changed after grading, "
                f"so these scores describe a different task configuration",
            )
    if present and present != len(runs):
        rep.add(
            INFO,
            "E3",
            f"{label}: {present}/{len(runs)} runs record verifier_environment_mode "
            f"-- this arm was graded across two harness versions",
        )


def resolve_verifier_mode(bundle: Path) -> str | None:
    """Resolve what task.toml says the verifier environment mode should be.

    Mirrors harbor's own `resolve_task_verifier_mode`. Returns None when
    task.toml cannot be read, so the caller skips rather than guesses.
    """
    path = bundle / "task.toml"
    if not path.is_file():
        return None
    try:
        config = tomllib.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    verifier = config.get("verifier")
    if not isinstance(verifier, dict):
        return "shared"
    declared = verifier.get("environment_mode")
    if isinstance(declared, str):
        return declared
    return "separate" if "environment" in verifier else "shared"


def check_trajectory_size(run: Path, min_bytes: int, rep: BundleReport) -> None:
    """E4: the recorded trajectory is substantial enough to judge.

    A very small trajectory usually means the agent barely ran, which in turn
    means the rubric half of the score was assigned with almost nothing to read.
    Threshold is advisory and adjustable with --min-trajectory-bytes; a genuinely
    short successful run is possible, which is why this never blocks.
    """
    path = run / "agent" / "trajectory.json"
    if not path.is_file():
        return
    size = path.stat().st_size
    rep.ran("E4")
    if size < min_bytes:
        rep.add(
            WARN,
            "E4",
            f"{run_label(run)}: agent/trajectory.json is only {size:,} bytes "
            f"(under {min_bytes:,}) -- the judge had very little to read",
        )


def check_artifacts_manifest(run: Path, rep: BundleReport) -> None:
    """E5: artifacts/ carries its manifest.

    manifest.json is the record of what the run was asked to capture and what it
    actually produced. It is the only evidence of a capture that yielded
    nothing, so its absence removes the ability to distinguish "produced
    nothing" from "never attempted".

    The harness writes one of four statuses per entry (models/trial/
    artifact_manifest.py): ok, empty, failed, skipped.

    "empty" is deliberately NOT flagged. Every run in the cohort carries exactly
    one -- the /logs/artifacts convention directory that the harness always
    injects and that agents rarely write to. Measured: 400 empty entries across
    400 runs, one each. Treating it as a defect would fail the entire cohort
    while pointing at nothing.

    "failed" and "skipped" are real: a declared artifact never reached the
    bundle, so evidence the task asked for is missing. Measured: 4 failed
    entries in the cohort, all in a bundle already rejected for other reasons,
    all the same file that never came out of the container.
    """
    artifacts = run / "artifacts"
    if not artifacts.is_dir():
        return
    manifest_path = artifacts / "manifest.json"
    rep.ran("E5")
    if not manifest_path.is_file():
        rep.add(WARN, "E5", f"{run_label(run)}: artifacts/ has no manifest.json")
        return

    entries = load_json(manifest_path)
    if not isinstance(entries, list):
        return
    label = run_label(run)
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        status = entry.get("status")
        source = entry.get("source")
        if status == "failed":
            rep.add(
                FAIL,
                "E5",
                f"{label}: artifact {source!r} failed to collect -- evidence the "
                f"task asked for is missing from the bundle",
            )
        elif status == "skipped":
            rep.add(
                WARN,
                "E5",
                f"{label}: artifact {source!r} was skipped as a path collision -- "
                f"another source already claimed its destination",
            )


# --------------------------------------------------------------------------
# Group F -- informational
# --------------------------------------------------------------------------


def report_scores(arm: Path, runs: list[tuple[int, Path]], rep: BundleReport) -> None:
    """F1/F2: summarise what the arm scored, and whether the task discriminates.

    F1 is plain context: the mean and the spread.

    F2 is a statement about the TASK rather than the runs. If the best run in a
    whole bundle scores in single digits, the task is not separating models --
    it is measuring failure modes. Seen in the wild: one task's best result
    across 32 runs was 9.79/100.

    Both are INFO. Neither is a defect, and neither should ever block a ship.
    """
    label = f"{arm.parent.name}/{arm.name}"
    values: list[float] = []
    for _, run in runs:
        report = load_json(run / "report.json")
        if isinstance(report, dict):
            value = fnum(report.get("final_reward"))
            if value is not None:
                values.append(value)
    if not values:
        return
    mean = round(sum(values) / len(values), 2)
    rep.ran("F1", "F2")
    rep.add(
        INFO,
        "F1",
        f"{label}: {len(values)} run(s), mean {mean}, "
        f"range {min(values):g} to {max(values):g}",
    )
    if max(values) < 10.0:
        rep.add(
            INFO,
            "F2",
            f"{label}: best run scored {max(values):g}/100 -- the task barely "
            f"discriminates, which is a finding about the task, not the runs",
        )


# --------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------


def short(value: object, limit: int = 60) -> str:
    """Render a value for a finding message, truncated so one long rubric
    criterion cannot push the rest of the report off the screen."""
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def run_label(run: Path) -> str:
    """Render a run as 'arm/run_N' for use in findings.

    Findings are read far from the filesystem, so every message has to say which
    arm and run it came from without relying on surrounding context.
    """
    return f"{run.parent.parent.name}/{run.parent.name}/{run.name}"


def build_raw_index(root: Path) -> dict[str, Path]:
    """Index every raw graded trial under `root` by its trial id.

    Matching is by the trial id recorded in result.json, never by directory
    name. Directory names are unreliable by demonstration: a job directory
    suffixed `__r04` was found to hold the trial its own job-config recorded as
    `r02`. The id is the only stable identity.
    """
    index: dict[str, Path] = {}
    for result in root.rglob("result.json"):
        if not (result.parent / "report.json").is_file():
            continue
        data = load_json(result)
        if isinstance(data, dict) and isinstance(data.get("id"), str):
            index.setdefault(data["id"], result.parent)
    return index


def check_sibling_match(run: Path, raw_index: dict[str, Path], rep: BundleReport) -> None:
    """G1: the packaged run still says what the raw graded run said.

    Everything else in this file checks a bundle against itself. This checks it
    against the run it was built from, which is the only way to catch a
    packaging step that silently altered data on the way out.

    That is not hypothetical. `build_deliverables.build_report()` drops
    judge_model and judge_usage, and using it to regenerate reports after a
    re-judge stripped both fields from 32 runs -- which is what got two bundles
    quarantined. A self-consistent bundle can still disagree with its own
    source, and nothing downstream re-derives these numbers.

    Requires --raw. Without it the check reports SKIP rather than passing,
    because "no source to compare against" is not evidence of agreement.
    """
    result = load_json(run / "result.json")
    packaged = load_json(run / "report.json")
    if not isinstance(result, dict) or not isinstance(packaged, dict):
        return
    trial_id = result.get("id")
    label = run_label(run)
    if not isinstance(trial_id, str):
        rep.skip("G1", f"{label}: result.json records no trial id, cannot locate its raw run")
        return
    raw_dir = raw_index.get(trial_id)
    if raw_dir is None:
        rep.skip("G1", f"{label}: no raw run found for trial {short(trial_id, 12)}")
        return
    raw = load_json(raw_dir / "report.json")
    if not isinstance(raw, dict):
        rep.skip("G1", f"{label}: raw run at {raw_dir.name} has no readable report.json")
        return

    rep.ran("G1")
    for field_name in ("test_weights_percentage", "rubric_weights_percentage", "final_reward"):
        mine, theirs = packaged.get(field_name), raw.get(field_name)
        if fnum(mine) != fnum(theirs):
            rep.add(
                FAIL,
                "G1",
                f"{label}: {field_name} is {mine} but the raw graded run says "
                f"{theirs} -- the packaging step changed the score",
            )
    for field_name in ("judge_model", "judge_usage"):
        if field_name in raw and field_name not in packaged:
            rep.add(
                FAIL,
                "G1",
                f"{label}: raw run records {field_name} but the packaged run "
                f"dropped it -- this is the defect that quarantined two bundles",
            )

    mine_verdicts = rubric_verdicts(packaged)
    raw_verdicts = rubric_verdicts(raw)
    if mine_verdicts and raw_verdicts and mine_verdicts != raw_verdicts:
        differing = sorted(
            number
            for number in set(mine_verdicts) | set(raw_verdicts)
            if mine_verdicts.get(number) != raw_verdicts.get(number)
        )
        rep.add(
            FAIL,
            "G1",
            f"{label}: rubric verdicts disagree with the raw graded run on "
            f"{len(differing)} item(s): {', '.join(differing[:6])}",
        )


def rubric_verdicts(report: dict) -> dict[str, Any]:
    """Map each rubric item number to its passed verdict."""
    items = report.get("rubric")
    if not isinstance(items, list):
        return {}
    return {
        str(item.get("number")): item.get("passed")
        for item in items
        if isinstance(item, dict)
    }


def check_bundle(
    bundle: Path, min_bytes: int, raw_index: dict[str, Path] | None = None
) -> BundleReport:
    """Run every check against one bundle and return its findings.

    Ordering is deliberate: bundle-wide checks first, then per-arm, then
    per-run. A bundle missing its trajectories directory stops early, because
    every remaining check would report the same missing-input noise.
    """
    rep = BundleReport(path=bundle)
    if raw_index is None:
        rep.skip(
            "G1",
            "no --raw directory given, packaged runs were not compared against "
            "the raw graded runs they were built from",
        )

    check_bundle_files(bundle, rep)
    check_provenance(bundle, rep)
    check_authors(bundle, rep)
    check_criterion_semantics(bundle, rep)
    check_lfs_pointers(bundle, rep)

    check_placeholder_markers(bundle, rep)

    traj = find_trajectories_dir(bundle)
    if traj is None:
        rep.shape = "no trajectories/"
        rep.skip("C0", "no trajectories/ directory -- input-only bundle, graded checks skipped")
        return rep

    arms = discover_arms(traj)
    if not arms:
        rep.shape = "trajectories/ empty"
        rep.add(FAIL, "C0", "trajectories/ contains no model arm directories")
        return rep

    check_judge_consistency(bundle, arms, rep)
    check_declared_difficulty(bundle, arms, rep)

    shape_parts: list[str] = []
    for arm in arms:
        runs, bad = discover_runs(arm)
        shape_parts.append(f"{arm.name}={len(runs)}")

        check_run_naming(arm, runs, bad, rep)
        if not runs:
            continue
        check_pass_summary(arm, runs, rep)
        check_unique_trials(arm, runs, rep)
        check_run_ordering(arm, runs, rep)
        check_verifier_mode(bundle, arm, runs, rep)
        check_rubric_saturation(arm, runs, rep)
        report_scores(arm, runs, rep)

        for index, run in runs:
            check_run_contents(run, rep)
            check_leaks_and_junk(run, rep)
            check_key_order(run, rep)
            check_rubric_item_order(run, rep)
            check_score_matches_report(run, rep)
            check_scores_recomputed(bundle, run, rep)
            check_run_index(index, run, rep)
            check_rubric_alignment(bundle, run, rep)
            check_test_weights(bundle, run, rep)
            check_judge_recorded(run, rep)
            check_judge_ran(run, rep)
            check_judge_truncation(run, rep)
            check_judge_consumed_input(run, rep)
            check_no_exception(run, rep)
            check_degenerate_score(run, rep)
            check_trajectory_size(run, min_bytes, rep)
            check_artifacts_manifest(run, rep)
            if raw_index is not None:
                check_sibling_match(run, raw_index, rep)

    rep.shape = f"{len(arms)} arm(s): " + ", ".join(shape_parts)
    return rep


def print_report(rep: BundleReport, quiet: bool) -> None:
    """Print one bundle's findings, most severe first.

    FAIL and WARN always print. INFO and SKIP are suppressed under --quiet, but
    are shown by default because a SKIP is itself information: it tells the
    reviewer which checks could not run against this bundle's shape.
    """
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
        print(
            f"  NOT RUN: {len(not_run)} check(s) never executed -- "
            f"{', '.join(not_run)}"
        )
        print(
            "           these are NOT passes; nothing about them was verified"
        )
    counts = " ".join(
        f"{len(rep.of(level))} {level.lower()}" for level in (FAIL, WARN, INFO, SKIP)
    )
    print(f"  SUMMARY: {counts}")


def print_status_sheet(rep: BundleReport) -> None:
    """Print every catalogued check and how it resolved for this bundle.

    The findings list answers "what is wrong". This answers "what was actually
    checked", which a finding-driven report structurally cannot: a check that
    passes emits nothing, and so does a check that never ran.
    """
    print(f"\n{rep.path.name} -- status sheet")
    print("-" * max(60, len(rep.path.name) + 16))
    for check, status, statement in rep.status_sheet():
        print(f"  {status:8} {check:4} {statement}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Output QC for graded task bundles.",
        epilog="A bundle is any directory containing task.toml. Bundle name, "
        "run count and arm count are all discovered, never assumed.",
    )
    parser.add_argument("target", help="a bundle, or a directory containing bundles")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="treat WARN as blocking (intended for CI once the cohort is clean)",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit findings as JSON instead of text"
    )
    parser.add_argument(
        "--quiet", action="store_true", help="suppress INFO and SKIP findings"
    )
    parser.add_argument(
        "--sheet",
        action="store_true",
        help="print every catalogued check and whether it passed, skipped or never ran",
    )
    parser.add_argument(
        "--raw",
        metavar="DIR",
        help="root of the raw graded job directories, to cross-check the "
        "packaged bundle against the run it was built from (enables G1)",
    )
    parser.add_argument(
        "--min-trajectory-bytes",
        type=int,
        default=50_000,
        help="advisory floor for agent/trajectory.json size (default: 50000)",
    )
    args = parser.parse_args()

    root = Path(args.target).expanduser().resolve()
    if not root.is_dir():
        print(f"usage error: {root} is not a directory", file=sys.stderr)
        return 2

    bundles = discover_bundles(root)
    if not bundles:
        print(f"nothing to validate: no task.toml found under {root}", file=sys.stderr)
        return 2

    raw_index = build_raw_index(Path(args.raw).expanduser().resolve()) if args.raw else None
    reports = [check_bundle(b, args.min_trajectory_bytes, raw_index) for b in bundles]

    if args.json:
        print(
            json.dumps(
                [
                    {
                        "bundle": str(r.path),
                        "shape": r.shape,
                        "blocking": r.blocking(args.strict),
                        "findings": [
                            {"level": f.level, "check": f.check, "message": f.message}
                            for f in r.findings
                        ],
                        "status": {
                            check: status for check, status, _ in r.status_sheet()
                        },
                        "not_run": r.not_run(),
                    }
                    for r in reports
                ],
                indent=2,
            )
        )
    else:
        print(f"output_qc: {len(reports)} bundle(s) under {root}")
        print("=" * 72)
        for rep in reports:
            print_report(rep, args.quiet)
            if args.sheet:
                print_status_sheet(rep)

        print("\n" + "=" * 72)
        blocked = [r for r in reports if r.blocking(args.strict)]
        total_fail = sum(len(r.of(FAIL)) for r in reports)
        total_warn = sum(len(r.of(WARN)) for r in reports)
        print(
            f"TOTAL: {len(reports)} bundle(s), {total_fail} fail, {total_warn} warn, "
            f"{len(blocked)} bundle(s) blocked"
        )
        if blocked:
            for rep in blocked:
                print(f"  BLOCKED  {rep.path.name}")
        print("VERDICT:", "FAIL" if blocked else ("PASS" if not total_warn else "PASS - with warnings to explain"))

    return 1 if any(r.blocking(args.strict) for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
