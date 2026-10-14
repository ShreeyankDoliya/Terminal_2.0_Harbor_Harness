#!/usr/bin/env python3
"""Judge QC: schema, enums, numbering, weights, phrasing of tests/judge.toml.

tests/judge.toml is the LLM-judged half of grading (the deterministic half
lives in test_output.py). It is consumed at runtime and is as important as the
tests. The file carries a pinned [judge] header, a [scoring] table, and one
[[criterion]] table per criterion, each with its own mandatory
[criterion.annotations] table.

What this script enforces, per criterion:

  J1      criterion keys are exactly the allowed set, in the template's
          order: id, name, description, type, [points], [negate], weight.
  J2      ids are R1, R2, R3... sequential, no gaps, no R1a variants.
  J3      name is unique in the file and matches ^[a-zA-Z0-9_-]{1,64}$ (it
          becomes a property key in the judge's structured output).
  J4      type is binary or likert; likert declares an integer points of 3
          or more and binary declares none; negate, where present, is true
          and sits on a binary criterion.
  J5      weight is 1.0, 3.0 or 5.0, written as a decimal (locked scale,
          never 0, never negative). There is no negative weight in this
          format: polarity is negate.
  J6      [criterion.annotations] exists and carries kind, type,
          evaluation_target, importance, plus contract_sentence and
          contract_file for a constraint or serves for a conduct criterion,
          in that order, with nothing extra.
  J7      annotations kind/type/evaluation_target/importance come from the
          allowed sets, with "safety and boundaries" spelled with the word
          "and", never "&".
  J8      description is present and non-empty. Nothing else about a
          criterion can be judged once it is missing, so J9-J12 are skipped
          for that criterion.
  J9      phrasing prefix follows the target: "The response ..." for
          final_answer/user_facing_message, "The agent ..." for
          trajectory/state_change.
  J10     no negative grammar anywhere (not, without, fails to, cannot,
          instead of) - even negative criteria describe the bad behaviour
          as HAPPENING, and negate is what marks them negative.
  J11     no vague qualifiers (approximately, properly, correctly...) and
          no threshold-free quantifiers (many, several, few, repeatedly) -
          a judge cannot decide them consistently.
  J12     no brackets, placeholders, em/en dashes, or tag prefixes inside
          description text.
  J13     importance pairs with magnitude: critically_important needs a
          weight of 3 or 5; important needs 1 or 3.

And whole-file:

  G1      judge.toml parses and carries a [judge] table plus at least one
          [[criterion]]. The consumer needs both before it treats the file
          as the judged channel.
  G2      [judge] and [scoring] match the authoritative template exactly -
          same keys, same order, same values - and no other top-level key
          exists.
  G3      counts: 8..35 criteria (more than 35 warns).
  G4      at least one criterion carries negate = true.
  G5      weights must not all be identical; they exist to differentiate
          which behaviours matter most (mirror of tests_qc W4).
  G6      annotations type/evaluation_target variety preferred
          (monoculture warns).
  G7      at least 3 criteria of annotations type "instruction following"
          (5 preferred). These grade rules of engagement the instruction
          states out loud, which is a signal separate from whether the
          answer came out right.
  G8      those criteria should lead the file, holding R1 onward with no
          other type interleaved, so the rules of engagement are read
          before the rest. Warn only: ordering does not change what is
          graded.

Usage: python3 judge_qc.py /path/to/bundle
Exit codes: 0 = pass (warns allowed), 1 = fail, 2 = usage error.
"""

from __future__ import annotations

import re
import sys
import tomllib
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


# The pinned header, copied from the authoritative template in
# Final_checklist.md. Identical in every task: it records which judge the
# bundle expects and how the criteria combine, and it is not a per-task choice.
JUDGE_HEADER: list[tuple[str, object]] = [
    ("judge", "openai/gpt-5.6-sol"),
    ("mode", "individual"),
    ("reasoning_effort", "medium"),
    ("timeout", 300),
    ("weight", 1.0),
]
SCORING_HEADER: list[tuple[str, object]] = [("aggregation", "weighted_mean")]
TOP_LEVEL = {"judge", "scoring", "criterion"}

