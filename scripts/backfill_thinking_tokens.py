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

This fills the gap from three sources, in order of preference:

  * ``metrics.extra.output_tokens_details.thinking_tokens`` on a step -- a
    provider-reported non-zero value is never overwritten;
  * ``reasoning_content`` text in the trajectory step (Z.ai shape) -- an
    estimate capped at the step's ``completion_tokens``;
  * ``thinking_blocks`` inside ``agent/completions/*.json`` sibling to the
    trajectory (Anthropic shape). Anthropic returns a cryptographic
    ``signature`` on each block even when the ``thinking`` text is redacted,
    so the presence of extended thinking is provable per completion. Visible
    text chars yield a token estimate; when text is redacted (signature only)
    the count of signed blocks is still recorded so a reader can tell that
    thinking ran even without a token figure. build_deliverables.py drops the
    completions directory when it packages the bundle, so this pass must run
    on the raw run tree (finalize_outputs.sh step 4.5/5 does).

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
COMPLETIONS_TEXT = "estimated_from_completions_thinking_blocks"
COMPLETIONS_SIGNATURE = "provider_signature_only"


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


def _completions_summary(traj_path: Path) -> dict | None:
    """Aggregate thinking evidence from sibling ``agent/completions/*.json``.

    Returns ``{"chars": int, "signatures": int}`` or ``None`` when the sibling
    directory does not exist or carries no thinking evidence."""
    comp_dir = traj_path.parent / "completions"
    if not comp_dir.is_dir():
        return None
    chars = signatures = 0
    for cp in sorted(comp_dir.glob("*.json")):
        try:
            data = json.loads(cp.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        resp = data.get("response") or {}
        for ch in resp.get("choices") or []:
            if not isinstance(ch, dict):
                continue
            msg = ch.get("message") or {}
            for tb in msg.get("thinking_blocks") or []:
                if not isinstance(tb, dict):
                    continue
                if tb.get("signature"):
                    signatures += 1
                t = tb.get("thinking")
                if isinstance(t, str):
                    chars += len(t)
    if not signatures and not chars:
        return None
    return {"chars": chars, "signatures": signatures}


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


def backfill_file(path: Path, dry_run: bool) -> tuple[int, int, int]:
    """(steps_updated, tokens_attributed, signatures_found) for one trajectory."""
    try:
        doc = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return (0, 0, 0)
    steps = doc.get("steps")
    if not isinstance(steps, list):
        return (0, 0, 0)

    updated = attributed = 0
    for step in steps:
        if not isinstance(step, dict):
            continue
        got = backfill_step(step)
        if got is not None:
            updated += 1
            attributed += got

    dirty = updated > 0
    final = doc.get("final_metrics")

    # Per-step Z.ai rollup: sum step estimates into the run total so they agree.
    if dirty and isinstance(final, dict):
        final["total_thinking_tokens"] = sum(
            (s.get("metrics", {}).get("extra", {})
              .get("output_tokens_details", {}) or {}).get("thinking_tokens", 0)
            for s in steps if isinstance(s, dict))
        final["total_thinking_tokens_source"] = ESTIMATED

    # Anthropic-shaped completions log sits next to trajectory.json until
    # build_deliverables.py drops it. Signature proves thinking ran even when
    # the returned text is redacted; visible text yields a char-based estimate.
    summary = _completions_summary(path)
    signatures = summary["signatures"] if summary else 0
    if summary:
        if not isinstance(final, dict):
            final = {}
            doc["final_metrics"] = final
        final["extended_thinking_blocks_with_signature"] = summary["signatures"]
        source = final.get("total_thinking_tokens_source")
        if summary["chars"] > 0 and source != PROVIDER:
            est = max(1, summary["chars"] // CHARS_PER_TOKEN)
            cap = final.get("total_completion_tokens")
            if isinstance(cap, int) and cap > 0:
                est = min(est, cap)
            base = final.get("total_thinking_tokens") or 0
            final["total_thinking_tokens"] = base + est
            final["total_thinking_tokens_source"] = COMPLETIONS_TEXT
            attributed += est
        elif summary["signatures"] > 0 and source not in (PROVIDER, ESTIMATED, COMPLETIONS_TEXT):
            final.setdefault("total_thinking_tokens", 0)
            final["total_thinking_tokens_source"] = COMPLETIONS_SIGNATURE
        dirty = True

    if dirty and not dry_run:
        path.write_text(json.dumps(doc, indent=2) + "\n")
    return (updated, attributed, signatures)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", type=Path, help="directory to walk for trajectory.json")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    files = touched = steps = tokens = signatures = 0
    for p in sorted(a.root.rglob("agent/trajectory.json")):
        files += 1
        u, t, sig = backfill_file(p, a.dry_run)
        if u or sig:
            touched += 1
            steps += u
            tokens += t
            signatures += sig
    verb = "would attribute" if a.dry_run else "attributed"
    print(f"  scanned {files} trajectory file(s); {verb} {tokens:,} thinking "
          f"token(s) across {steps} step(s) in {touched} file(s); "
          f"{signatures:,} thinking block signature(s) recorded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
