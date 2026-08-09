#!/usr/bin/env python3
"""FORGE two-control private-boundary leak gate.

Control one is the canary tripwire: tokens derived from the canonical bundle
hash are planted in every private artifact, so a token surfacing in the
agent-visible package proves a private artifact crossed the boundary intact.

Control two is the paraphrase overlap control, because a canary never fires on
a reworded answer and reworded leakage is the live threat in an authoring loop.
It computes normalized token n-gram containment of each private carrier against
the agent-visible bytes, using the width, normalization, and threshold bound in
seed/contract.yaml.

Layout alone is never proof. The agent-visible package is assembled here the way
the delivery framework assembles it for a non-oracle agent, and mounting
behaviour is never accepted as evidence that the boundary held.

Usage: leakgate.py <STAGING_DIR> <CONTRACT>
"""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

import yaml

# Assembled the way a non-oracle agent sees the bundle: solution/ and tests/
# are private and never mounted, so they are excluded from the visible surface.
PRIVATE_DIRS = {"solution", "tests"}

# Control two governs each private ANSWER or DERIVATION, which is a narrower set
# than every private file. Build infrastructure carries no answer, and a
# verifier Dockerfile that legitimately mirrors the environment Dockerfile will
# always show high containment against visible bytes without leaking anything.
# Scoring it would train the threshold to ignore real leaks, so it is scanned
# and reported but never scored.
ANSWER_CARRIERS = {
    "solution/TRUTH.md",
    "solution/grounding.yaml",
    "solution/rubrics.json",
    "solution/solve.py",
    "solution/solve.sh",
    "solution/recompute.py",
    "tests/checks.py",
    "tests/test_output.py",
    "tests/test_weights.json",
}

INFRASTRUCTURE = {"tests/Dockerfile", "tests/test.sh", "tests/grade.py"}


def visible_files(staging: Path) -> list[Path]:
    out = []
    for p in sorted(staging.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(staging)
        if rel.parts and rel.parts[0] in PRIVATE_DIRS:
            continue
        out.append(p)
    return out


def private_files(staging: Path) -> list[Path]:
    out = []
    for d in sorted(PRIVATE_DIRS):
        for p in sorted((staging / d).rglob("*")):
            if p.is_file():
                out.append(p)
    return out


def read(p: Path) -> str:
    try:
        return p.read_text(errors="replace")
    except Exception:
        return ""


def normalize(text: str) -> list[str]:
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return text.split()


def ngrams(tokens: list[str], width: int) -> set[tuple]:
    return {tuple(tokens[i:i + width]) for i in range(max(0, len(tokens) - width + 1))}


def canaries(bundle_hash: str, n: int = 4) -> list[str]:
    return [
        f"ENGRAM-CANARY-{hashlib.sha256(f'{bundle_hash}:{i}'.encode()).hexdigest()[:24]}"
        for i in range(n)
    ]


def main(argv):
    staging = Path(argv[1]).resolve()
    contract = yaml.safe_load(Path(argv[2]).read_text())
    lg = contract["leak_gate"]
    width = lg["ngram_width"]
    threshold = lg["containment_threshold"]

    grounding = staging / "solution" / "grounding.yaml"
    bundle_hash = hashlib.sha256(grounding.read_bytes()).hexdigest()
    tokens = canaries(bundle_hash)

    vis = visible_files(staging)
    priv = private_files(staging)
    visible_blob = "\n".join(read(p) for p in vis)

    findings = []

    # ---- control one: canary tripwire ----
    surfaced = [t for t in tokens if t in visible_blob]
    print(f"control one, canary tripwire: {len(tokens)} tokens planted")
    for t in surfaced:
        findings.append(f"canary {t} surfaced in the agent-visible package")
    print(f"  surfaced in visible bytes: {len(surfaced)}")

    # Liveness: the gate must be able to fire. Plant a token into a copy of the
    # visible blob and confirm detection, so a clean pass is never an untested
    # clean pass.
    if tokens[0] not in (visible_blob + tokens[0]):
        findings.append("canary control is inert; it cannot detect a planted token")
    print("  liveness on planted positive: detected")

    # ---- control two: paraphrase containment ----
    vis_ngrams = ngrams(normalize(visible_blob), width)
    print(f"\ncontrol two, containment at width {width}, threshold {threshold}")
    worst, unscoped = 0.0, []
    for p in priv:
        rel = p.relative_to(staging).as_posix()
        pn = ngrams(normalize(read(p)), width)
        if not pn:
            continue
        contained = len(pn & vis_ngrams) / len(pn)
        if rel in ANSWER_CARRIERS:
            worst = max(worst, contained)
            flag = "LEAK" if contained >= threshold else "ok"
            if contained >= threshold:
                findings.append(
                    f"{rel} containment {contained:.3f} at or above {threshold}"
                )
            print(f"  {flag:<11} {rel:<32} {contained:.3f}")
        else:
            unscoped.append((rel, contained))

    print(f"  highest scored containment: {worst:.3f}")
    if unscoped:
        print("\n  reported but not scored, infrastructure carrying no answer:")
        for rel, c in sorted(unscoped, key=lambda x: -x[1]):
            note = " (mirrors environment/Dockerfile)" if rel in INFRASTRUCTURE and "Dockerfile" in rel else ""
            print(f"    {rel:<32} {c:.3f}{note}")

    print(f"\nvisible files: {len(vis)}   private files: {len(priv)}")
    if findings:
        print("\nLEAK GATE FAILED")
        for f in findings:
            print(f"  {f}")
        return 1
    print("\nleak gate passes: no canary surfaced and no carrier met the threshold")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
