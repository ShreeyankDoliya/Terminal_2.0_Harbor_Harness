#!/usr/bin/env python3
"""Rescale Harbor trial rewards from [-1, 1] to [-100, 100].

For every ``<jobs_dir>/<trial_name>/verifier/reward.{txt,json}``:
    * Copies the original to ``reward_raw.{txt,json}`` (once; idempotent).
    * Overwrites the primary files with the value * 100.

Idempotency contract: presence of ``reward_raw.txt`` in a trial's verifier dir
means that trial has already been rescaled; the script leaves it alone.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

logger = logging.getLogger("rescale_rewards")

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



def _rescale_value(raw: float) -> float:
    scaled = raw * 100.0
    if scaled > 100.0:
        scaled = 100.0
    if scaled < -100.0:
        scaled = -100.0
    return round(scaled, 4)


def _rescale_trial(verifier_dir: Path) -> str:
    reward_txt = verifier_dir / "reward.txt"
    reward_json = verifier_dir / "reward.json"
    backup_txt = verifier_dir / "reward_raw.txt"
    backup_json = verifier_dir / "reward_raw.json"

    # Either backup marks a rescaled trial: verifiers that write only
    # reward.json (rewardkit) never get a reward_raw.txt.
    if backup_txt.exists() or backup_json.exists():
        return "skipped (already rescaled)"
    if not reward_txt.exists() and not reward_json.exists():
        return "skipped (no reward files)"

    raw_scalar: float | None = None
    raw_dict: dict | None = None
    if reward_json.exists():
        raw_dict = json.loads(reward_json.read_text())
        primary = raw_dict.get("reward")
        if isinstance(primary, (int, float)):
            raw_scalar = float(primary)
    if raw_scalar is None and reward_txt.exists():
        raw_scalar = float(reward_txt.read_text().strip())

    if raw_scalar is None:
        return "skipped (no scalar reward found)"

    if reward_txt.exists():
        backup_txt.write_text(reward_txt.read_text())
    if reward_json.exists():
        backup_json.write_text(reward_json.read_text())

    scaled_scalar = _rescale_value(raw_scalar)
    reward_txt.write_text(f"{scaled_scalar}\n")

    if raw_dict is not None:
        scaled_dict = {
            k: (_rescale_value(float(v)) if isinstance(v, (int, float)) else v)
            for k, v in raw_dict.items()
        }
        reward_json.write_text(json.dumps(scaled_dict, indent=2) + "\n")
    else:
        reward_json.write_text(json.dumps({"reward": scaled_scalar}, indent=2) + "\n")

    return f"rescaled {raw_scalar:.4f} -> {scaled_scalar}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jobs_dir", type=Path, help="Path to a specific job dir (contains trial subdirs)")
    parser.add_argument("--quiet", "-q", action="store_true", help="Suppress per-trial log lines")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.WARNING if args.quiet else logging.INFO,
        format="[rescale_rewards] %(message)s",
    )

    jobs_dir: Path = args.jobs_dir.resolve()
    if not jobs_dir.is_dir():
        logger.error("not a directory: %s", jobs_dir)
        return 2

    trial_dirs = _discover_trials(jobs_dir, lambda p: (p / "verifier").is_dir())
    if not trial_dirs:
        logger.warning("no trial subdirs with verifier/ found under %s", jobs_dir)
        return 0

    for trial in trial_dirs:
        outcome = _rescale_trial(trial / "verifier")
        logger.info("%s: %s", trial.name, outcome)
    return 0


if __name__ == "__main__":
    sys.exit(main())
