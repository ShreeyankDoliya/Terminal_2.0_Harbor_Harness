#!/usr/bin/env python3
"""Attribute reasoning output to thinking_tokens where the provider reports none.

Anthropic returns reasoning as ``thinking`` content blocks and counts them in
``metrics.extra.output_tokens_details.thinking_tokens``, so an Opus trajectory
carries a real per-step figure. Z.ai's Anthropic-compatible endpoint returns
reasoning in ``reasoning_content`` -- an OpenAI-shaped field -- and leaves the
Anthropic usage counter at zero. Harbor reads the counter, so a GLM trajectory
records 0 thinking tokens on every step while carrying hundreds of kilobytes of
reasoning text.

Nothing is mis-billed by this: the reasoning is inside ``completion_tokens`` on
every step measured, so cost reporting is already correct. What is lost is the
split between reasoning and answer, which makes GLM look as though it does no
reasoning at all next to Opus.

This fills the gap from the text that is present, and says so. Two rules keep
the estimate honest:

  * a provider-reported non-zero value is never overwritten;
  * an estimate is capped at the step's own ``completion_tokens``, since
    reasoning cannot exceed the output actually billed for that step.

Every touched entry gains ``thinking_tokens_source``, so a reader can tell a
counted value from an estimated one. Entries the provider did report are
labelled too, rather than left ambiguous.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

#: Rough characters-per-token for reasoning prose. Deliberately conservative:
#: under-attributing is safer than claiming more reasoning than was billed.
CHARS_PER_TOKEN = 4
PROVIDER = "provider"
ESTIMATED = "estimated_from_reasoning_content"


def _reasoning_chars(node: dict) -> int:
    """Total reasoning_content length anywhere beneath a step."""
    total = 0
    stack = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            rc = cur.get("reasoning_content")
            if isinstance(rc, str):
                total += len(rc)
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return total


def backfill_step(step: dict) -> int | None:
    """Return the estimate written for this step, or None if nothing changed."""
    metrics = step.get("metrics")
    if not isinstance(metrics, dict):
        return None
    extra = metrics.get("extra")
    if not isinstance(extra, dict):
        return None
    details = extra.get("output_tokens_details")
    if not isinstance(details, dict):
        return None

    current = details.get("thinking_tokens")
    if isinstance(current, int) and current > 0:
        # The provider counted it. Label the source and leave the value alone.
        details.setdefault("thinking_tokens_source", PROVIDER)
        return None

    chars = _reasoning_chars(step)
    if chars <= 0:
        return None

    estimate = max(1, chars // CHARS_PER_TOKEN)
    completion = metrics.get("completion_tokens")
    if isinstance(completion, int) and completion > 0:
        estimate = min(estimate, completion)

    details["thinking_tokens"] = estimate
    details["thinking_tokens_source"] = ESTIMATED
    return estimate


def backfill_file(path: Path, dry_run: bool) -> tuple[int, int]:
    """(steps updated, tokens attributed) for one trajectory.json."""
    try:
        doc = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return (0, 0)
    steps = doc.get("steps")
    if not isinstance(steps, list):
        return (0, 0)

    updated = attributed = 0
    for step in steps:
        if not isinstance(step, dict):
            continue
        got = backfill_step(step)
        if got is not None:
            updated += 1
            attributed += got

    if updated and not dry_run:
        # Roll the per-step estimates into the run total so the two agree.
        final = doc.get("final_metrics")
        if isinstance(final, dict):
            final["total_thinking_tokens"] = sum(
                (s.get("metrics", {}).get("extra", {})
                  .get("output_tokens_details", {}) or {}).get("thinking_tokens", 0)
                for s in steps if isinstance(s, dict))
            final["total_thinking_tokens_source"] = ESTIMATED
        path.write_text(json.dumps(doc, indent=2) + "\n")
    return (updated, attributed)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", type=Path, help="directory to walk for trajectory.json")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    files = touched = steps = tokens = 0
    for p in sorted(a.root.rglob("agent/trajectory.json")):
        files += 1
        u, t = backfill_file(p, a.dry_run)
        if u:
            touched += 1
            steps += u
            tokens += t
    verb = "would attribute" if a.dry_run else "attributed"
    print(f"  scanned {files} trajectory file(s); {verb} {tokens:,} thinking "
          f"token(s) across {steps} step(s) in {touched} file(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
