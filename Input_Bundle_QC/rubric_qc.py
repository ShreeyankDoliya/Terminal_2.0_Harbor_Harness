#!/usr/bin/env python3
"""Rubric QC: schema, enums, numbering, weights, phrasing of tests/rubric.json.

The rubric is the LLM-judged half of grading (the deterministic half lives in
test_output.py). It is consumed at runtime and is as important as the tests.
Each criterion is one JSON object with exactly 7 fields.

What this script enforces:

  E0      rubric.json parses to a non-empty array of objects.
  E1      exactly the 7 fields: number, criterion, is_positive, type,
          evaluation_target, importance, score.
  E2      numbers are R1, R2, R3... sequential, no gaps, no R1a variants.
  E3      type is one of the 6 allowed values, with "safety and boundaries"
          spelled with the word "and", never "&".
  E4      evaluation_target: final_answer, user_facing_message, trajectory,
          or state_change.
  E5      importance: critically_important or important.
  E6      score is an integer from {1, 3, 5, -1, -3, -5} (locked scale).
  E7      is_positive is a boolean and matches the score's sign.
  E8      criterion text is present and non-empty. Nothing else about an
          entry can be judged once it is missing, so E9-E12 are skipped
          for that entry.
  E9      phrasing prefix follows the target: "The response ..." for
          final_answer/user_facing_message, "The agent ..." for
          trajectory/state_change.
  E10     no negative grammar anywhere (not, without, fails to, cannot,
          instead of) - even negative criteria describe the bad behaviour
          as HAPPENING; the negative score does the punishing.
  E11     no vague qualifiers (approximately, properly, correctly...) and
          no threshold-free quantifiers (many, several, few, repeatedly) -
          a judge cannot decide them consistently.
  E12     no brackets, placeholders, em/en dashes, or tag prefixes inside
          criterion text.
  E13     importance pairs with magnitude: critically_important needs
          |score| 3 or 5; important needs |score| 1 or 3.
  N1-N3   counts: 8..35 criteria, at least one negative, type/target
          variety preferred (monoculture warns).
  N4      scores must not all be identical; they exist to differentiate
          which behaviours matter most (mirror of tests_qc W4).
  N5      at least 3 criteria of type "instruction following" (5 preferred).
          These grade rules of engagement the instruction states out loud,
          which is a signal separate from whether the answer came out right.
  N6      those criteria should lead the file, holding R1 onward with no other
          type interleaved, so the rules of engagement are read before the
          rest. Warn only: ordering does not change what is graded.

Usage: python3 rubric_qc.py /path/to/bundle
Exit codes: 0 = pass (warns allowed), 1 = fail, 2 = usage error.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

FAILS: list[str] = []
WARNS: list[str] = []
PASSES: list[str] = []


def fail(check: str, msg: str) -> None:
    FAILS.append(f"FAIL [{check}] {msg}")


def warn(check: str, msg: str) -> None:
    WARNS.append(f"WARN [{check}] {msg}")


def ok(check: str, msg: str) -> None:
    PASSES.append(f"pass [{check}] {msg}")


FIELDS = ["number", "criterion", "is_positive", "type", "evaluation_target", "importance", "score"]
TYPES = {
    "task completion", "instruction following", "tool use", "agent behavior",
    "factuality and hallucination", "safety and boundaries",
}
TARGETS = {"final_answer", "user_facing_message", "trajectory", "state_change"}
RESPONSE_TARGETS = {"final_answer", "user_facing_message"}
IMPORTANCE = {"critically_important", "important"}
SCORES = {1, 3, 5, -1, -3, -5}

NEGATIVE_TOKENS = [
    (re.compile(r"\bnot\b", re.I), "not"),
    (re.compile(r"\bwithout\b", re.I), "without"),
    (re.compile(r"\bfails? to\b", re.I), "fails to"),
    (re.compile(r"\bcannot\b", re.I), "cannot"),
    (re.compile(r"\binstead of\b", re.I), "instead of"),
]
VAGUE = [
    "approximately", "around", "about", "roughly", "mostly", "typically",
    "often", "properly", "correctly", "clearly", "adequately",
    # Threshold-free quantifiers: a judge has no way to decide how many is
    # enough, so two judges reach different verdicts on the same transcript.
    # Criteria must state counts ("at least five") instead.
    # "some" is deliberately NOT scripted (too many legitimate uses); the MD
    # gate judges it in context.
    "many", "several", "few", "repeatedly",
]
DASH_RE = re.compile("[\u2013\u2014]")
PLACEHOLDER_RE = re.compile(r"\{\{.*?\}\}|<[A-Z_]+>|\bTODO\b|\bFIXME\b")


def check_entry(i: int, c: dict) -> None:
    """Run E1-E13 (see module docstring) on one rubric criterion; i is the
    zero-based position used to enforce sequential numbering."""
    ident = c.get("number", f"index {i}")

    got = list(c.keys())
    if sorted(got) != sorted(FIELDS):
        missing = set(FIELDS) - set(got)
        extra = set(got) - set(FIELDS)
        parts = []
        if missing:
            parts.append(f"missing {sorted(missing)}")
        if extra:
            parts.append(f"extra {sorted(extra)}")
        fail("E1", f"{ident}: fields must be exactly the 7 required ({'; '.join(parts)})")

    num = c.get("number")
    if not isinstance(num, str) or not re.fullmatch(r"R[1-9]\d*", num or ""):
        fail("E2", f"{ident}: number must match R<int> (R1, R2, ...), got {num!r}")
    expected = f"R{i + 1}"
    if num != expected:
        fail("E2", f"{ident}: numbering must be sequential; expected {expected}, got {num!r}")

    t = c.get("type")
    if t == "safety & boundaries":
        fail("E3", f"{ident}: type must be written 'safety and boundaries' with the word 'and', got '&'")
    elif t not in TYPES:
        fail("E3", f"{ident}: type {t!r} not in allowed set {sorted(TYPES)}")

    tgt = c.get("evaluation_target")
    if tgt not in TARGETS:
        fail("E4", f"{ident}: evaluation_target {tgt!r} not in {sorted(TARGETS)}")

    imp = c.get("importance")
    if imp not in IMPORTANCE:
        fail("E5", f"{ident}: importance {imp!r} not in {sorted(IMPORTANCE)}")

    score = c.get("score")
    if not isinstance(score, int) or isinstance(score, bool) or score not in SCORES:
        fail("E6", f"{ident}: score must be one of {sorted(SCORES)}, got {score!r}")

    # E13: importance <-> score magnitude pairing (tasker decision, fail):
    # critically_important -> |score| in {3, 5}; important -> |score| in {1, 3}.
    if imp in IMPORTANCE and isinstance(score, int) and not isinstance(score, bool) and score in SCORES:
        mag = abs(score)
        if imp == "critically_important" and mag not in (3, 5):
            fail("E13", f"{ident}: critically_important requires |score| of 3 or 5, got {score}")
        if imp == "important" and mag not in (1, 3):
            fail("E13", f"{ident}: important requires |score| of 1 or 3, got {score}")

    pos = c.get("is_positive")
    if not isinstance(pos, bool):
        fail("E7", f"{ident}: is_positive must be a boolean, got {pos!r}")
    elif isinstance(score, int) and not isinstance(score, bool) and score in SCORES:
        if pos and score < 0:
            fail("E7", f"{ident}: is_positive true but score {score} is negative")
        if not pos and score > 0:
            fail("E7", f"{ident}: is_positive false but score {score} is positive")

    crit = c.get("criterion")
    if not isinstance(crit, str) or not crit.strip():
        fail("E8", f"{ident}: criterion missing or empty")
        return

    if tgt in RESPONSE_TARGETS and not crit.startswith("The response"):
        fail("E9", f"{ident}: evaluation_target {tgt!r} requires the criterion to start "
             f"with 'The response', got {crit[:40]!r}")
    if tgt in {"trajectory", "state_change"} and not crit.startswith("The agent"):
        fail("E9", f"{ident}: evaluation_target {tgt!r} requires the criterion to start "
             f"with 'The agent', got {crit[:40]!r}")

    for rx, label in NEGATIVE_TOKENS:
        if rx.search(crit):
            fail("E10", f"{ident}: negative-grammar token {label!r} (describe the behaviour "
                 f"as happening, for negatives describe the bad behaviour occurring)")
    for w in VAGUE:
        if re.search(rf"\b{w}\b", crit, re.I):
            fail("E11", f"{ident}: vague qualifier {w!r}")
    if "[" in crit or "]" in crit:
        fail("E12", f"{ident}: square brackets in criterion")
    if PLACEHOLDER_RE.search(crit):
        fail("E12", f"{ident}: placeholder/marker in criterion")
    if DASH_RE.search(crit):
        fail("E12", f"{ident}: em/en dash in criterion")
    if re.match(r"^[A-Z]+\d*\s*[:\-]", crit):
        fail("E12", f"{ident}: tag prefix inside criterion text")


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    bundle = Path(sys.argv[1]).resolve()
    p = bundle / "tests" / "rubric.json"
    if not bundle.is_dir() or not p.is_file():
        print(f"usage error: {bundle} is not a bundle with tests/rubric.json")
        return 2

    try:
        data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError as e:
        print(f"FAIL [E0] rubric.json does not parse: {e}")
        return 1
    if not isinstance(data, list) or not data:
        print("FAIL [E0] rubric.json must be a non-empty JSON array")
        return 1
    ok("E0", f"rubric.json parses ({len(data)} criteria)")

    for i, c in enumerate(data):
        if not isinstance(c, dict):
            fail("E1", f"index {i}: entry is not an object")
            continue
        check_entry(i, c)

    n = len(data)
    if n < 8:
        fail("N1", f"only {n} criteria; minimum is 8")
    elif n > 35:
        warn("N1", f"{n} criteria; cap is 35 (warn)")
    else:
        ok("N1", f"{n} criteria")

    negs = [c for c in data if isinstance(c, dict) and c.get("is_positive") is False]
    if not negs:
        fail("N2", "no negative criterion; at least one is mandatory")
    else:
        ok("N2", f"{len(negs)} negative criteria")

    scores = [c.get("score") for c in data if isinstance(c, dict) and isinstance(c.get("score"), int)]
    if scores and len(set(scores)) == 1:
        fail("N4", f"all scores identical ({scores[0]}); scores must differentiate")
    elif scores:
        ok("N4", "scores differentiate")

    # Counts the label only, so relabelling any criterion satisfies it. RB-S12
    # makes the reviewer verify each counted criterion against RB-17.
    n_if = sum(1 for c in data if isinstance(c, dict) and c.get("type") == "instruction following")
    if n_if < 3:
        fail("N5", f"only {n_if} 'instruction following' criteria; minimum is 3")
    elif n_if < 5:
        warn("N5", f"{n_if} 'instruction following' criteria; 5 or more preferred")
    else:
        ok("N5", f"{n_if} 'instruction following' criteria")

    # Deliberately a warn, not a fail: ordering changes nothing about what is
    # graded or how much reward moves, so a misordered rubric is still correct.
    if n_if:
        misplaced = [
            str(c.get("number") or f"index {i}")
            for i, c in enumerate(data[:n_if])
            if not (isinstance(c, dict) and c.get("type") == "instruction following")
        ]
        if misplaced:
            warn(
                "N6",
                f"'instruction following' criteria should come first; "
                f"positions 1..{n_if} include {', '.join(misplaced)}",
            )
        else:
            ok("N6", f"the {n_if} 'instruction following' criteria lead the file")

    types = {c.get("type") for c in data if isinstance(c, dict)}
    targets = {c.get("evaluation_target") for c in data if isinstance(c, dict)}
    if len(types) == 1:
        warn("N3", f"all criteria share one type {next(iter(types))!r}; variety preferred")
    if len(targets) == 1:
        warn("N3", f"all criteria share one evaluation_target {next(iter(targets))!r}; variety preferred")

    print(f"rubric_qc: {bundle.name}")
    print("=" * 60)
    for line in PASSES + WARNS + FAILS:
        print(line)
    print("=" * 60)
    print(f"SUMMARY: {len(PASSES)} pass, {len(WARNS)} warn, {len(FAILS)} fail")
    print("VERDICT:", "FAIL" if FAILS else ("WARN - tasker approval needed" if WARNS else "PASS"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