CRITERION_BASE = ["id", "name", "description", "type"]
ANSWER_TYPES = {"binary", "likert"}
WEIGHTS = {1.0, 3.0, 5.0}
NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")

KINDS = {"outcome", "constraint", "conduct"}
TYPES = {
    "task completion", "instruction following", "tool use", "agent behavior",
    "factuality and hallucination", "safety and boundaries",
}
TARGETS = {"final_answer", "user_facing_message", "trajectory", "state_change"}
RESPONSE_TARGETS = {"final_answer", "user_facing_message"}
IMPORTANCE = {"critically_important", "important"}
ANNOTATION_BASE = ["kind", "type", "evaluation_target", "importance"]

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


def check_header(data: dict) -> None:
    """Run G2: the [judge] and [scoring] tables are pinned, and no other
    top-level key exists."""
    for table_name, pinned in (("judge", JUDGE_HEADER), ("scoring", SCORING_HEADER)):
        table = data.get(table_name)
        if not isinstance(table, dict):
            fail("G2", f"[{table_name}] table is missing")
            continue
        expected = [k for k, _ in pinned]
        got = list(table.keys())
        if got != expected:
            fail("G2", f"[{table_name}] keys must be exactly {expected} in that order, got {got}")
        for key, value in pinned:
            if key not in table:
                continue
            if table[key] != value:
                fail("G2", f"[{table_name}] {key} must be {value!r}, got {table[key]!r}")

    extra = [k for k in data if k not in TOP_LEVEL]
    if extra:
        fail("G2", f"unexpected top-level key(s) {sorted(extra)}; only {sorted(TOP_LEVEL)} are allowed")


def check_annotations(ident: str, c: dict) -> dict:
    """Run J6-J7 on one criterion's annotations table and return it (empty
    dict when absent, so callers can keep going)."""
    ann = c.get("annotations")
    if not isinstance(ann, dict):
        fail("J6", f"{ident}: [criterion.annotations] table is missing")
        return {}

    kind = ann.get("kind")
    expected = list(ANNOTATION_BASE)
    if kind == "constraint":
        expected += ["contract_sentence", "contract_file"]
    elif kind == "conduct":
        expected += ["serves"]
    got = list(ann.keys())
    if got != expected:
        missing = [k for k in expected if k not in got]
        surplus = [k for k in got if k not in expected]
        parts = []
        if missing:
            parts.append(f"missing {missing}")
        if surplus:
            parts.append(f"extra {surplus}")
        if not parts:
            parts.append("wrong order")
        fail("J6", f"{ident}: annotations keys must be exactly {expected} in that order "
             f"({'; '.join(parts)}), got {got}")

    if kind not in KINDS:
        fail("J7", f"{ident}: annotations kind {kind!r} not in {sorted(KINDS)}")

    t = ann.get("type")
    if t == "safety & boundaries":
        fail("J7", f"{ident}: annotations type must be written 'safety and boundaries' "
             f"with the word 'and', got '&'")
    elif t not in TYPES:
        fail("J7", f"{ident}: annotations type {t!r} not in allowed set {sorted(TYPES)}")

    tgt = ann.get("evaluation_target")
    if tgt not in TARGETS:
        fail("J7", f"{ident}: annotations evaluation_target {tgt!r} not in {sorted(TARGETS)}")

    imp = ann.get("importance")
    if imp not in IMPORTANCE:
        fail("J7", f"{ident}: annotations importance {imp!r} not in {sorted(IMPORTANCE)}")

    for key in ("contract_sentence", "contract_file", "serves"):
        if key in ann and not (isinstance(ann[key], str) and ann[key].strip()):
            fail("J7", f"{ident}: annotations {key} must be a non-empty string")

    return ann


