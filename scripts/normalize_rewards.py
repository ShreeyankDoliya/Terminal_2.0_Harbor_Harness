"""Give every trial a ``reward.json``, derived from its ``reward.txt``.

Harbor accepts either file, and each task's own ``test.sh`` decides which to
write — so the shape of the output directory varies by task. Of the sample
tasks, ``atrx-vep-crispr`` writes both, while ``batched-eval-parity`` and
``finite-field-generator-recovery`` write only ``reward.txt``. Anything reading
job output then needs two code paths, and a consumer that looks only for
``reward.json`` silently sees nothing for two thirds of the corpus.

This normalises after the fact: for every ``verifier/reward.txt`` with no
sibling ``reward.json``, write ``{"reward": <float>}``.

Two rules make this safe:

  * **Derived, never invented.** The value always comes from ``reward.txt``,
    parsed the same way Harbor's ``_parse_reward_text`` parses it. Harbor
    prefers ``reward.json`` when both exist, so a value invented here would
    silently override the real score on any re-read.
  * **Never overwrite.** An existing ``reward.json`` is left alone, including
    when it disagrees with the text file — that disagreement is the task's own
    business and is reported, not resolved.

Usage::

    python3 scripts/normalize_rewards.py jobs/
    python3 scripts/normalize_rewards.py jobs/ --dry-run
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REWARD_TXT = "reward.txt"
REWARD_JSON = "reward.json"


class RewardParseError(ValueError):
    """reward.txt held something that is not a number."""


def parse_reward_text(path: Path) -> float:
    """Parse a reward.txt the way Harbor's verifier does.

    Harbor calls ``float()`` on the whole file, so a trailing newline is fine
    but stray text is not — and we must fail the same way it would rather than
    guess.
    """
    raw = path.read_text()
    if not raw.strip():
        raise RewardParseError(f"{path} is empty")
    try:
        return float(raw)
    except (TypeError, ValueError) as exc:
        raise RewardParseError(f"{path} is not a number: {raw!r}") from exc


def find_verifier_dirs(root: Path) -> list[Path]:
    """Every directory holding a reward.txt, at any depth.

    Multi-step trials nest them under ``steps/<name>/verifier/``, so this walks
    rather than globbing a fixed depth.
    """
    return sorted({p.parent for p in root.rglob(REWARD_TXT)})


def normalize(root: Path, *, dry_run: bool = False) -> dict[str, list[str]]:
    """Write a derived reward.json wherever one is missing.

    Returns a report keyed by outcome: ``written``, ``present``, ``mismatch``,
    ``failed``.
    """
    report: dict[str, list[str]] = {
        "written": [],
        "present": [],
        "mismatch": [],
        "failed": [],
    }

    for verifier_dir in find_verifier_dirs(root):
        txt = verifier_dir / REWARD_TXT
        js = verifier_dir / REWARD_JSON

        try:
            value = parse_reward_text(txt)
        except RewardParseError as exc:
            report["failed"].append(f"{txt}: {exc}")
            continue

        if js.exists():
            # Leave it alone, but say so if it disagrees — Harbor would use the
            # JSON, so a mismatch means the .txt is not the effective score.
            try:
                existing = json.loads(js.read_text()).get("reward")
                if existing is not None and float(existing) != value:
                    report["mismatch"].append(
                        f"{js}: json={existing} but txt={value} (json wins in Harbor)"
                    )
                else:
                    report["present"].append(str(js))
            except (ValueError, TypeError, AttributeError) as exc:
                report["failed"].append(f"{js}: unreadable ({exc})")
            continue

        if not dry_run:
            js.write_text(json.dumps({"reward": value}) + "\n")
        report["written"].append(f"{js} -> {{\"reward\": {value}}}")

    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="normalize_rewards.py",
        description="Give every trial a reward.json derived from its reward.txt.",
    )
    parser.add_argument("root", type=Path, help="Directory to walk (e.g. jobs/)")
    parser.add_argument(
        "--dry-run", action="store_true", help="Report what would change, write nothing."
    )
    parser.add_argument("--quiet", action="store_true", help="Only report problems.")
    args = parser.parse_args(argv)

    if not args.root.is_dir():
        print(f"not a directory: {args.root}", file=sys.stderr)
        return 2

    report = normalize(args.root, dry_run=args.dry_run)

    verb = "would write" if args.dry_run else "wrote"
    if not args.quiet:
        for line in report["written"]:
            print(f"  {verb} {line}")
        if report["present"]:
            print(f"  {len(report['present'])} already had reward.json")
    for line in report["mismatch"]:
        print(f"  MISMATCH {line}", file=sys.stderr)
    for line in report["failed"]:
        print(f"  FAILED   {line}", file=sys.stderr)

    print(
        f"reward.json: {len(report['written'])} {verb}, "
        f"{len(report['present'])} already present, "
        f"{len(report['mismatch'])} mismatched, {len(report['failed'])} failed"
    )
    # A parse failure means a trial has an unusable reward — worth a non-zero
    # exit so CI notices. A mismatch is the task's business, not an error here.
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
