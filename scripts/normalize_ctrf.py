#!/usr/bin/env python3
"""Rewrite verifier/ctrf.json to match the Alejandro-format reference schema.

Delta applied to each trial's ctrf.json:
    results.tool.name              : "grade" -> "pytest"
    results.tool.version           : (added) extracted from the task's tests/Dockerfile
    results.summary.overall_score  : (added) reward on 0..1 scale (from reward_raw.json or reward.json)
    results.summary.weighted_percentage : (added) reward * 100
    results.summary.start / stop   : (removed if present and value == 0)
    results.tests[i].message       : (removed)

Idempotent: skips trials whose ctrf.json already carries `overall_score`.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from rewardkit_results import has_rewardkit_details, synthesize_ctrf

TARGET_TOOL_NAME = "pytest"
PYTEST_VER_RE = re.compile(r"pytest==([0-9]+(?:\.[0-9]+)*)")



RESERVED_DIRS = {"trajectory", "logs", ".sources"}


def _discover_trials(job_dir, matches):
    """Find trial dirs in BOTH layouts a bundle can be in.

    reshape_trajectories.py relocates <job>/<task>__<hash>/ into
    <job>/trajectory/Run <N>/ after the first finalize pass, so any re-run of
    finalize must search both or it silently grades nothing.
    """
    found = []
    seen = set()

    def _add(p):
        if not p.is_dir() or not matches(p):
            return
        resolved = p.resolve()
        if resolved in seen:
            return
        seen.add(resolved)
        found.append(p)

    for p in sorted(job_dir.iterdir()):
        if p.name not in RESERVED_DIRS:
            _add(p)

    trajectory = job_dir / "trajectory"
    if trajectory.is_dir():
        for p in sorted(trajectory.iterdir()):
            # Two shapes: the older trajectory/Run <N>/, and the current
            # trajectory/<model>/Run <N>/. Descending one extra level covers
            # both, and _add() ignores anything that is not a trial.
            _add(p)
            if p.is_dir():
                for q in sorted(p.iterdir()):
                    _add(q)

    return found

def _pytest_version_from_task(task_path: Path) -> str | None:
    dockerfile = task_path / "tests" / "Dockerfile"
    if not dockerfile.is_file():
        return None
    match = PYTEST_VER_RE.search(dockerfile.read_text(encoding="utf-8", errors="replace"))
    return match.group(1) if match else None


def _reward_scalar_01(trial_dir: Path) -> float | None:
    for candidate in ("reward_raw.json", "reward.json"):
        path = trial_dir / "verifier" / candidate
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        value = data.get("reward") if isinstance(data, dict) else None
        if isinstance(value, (int, float)):
            return float(value) / 100.0 if candidate == "reward.json" and abs(value) > 1 else float(value)
    for candidate in ("reward_raw.txt", "reward.txt"):
        path = trial_dir / "verifier" / candidate
        if not path.is_file():
            continue
        try:
            value = float(path.read_text(encoding="utf-8").strip())
        except ValueError:
            continue
        return value / 100.0 if candidate == "reward.txt" and abs(value) > 1 else value
    return None


def _task_path_from_trial(trial_dir: Path) -> Path | None:
    cfg = trial_dir / "config.json"
    if not cfg.is_file():
        return None
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    task_ref = data.get("task", {})
    path = task_ref.get("path") or task_ref.get("_path")
    return Path(path) if path else None


def _normalize_one(trial_dir: Path, *, force: bool, quiet: bool) -> str:
    ctrf_path = trial_dir / "verifier" / "ctrf.json"
    if not ctrf_path.is_file():
        return "no-ctrf"
    try:
        data = json.loads(ctrf_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return f"parse-error: {exc}"
    results = data.get("results")
    if not isinstance(results, dict):
        return "no-results-key"
    summary = results.setdefault("summary", {})
    if not force and "overall_score" in summary and results.get("tool", {}).get("name") == TARGET_TOOL_NAME:
        return "skipped (already normalized)"

    task_path = _task_path_from_trial(trial_dir)
    pytest_ver = _pytest_version_from_task(task_path) if task_path else None
    tool = results.setdefault("tool", {})
    tool["name"] = TARGET_TOOL_NAME
    if pytest_ver:
        tool["version"] = pytest_ver
    elif "version" in tool:
        pass
    else:
        tool["version"] = "unknown"

    reward = _reward_scalar_01(trial_dir)
    if reward is not None:
        summary["overall_score"] = round(reward, 4)
        summary["weighted_percentage"] = round(reward * 100.0, 4)
    for stray in ("start", "stop"):
        if summary.get(stray) == 0:
            summary.pop(stray, None)

    for test in results.get("tests", []):
        if isinstance(test, dict):
            test.pop("message", None)

    ctrf_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    if not quiet:
        return (
            f"normalized (tool={TARGET_TOOL_NAME}/{tool.get('version', '?')} "
            f"overall_score={summary.get('overall_score')} pct={summary.get('weighted_percentage')})"
        )
    return "ok"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jobs_dir", help="Job directory (contains per-trial subdirs)")
    parser.add_argument("--force", action="store_true", help="Re-normalize even if overall_score already present")
    parser.add_argument("-q", "--quiet", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.jobs_dir)
    if not root.is_dir():
        print(f"[normalize_ctrf] not a directory: {root}", file=sys.stderr)
        return 2

    # rewardkit-graded trials have no ctrf.json; derive one from
    # reward-details.json so every downstream step sees the same input.
    for trial in _discover_trials(
        root,
        lambda p: not (p / "verifier" / "ctrf.json").is_file() and has_rewardkit_details(p),
    ):
        ctrf = synthesize_ctrf(trial)
        if ctrf is not None:
            (trial / "verifier" / "ctrf.json").write_text(json.dumps(ctrf, indent=2) + "\n", encoding="utf-8")
            if not args.quiet:
                print(f"[normalize_ctrf] {trial.name}: ctrf.json synthesized from rewardkit reward-details.json")

    trial_dirs = _discover_trials(root, lambda p: (p / "verifier" / "ctrf.json").is_file())
    if not trial_dirs:
        if not args.quiet:
            print(f"[normalize_ctrf] no trial dirs with verifier/ctrf.json under {root}")
        return 0

    normalized = skipped = errored = 0
    for trial in trial_dirs:
        outcome = _normalize_one(trial, force=args.force, quiet=args.quiet)
        if outcome.startswith("skipped"):
            skipped += 1
        elif outcome.startswith("normalized") or outcome == "ok":
            normalized += 1
        else:
            errored += 1
        if not args.quiet:
            print(f"[normalize_ctrf] {trial.name}: {outcome}")

    if not args.quiet:
        print(f"[normalize_ctrf] {root.name}: {normalized} normalized, {skipped} skipped, {errored} errored")
    return 0 if errored == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