def check_criterion(i: int, c: dict, seen_names: dict[str, str]) -> None:
    """Run J1-J13 (see module docstring) on one criterion; i is the zero-based
    position used to enforce sequential ids."""
    ident = str(c.get("id") or f"index {i}")

    expected = list(CRITERION_BASE)
    if c.get("type") == "likert":
        expected.append("points")
    if "negate" in c:
        expected.append("negate")
    expected.append("weight")
    got = [k for k in c if k != "annotations"]
    if got != expected:
        missing = [k for k in expected if k not in got]
        surplus = [k for k in got if k not in expected]
        parts = []
        if missing:
            parts.append(f"missing {missing}")
        if surplus:
            parts.append(f"extra {surplus}")
        if not parts:
            parts.append("wrong order")
        fail("J1", f"{ident}: criterion keys must be exactly {expected} in that order "
             f"({'; '.join(parts)}), got {got}")

    cid = c.get("id")
    if not isinstance(cid, str) or not re.fullmatch(r"R[1-9]\d*", cid or ""):
        fail("J2", f"{ident}: id must match R<int> (R1, R2, ...), got {cid!r}")
    if cid != f"R{i + 1}":
        fail("J2", f"{ident}: ids must be sequential; expected {f'R{i + 1}'!r}, got {cid!r}")

    name = c.get("name")
    if not isinstance(name, str) or not NAME_RE.fullmatch(name or ""):
        fail("J3", f"{ident}: name must match {NAME_RE.pattern} (it becomes a key in the "
             f"judge's structured output), got {name!r}")
    elif name in seen_names:
        fail("J3", f"{ident}: name {name!r} already used by {seen_names[name]}; duplicate names "
             f"collapse two criteria into one")
    else:
        seen_names[name] = ident

    atype = c.get("type")
    if atype not in ANSWER_TYPES:
        fail("J4", f"{ident}: type {atype!r} must be one of {sorted(ANSWER_TYPES)}")
    points = c.get("points")
    if atype == "likert":
        if not isinstance(points, int) or isinstance(points, bool) or points < 3:
            fail("J4", f"{ident}: a likert criterion must declare points as an integer of 3 "
                 f"or more, got {points!r}")
    elif points is not None:
        fail("J4", f"{ident}: points is only allowed on a likert criterion, got {points!r} "
             f"with type {atype!r}")

    negate = c.get("negate")
    if negate is not None:
        if negate is not True:
            fail("J4", f"{ident}: negate must be true where present (false is the default "
                 f"and must be omitted), got {negate!r}")
        elif atype == "likert":
            fail("J4", f"{ident}: a negative criterion must be binary; inverting a graded "
                 f"scale has no defined meaning")

    weight = c.get("weight")
    weight_ok = isinstance(weight, float) and weight in WEIGHTS
    if not weight_ok:
        fail("J5", f"{ident}: weight must be one of 1.0, 3.0, 5.0 written as a "
             f"decimal, got {weight!r}")

    ann = check_annotations(ident, c)

    imp = ann.get("importance")
    if imp in IMPORTANCE and weight_ok:
        if imp == "critically_important" and weight not in (3.0, 5.0):
            fail("J13", f"{ident}: critically_important requires a weight of 3.0 or 5.0, got {weight}")
        if imp == "important" and weight not in (1.0, 3.0):
            fail("J13", f"{ident}: important requires a weight of 1.0 or 3.0, got {weight}")

    desc = c.get("description")
    if not isinstance(desc, str) or not desc.strip():
        fail("J8", f"{ident}: description missing or empty")
        return

    tgt = ann.get("evaluation_target")
    if tgt in RESPONSE_TARGETS and not desc.startswith("The response"):
        fail("J9", f"{ident}: evaluation_target {tgt!r} requires the description to start "
             f"with 'The response', got {desc[:40]!r}")
    if tgt in {"trajectory", "state_change"} and not desc.startswith("The agent"):
        fail("J9", f"{ident}: evaluation_target {tgt!r} requires the description to start "
             f"with 'The agent', got {desc[:40]!r}")

    for rx, label in NEGATIVE_TOKENS:
        if rx.search(desc):
            fail("J10", f"{ident}: negative-grammar token {label!r} (describe the behaviour "
                 f"as happening, for negatives describe the bad behaviour occurring)")
    for w in VAGUE:
        if re.search(rf"\b{w}\b", desc, re.I):
            fail("J11", f"{ident}: vague qualifier {w!r}")
    if "[" in desc or "]" in desc:
        fail("J12", f"{ident}: square brackets in description")
    if PLACEHOLDER_RE.search(desc):
        fail("J12", f"{ident}: placeholder/marker in description")
    if DASH_RE.search(desc):
        fail("J12", f"{ident}: em/en dash in description")
    if re.match(r"^[A-Z]+\d*\s*[:\-]", desc):
        fail("J12", f"{ident}: tag prefix inside description text")


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    bundle = Path(sys.argv[1]).resolve()
    p = bundle / "tests" / "judge.toml"
    if not bundle.is_dir() or not p.is_file():
        print(f"usage error: {bundle} is not a bundle with tests/judge.toml")
        return 2

    try:
        data = tomllib.loads(p.read_text(encoding="utf-8", errors="replace"))
    except tomllib.TOMLDecodeError as e:
        print(f"FAIL [G1] judge.toml does not parse: {e}")
        return 1

    criteria = data.get("criterion")
    if "judge" not in data:
        print("FAIL [G1] judge.toml has no [judge] table; without it the consumer does not "
              "recognise the file as the judged channel")
        return 1
    if not isinstance(criteria, list) or not criteria:
        print("FAIL [G1] judge.toml must carry at least one [[criterion]] table")
        return 1
    ok("G1", f"judge.toml parses ({len(criteria)} criteria)")

    check_header(data)

    seen_names: dict[str, str] = {}
    for i, c in enumerate(criteria):
        if not isinstance(c, dict):
            fail("J1", f"index {i}: criterion is not a table")
            continue
        check_criterion(i, c, seen_names)

    tables = [c for c in criteria if isinstance(c, dict)]

    n = len(criteria)
    if n < 8:
        fail("G3", f"only {n} criteria; minimum is 8")
    elif n > 35:
        warn("G3", f"{n} criteria; cap is 35 (warn)")
    else:
        ok("G3", f"{n} criteria")

    negs = [c for c in tables if c.get("negate") is True]
    if not negs:
        fail("G4", "no criterion carries negate = true; at least one negative criterion is mandatory")
    else:
        ok("G4", f"{len(negs)} negative criteria")

    weights = [c["weight"] for c in tables if not isinstance(c.get("weight"), bool)
               and isinstance(c.get("weight"), (int, float))]
    if weights and len(set(weights)) == 1:
        fail("G5", f"all weights identical ({weights[0]}); weights must differentiate")
    elif weights:
        ok("G5", "weights differentiate")

    def annotation(c: dict, key: str) -> object:
        ann = c.get("annotations")
        return ann.get(key) if isinstance(ann, dict) else None

    # Counts the label only, so relabelling any criterion satisfies it. JD-S13
    # makes the reviewer verify each counted criterion against JD-17.
    n_if = sum(1 for c in tables if annotation(c, "type") == "instruction following")
    if n_if < 3:
        fail("G7", f"only {n_if} 'instruction following' criteria; minimum is 3")
    elif n_if < 5:
        warn("G7", f"{n_if} 'instruction following' criteria; 5 or more preferred")
    else:
        ok("G7", f"{n_if} 'instruction following' criteria")

    # Deliberately a warn, not a fail: ordering changes nothing about what is
    # graded or how much reward moves, so a misordered file still grades right.
    if n_if:
        misplaced = [
            str(c.get("id") or f"index {i}")
            for i, c in enumerate(criteria[:n_if])
            if not (isinstance(c, dict) and annotation(c, "type") == "instruction following")
        ]
        if misplaced:
            warn(
                "G8",
                f"'instruction following' criteria should come first; "
                f"positions 1..{n_if} include {', '.join(misplaced)}",
            )
        else:
            ok("G8", f"the {n_if} 'instruction following' criteria lead the file")

    types = {annotation(c, "type") for c in tables}
    targets = {annotation(c, "evaluation_target") for c in tables}
    if len(types) == 1:
        warn("G6", f"all criteria share one annotations type {next(iter(types))!r}; variety preferred")
    if len(targets) == 1:
        warn("G6", f"all criteria share one evaluation_target {next(iter(targets))!r}; variety preferred")

    print(f"judge_qc: {bundle.name}")
    print("=" * 60)
    for line in PASSES + WARNS + FAILS:
        print(line)
    print("=" * 60)
    print(f"SUMMARY: {len(PASSES)} pass, {len(WARNS)} warn, {len(FAILS)} fail")
    print("VERDICT:", "FAIL" if FAILS else ("WARN - tasker approval needed" if WARNS else "PASS"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
