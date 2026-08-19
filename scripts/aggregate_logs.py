#!/usr/bin/env python3
"""Copy every log a Harbor run produced into <job_dir>/logs/, one flat tree.

Usage: aggregate_logs.py <job_dir> [--force] [--quiet]

The canonical harbor layout is scattered across many nested files
(<trial>/trial.log, <trial>/agent/claude-code.txt, <trial>/verifier/*.txt,
<trial>/judge_response.txt, ...). This walks the job dir and mirrors each of
those into a single `logs/` subtree that survives archiving and is greppable
in one pass. Existing copies are only overwritten when the source is newer
than the destination, so successive calls during a live run stay cheap.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bundle_layout as layout  # noqa: E402

# Files copied from each trial dir. Each entry is (source glob relative to
# trial dir, destination filename relative to logs/<trial>/). Sources that do
# not exist are silently skipped so partial (mid-run) trials are handled.
TRIAL_SOURCES: list[tuple[str, str]] = [
    ("trial.log", "trial.log"),
    ("result.json", "result.json"),
    ("config.json", "trial-config.json"),
    ("report.json", "report.json"),
    ("judge_response.txt", "judge-response.txt"),
    ("agent/claude-code.txt", "agent-stream.txt"),
    ("verifier/test-stdout.txt", "verifier-stdout.txt"),
    ("verifier/test-stderr.txt", "verifier-stderr.txt"),
    ("verifier/reward.txt", "verifier-reward.txt"),
    ("verifier/reward.json", "verifier-reward.json"),
    ("verifier/reward_raw.txt", "verifier-reward-raw.txt"),
    ("verifier/reward_raw.json", "verifier-reward-raw.json"),
    ("verifier/ctrf.json", "verifier-ctrf.json"),
    ("artifacts/manifest.json", "artifacts-manifest.json"),
]

JOB_SOURCES: list[tuple[str, str]] = [
    ("job.log", "job.log"),
    ("config.json", "job-config.json"),
    ("lock.json", "job-lock.json"),
    ("result.json", "job-result.json"),
    ("pass_summary.json", "pass-summary.json"),
]


def _copy_if_newer(src: Path, dst: Path, force: bool) -> str:
    if not src.exists() or not src.is_file():
        return "missing"
    if dst.exists() and not force:
        try:
            if dst.stat().st_mtime >= src.stat().st_mtime:
                return "unchanged"
        except OSError:
            pass
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return "copied"


def _iter_trial_dirs(job_dir: Path):
    # Only trials still sitting at the job root. Once reshape_trajectories.py
    # has relocated them into trajectory/<model>/Run <N>/ it deletes this
    # mirror on purpose -- every file in it is a byte-identical copy of one
    # inside the run -- so re-mirroring them here would put the duplication
    # straight back.
    for entry in sorted(job_dir.iterdir()):
        if not entry.is_dir() or entry.name in ("logs", "trajectory"):
            continue
        if not (entry / "config.json").exists() and not (entry / "trial.log").exists():
            continue
        yield entry


def _write_index(logs_dir: Path, job_dir: Path, trial_names: list[str]) -> None:
    lines: list[str] = []
    lines.append(f"# Logs index for {job_dir.name}")
    lines.append("")
    lines.append("Aggregated by aggregate_logs.py. Sources are the canonical harbor files")
    lines.append("under this job dir; this tree is a flat mirror for grep and archiving.")
    lines.append("")
    lines.append("## Job-level")
    lines.append("")
    for _, dst_name in JOB_SOURCES:
        dst = logs_dir / dst_name
        if dst.exists():
            lines.append(f"- `{dst_name}` — {dst.stat().st_size} bytes")
    for wrapper_name in ("wrapper.log", "bridge.log", "finalize.log"):
        dst = logs_dir / wrapper_name
        if dst.exists():
            lines.append(f"- `{wrapper_name}` — {dst.stat().st_size} bytes")
    lines.append("")
    lines.append("## Trials")
    lines.append("")
    for trial_name in trial_names:
        trial_logs = logs_dir / trial_name
        if not trial_logs.exists():
            continue
        files = sorted(f.name for f in trial_logs.iterdir() if f.is_file())
        lines.append(f"### {trial_name}")
        lines.append("")
        for name in files:
            size = (trial_logs / name).stat().st_size
            lines.append(f"- `{trial_name}/{name}` — {size} bytes")
        lines.append("")
    (logs_dir / "INDEX.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def aggregate(job_dir: Path, *, force: bool, quiet: bool) -> int:
    if not job_dir.exists() or not job_dir.is_dir():
        print(f"[aggregate_logs] error: not a directory: {job_dir}", file=sys.stderr)
        return 2

    logs_dir = job_dir / "logs"
    logs_dir.mkdir(exist_ok=True)

    n_copied = 0
    n_unchanged = 0

    for src_rel, dst_name in JOB_SOURCES:
        # Resolved rather than joined: once a bundle is reshaped these live in
        # trajectory/<model>/, and a flat join would quietly mirror nothing.
        src = layout.job_file(job_dir, src_rel) or (job_dir / src_rel)
        status = _copy_if_newer(src, logs_dir / dst_name, force)
        if status == "copied":
            n_copied += 1
        elif status == "unchanged":
            n_unchanged += 1

    trial_names: list[str] = []
    for trial_dir in _iter_trial_dirs(job_dir):
        trial_names.append(trial_dir.name)
        for src_rel, dst_name in TRIAL_SOURCES:
            status = _copy_if_newer(
                trial_dir / src_rel,
                logs_dir / trial_dir.name / dst_name,
                force,
            )
            if status == "copied":
                n_copied += 1
            elif status == "unchanged":
                n_unchanged += 1

    _write_index(logs_dir, job_dir, trial_names)

    if not quiet:
        print(
            f"[aggregate_logs] {job_dir.name}: {n_copied} copied, "
            f"{n_unchanged} unchanged, {len(trial_names)} trials -> {logs_dir}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job_dir", type=Path, help="Path to a job directory under Output/")
    parser.add_argument("--force", action="store_true", help="Recopy even if unchanged")
    parser.add_argument("-q", "--quiet", action="store_true")
    args = parser.parse_args(argv)
    return aggregate(args.job_dir, force=args.force, quiet=args.quiet)


if __name__ == "__main__":
    raise SystemExit(main())
