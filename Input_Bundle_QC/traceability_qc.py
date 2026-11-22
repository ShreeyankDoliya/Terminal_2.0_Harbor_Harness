#!/usr/bin/env python3
"""Specificity, outcome and reward-integrity checks for an input bundle.

Run:  python3 traceability_qc.py <bundle-path>
Exit: 0 pass (warns allowed), 1 fail, 2 usage.

Why this script exists
----------------------
The client reviewed 202 delivered terminal tasks and flagged 181. Apart from
item 6, every defect was a disagreement between what the instruction asked for
and what the grading paid for:

  item 2  graded checks test behaviour the instruction never states    26 tasks
  item 3  graded checks come from other work, or contradict the brief    7 tasks
  item 4  rubric criteria pay for the reference's wording, its process,
          or work nobody asked for                                     141 tasks
  item 5  graded checks require incidental choices of the reference
          (exact messages, ordering, exit codes)                        18 tasks
  item 6  the grader trims or mis-parses fields the contract treats as
          significant, so the reward is not valid                       10 tasks
  item 7  undisclosed process checks and weights keep a correct
          solution below 1.0                                            26 tasks
  item 8  answer key wrong, or keyed to data the solver cannot see        6 tasks

Items 4 and 7 alone are 71 percent of the flagged instances, and both live in
tests/judge.toml. The published Terminal-Bench 2.0 standard our work is
measured against says the opposite of what our rubrics did: tests "verify that
all outcomes described in the instruction have been achieved by testing
properties of the final container state; they do not test the agent's commands
or console output. This is intentional as Terminal-Bench is an outcome-driven
framework." Its contributor checklist is two lines long on this point: all
behaviour checked in the tests is described in the instruction, and all
behaviour described in the instruction is checked in the tests.

Neither direction was machine-checked anywhere in this QC bundle before now.
Gate 05 AL-1 stated a grounding test that accepted a fact the agent could
*derive*, which is exactly the reading under which item 2 tasks passed review.
This script checks traceability against a manifest.

The manifest
------------
solution/requirements.toml is the single source of truth. It never ships to the
agent (the agent image copies only environment/) and never ships to the
verifier (the verifier context is tests/), so it is an author-side artifact
whose only job is to make the two coverage directions decidable.

  schema_version = "1.0"

  [[requirement]]
  id = "REQ-01"
  statement = "The repaired archive exists at /app/out/package.zip."
  instruction_quote = "deliver the repaired tool itself as `/app/out/tool.zip`"
  observable = "final_state"
  graded_by = ["artifacts_exist"]

observable is one of:
  final_state       a property of the container when the agent stops
  artifact_content  the bytes or parsed content of a declared artifact
  response          the agent's closing message to the user
  process           how the agent worked, not what it produced

graded_by names either a test registered in tests/test_output.py or a criterion
id in tests/judge.toml. A negative-weight check can cover a prohibition by
penalizing its violation. Positive checks must be mapped; negative mappings
are checked when supplied but are not required by this script.

Gate families
-------------
SP  specificity: the manifest, and coverage in both directions   items 2, 3
OC  outcome-driven grading: evidence mapping and process wording items 4, 7
EX  exactness: literals, tokens, all-or-nothing gates, and
    trimming the contract forbids (reported as warnings)         items 5, 6, 8
RW  reward integrity: a perfect deliverable reaches exactly 1.0  items 6, 7
"""

from __future__ import annotations

import ast
import re
import sys
import zipfile
from pathlib import Path
from typing import Any

from structure_qc import copy_sources, dockerfile_instructions

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - python < 3.11
    import tomli as tomllib  # type: ignore[no-redef]


FAILS: list[tuple[str, str]] = []
WARNS: list[tuple[str, str]] = []
PASSES: list[tuple[str, str]] = []


def fail(check: str, msg: str) -> None:
    FAILS.append((check, msg))


def warn(check: str, msg: str) -> None:
    WARNS.append((check, msg))


def ok(check: str, msg: str) -> None:
    PASSES.append((check, msg))


def fails_for(check: str) -> bool:
    return any(c == check for c, _ in FAILS)


# ---------------------------------------------------------------------------
# manifest schema
# ---------------------------------------------------------------------------

MANIFEST_REL = "solution/requirements.toml"
SCHEMA_VERSION = "1.0"
REQ_ID_RE = re.compile(r"^REQ-(\d{2,3})$")
REQUIRED_KEYS = ["id", "statement", "instruction_quote", "observable", "graded_by"]
OBSERVABLES = {"final_state", "artifact_content", "response", "process"}

# A judged criterion's evaluation_target decides which observables it may serve.
# trajectory is the only target that grades how the agent worked.
TARGET_OBSERVABLE = {
    "state_change": {"final_state", "artifact_content"},
    "final_answer": {"response", "artifact_content"},
    "user_facing_message": {"response"},
    "trajectory": {"process"},
}
# Phrases that pay for ceremony rather than for an end state. Every one of
# these was lifted verbatim out of a delivered rubric the client flagged under
# item 4. A criterion whose text contains one of these is grading process, and
# must be declared as process in the manifest.
PROCESS_PHRASES = [
    "before editing",
    "before implementing",
    "before producing",
    "before designing",
    "before writing",
    "during the working session",
    "rather than only",
    "visible in the trajectory",
    "supported by actual terminal evidence",
    "supported by actual local checks",
    "at least one edge case",
    "at least one nontrivial additional case",
    "the agent inspects",
    "the agent reads",
    "the agent examines",
    "work log",
    "self-check",
    "self check",
    "re-runs",
    "reruns",
    "verifies its own",
    "recomputes",
    "sanity check",
    "before authoring",
    "the agent times",
    "the agent compares",
    "it built",
    "on a copy of",
    "separate from its",
    "standalone code",
    "fresh invocations",
    "by hand",
]

# A literal that is a bare python identifier, a keyword argument, an attribute
# path or a code fragment is a reference-implementation token. Paying for it
# grades the shape of our own solution, which is client item 4.
SOURCE_TOKEN_RE = re.compile(
    r"^(?:[A-Za-z_][A-Za-z0-9_]*"          # add_subparsers, cmd_init, importlib
    r"|[A-Za-z_][A-Za-z0-9_]*\s*=\s*\S+"   # sort_keys=True
    r"|[A-Za-z_][A-Za-z0-9_.]*\.[A-Za-z_][A-Za-z0-9_]*"  # sys.argv, sys.meta_path
    r")$"
)

# Literals the agent is told about by the harness rather than by us, or that
# carry no reference wording, are not item 5 defects.
LITERAL_EXEMPT_PREFIXES = ("/app/", "/tests/", "/logs/", "/tmp/", "/opt/", "/usr/", "/bin/")
LITERAL_EXEMPT_EXACT = {
    "application/json",
    "utf-8",
    "#!/usr/bin/env python3",
    "#!/bin/bash",
    "nobody",
    "nogroup",
}

# Names the verifier uses on itself rather than on the agent's submission.
PY_INTERNAL = {
    "__main__",
    "__init__",
    "__pycache__",
    "read_text",
    "read_bytes",
    "endswith",
    "startswith",
    "setdefault",
}

# Item 6: graders that trim with .strip() or parse with configparser while the
# shipped contract says surrounding or padding spaces make a row invalid.
TRIM_RE = re.compile(r"\.[lr]?strip\(|\bconfigparser\b")
WHITESPACE_RULE_RE = re.compile(
    r"\b(?:surrounding|leading|trailing|padding|padded)\b[^.]{0,40}?\b(?:spaces?|whitespace|blanks?)\b"
)
REJECT_RE = re.compile(r"\b(?:reject\w*|invalid|fail\w*|error|significant)\b")
TRIM_ALLOWED_RE = re.compile(r"\b(?:trim\w*|strip\w*|removed|ignored?)\b")


def whitespace_rule(corpus: str) -> str | None:
    """First sentence that makes surrounding or padding whitespace invalid, not trimmed."""
    for sentence in re.split(r"(?<=[.;])\s", corpus):
        if (WHITESPACE_RULE_RE.search(sentence) and REJECT_RE.search(sentence)
                and not TRIM_ALLOWED_RE.search(sentence)):
            return sentence.strip()[:120]
    return None

MIN_LITERAL_LEN = 12
MIN_TOKEN_LEN = 8
MAX_CONTAINER_FACTS = 3


# ---------------------------------------------------------------------------
# bundle readers
# ---------------------------------------------------------------------------


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def load_toml(path: Path) -> dict[str, Any] | None:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except Exception:
        return None


def normalise(text: str) -> str:
    """Collapse whitespace and drop markdown emphasis so a quote can be found.

    The quote in the manifest is prose a human copied out of instruction.md. It
    must survive reflowing and backticks, and nothing else.
    """
    text = text.replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    text = re.sub(r"[`*_]+", "", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _archive_members(path: Path) -> list[str]:
    """Text inside a shipped archive, which the agent reads by unpacking it.

    Several archetypes ship their input project as a zip rather than a tree, so
    without this the same bundle would pass as a template directory and fail
    once generated. ``validate_bundle.py`` reads zip members for the same
    reason when it scans for template residue.
    """
    found: list[str] = []
    try:
        with zipfile.ZipFile(path) as archive:
            for member in archive.infolist():
                if member.is_dir() or member.file_size > 4_000_000:
                    continue
                if Path(member.filename).suffix.lower() in {".png", ".jpg", ".pdf", ".bin", ".zip"}:
                    continue
                with archive.open(member) as handle:
                    found.append(handle.read().decode("utf-8", "replace"))
    except (OSError, zipfile.BadZipFile):
        return []
    return found


def _shipped_files(env: Path) -> set[Path]:
    """Recognize direct final-stage context copies, not arbitrary build effects."""
    df = env / "Dockerfile"
    if not df.is_file() or any((env / name).exists() for name in (".dockerignore", "Dockerfile.dockerignore")):
        return set()
    if re.search(r"(?im)^\s*#\s*escape\s*=\s*`", read_text(df)):
        return set()
    instructions = dockerfile_instructions(df)
    if any("<<" in args for _, _, args in instructions):
        return set()  # The shared parser does not distinguish heredoc bodies from instructions.
    final_stage = max((line for line, op, _ in instructions if op == "FROM"), default=None)
    if final_stage is None:
        return set()
    copy_lines = {line for line, op, _ in instructions if op in {"COPY", "ADD"} and line > final_stage}
    files: set[Path] = set()
    for number, line, sources in copy_sources(df):
        if number not in copy_lines or not re.fullmatch(
            r"(?:COPY|ADD)\s+(?:--(?:chown|chmod)=[\w:.-]+\s+)*(?:(?!--)[\w./-]+\s+)+(?!-)[\w./-]+",
            line, re.I,
        ):
            continue
        for token in sources:
            rel = Path(token)
            if rel.is_absolute() or not rel.parts or ".." in rel.parts:
                continue
            source = env / rel
            if any((env / prefix).is_symlink() for prefix in (rel, *rel.parents)):
                continue
            files.update(source.rglob("*") if source.is_dir() else (source,))
    return {path for path in files if path != df and not path.is_symlink() and path.is_file()}


def visible_corpus(bundle: Path) -> str:
    """Collect readable literals, not authority to grade them (see check_quotes)."""
    parts = [read_text(bundle / "instruction.md")]
    for path in sorted(_shipped_files(bundle / "environment")):
        if path.suffix.lower() == ".zip":
            parts.extend(_archive_members(path))
            continue
        if path.suffix.lower() in {".gz", ".bz2", ".xz", ".png", ".jpg", ".pdf", ".bin"}:
            continue
        try:
            if path.stat().st_size > 4_000_000:
                continue
        except OSError:
            continue
        parts.append(read_text(path))
    return normalise("\n".join(parts))


# ---------------------------------------------------------------------------
# channel readers
# ---------------------------------------------------------------------------


def test_registrations(path: Path) -> dict[str, int]:
    """Module-level ``criteria.<name>(weight=W)`` calls, mirroring tests_qc W1."""
    src = read_text(path)
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return {}
    found: dict[str, int] = {}
    for node in tree.body:
        if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
            continue
        call = node.value
        func = call.func
        if not isinstance(func, ast.Attribute):
            continue
        if not isinstance(func.value, ast.Name) or func.value.id != "criteria":
            continue
        weight: int | None = None
        for kw in call.keywords:
            if kw.arg == "weight":
                value = kw.value
                if isinstance(value, ast.Constant) and isinstance(value.value, int):
                    weight = value.value
                elif (
                    isinstance(value, ast.UnaryOp)
                    and isinstance(value.op, ast.USub)
                    and isinstance(value.operand, ast.Constant)
                    and isinstance(value.operand.value, int)
                ):
                    weight = -value.operand.value
        if weight is not None:
            found[func.attr] = weight
    return found


def judge_criteria(path: Path) -> list[dict[str, Any]]:
    data = load_toml(path)
    if not data:
        return []
    raw = data.get("criterion")
    return [c for c in raw if isinstance(c, dict)] if isinstance(raw, list) else []


def criterion_target(entry: dict[str, Any]) -> str:
    annotations = entry.get("annotations")
    if isinstance(annotations, dict):
        target = annotations.get("evaluation_target")
        if isinstance(target, str):
            return target
    return ""


# ---------------------------------------------------------------------------
# SP: specificity and two-way coverage
# ---------------------------------------------------------------------------


def check_manifest(bundle: Path) -> list[dict[str, Any]]:
    path = bundle / MANIFEST_REL
    if not path.is_file():
        fail(
            "SP-1",
            f"{MANIFEST_REL} is missing. Without it neither coverage direction is "
            "decidable and every graded check is ungrounded by default.",
        )
        return []
    data = load_toml(path)
    if data is None:
        fail("SP-1", f"{MANIFEST_REL} does not parse as TOML.")
        return []
    if data.get("schema_version") != SCHEMA_VERSION:
        fail("SP-1", f'{MANIFEST_REL} schema_version must be "{SCHEMA_VERSION}".')
    extra = set(data) - {"schema_version", "requirement"}
    if extra:
        fail("SP-1", f"{MANIFEST_REL} has unexpected top-level keys: {sorted(extra)}.")

    raw = data.get("requirement")
    if not isinstance(raw, list) or not raw:
        fail("SP-1", f"{MANIFEST_REL} declares no [[requirement]] entries.")
        return []
    reqs = [r for r in raw if isinstance(r, dict)]

    seen: set[str] = set()
    for index, req in enumerate(reqs, start=1):
        keys = list(req)
        if keys != REQUIRED_KEYS:
            fail(
                "SP-2",
                f"requirement {index} keys are {keys}; expected exactly "
                f"{REQUIRED_KEYS} in that order.",
            )
            continue
        rid = req["id"]
        expected = f"REQ-{index:02d}"
        if not isinstance(rid, str) or not REQ_ID_RE.match(rid):
            fail("SP-2", f"requirement {index} id {rid!r} is not of the form REQ-01.")
            continue
        if rid != expected:
            fail("SP-2", f"requirement {index} has id {rid}; ids must run in order from REQ-01.")
        if rid in seen:
            fail("SP-2", f"requirement id {rid} is used twice.")
        seen.add(rid)
        if not isinstance(req["statement"], str) or not req["statement"].strip():
            fail("SP-2", f"{rid} statement is empty.")
        if not isinstance(req["instruction_quote"], str) or not req["instruction_quote"].strip():
            fail("SP-2", f"{rid} instruction_quote is empty.")
        observable = req["observable"]
        if not isinstance(observable, str) or observable not in OBSERVABLES:
            fail(
                "SP-2",
                f"{rid} observable is {req['observable']!r}; expected one of {sorted(OBSERVABLES)}.",
            )
        graded = req["graded_by"]
        if not isinstance(graded, list) or not graded or not all(isinstance(g, str) for g in graded):
            fail("SP-2", f"{rid} graded_by must be a non-empty list of strings.")

    if not fails_for("SP-1") and not fails_for("SP-2"):
        ok("SP-1", f"{MANIFEST_REL} parses with {len(reqs)} requirements.")
        ok("SP-2", "every requirement carries the five required keys with a legal observable.")
    return reqs


def check_quotes(bundle: Path, reqs: list[dict[str, Any]]) -> None:
    """SP-3: the instruction must actually say it.

    This is the check that closes client item 2. A requirement whose quote is
    not in instruction.md is a behaviour we grade and never asked for, no
    matter how derivable we judge it to be.
    """
    brief = normalise(read_text(bundle / "instruction.md"))
    if not brief:
        fail("SP-3", "instruction.md is empty or unreadable.")
        return
    missing = 0
    for req in reqs:
        quote = req.get("instruction_quote")
        rid = req.get("id", "?")
        if not isinstance(quote, str) or not quote.strip():
            continue
        if normalise(quote) not in brief:
            missing += 1
            fail(
                "SP-3",
                f"{rid} quotes \"{quote.strip()[:90]}\" but instruction.md does not contain it. "
                "Either state it in the brief or stop grading it.",
            )
    if not missing:
        ok("SP-3", f"all {len(reqs)} instruction_quote values appear verbatim in instruction.md.")


def check_coverage(
    bundle: Path,
    reqs: list[dict[str, Any]],
    tests: dict[str, int],
    criteria_list: list[dict[str, Any]],
) -> None:
    """SP-4 to SP-8: both coverage directions, plus no double payment."""
    criterion_ids = {str(c.get("id")) for c in criteria_list if c.get("id")}
    criterion_weight = {
        str(c.get("id")): int(c.get("weight", 0))
        for c in criteria_list
        if c.get("id") and isinstance(c.get("weight"), int)
    }

    claimed: dict[str, list[str]] = {}
    for req in reqs:
        rid = str(req.get("id"))
        graded = req.get("graded_by")
        if not isinstance(graded, list):
            continue
        channels: set[str] = set()
        for name in graded:
            if not isinstance(name, str):
                continue
            claimed.setdefault(name, []).append(rid)
            if name in tests:
                channels.add("test_output")
            elif name in criterion_ids:
                channels.add("judge")
            else:
                fail(
                    "SP-8",
                    f"{rid} graded_by names {name!r}, which is neither a registered test in "
                    "tests/test_output.py nor a criterion id in tests/judge.toml.",
                )
        if not any(isinstance(n, str) and (tests.get(n, 0) or criterion_weight.get(n, 0))
                   for n in graded):
            fail(
                "SP-4",
                f"{rid} is stated in the instruction but has no test or criterion with a "
                "nonzero weight. Everything the brief asks for must be graded.",
            )
        if len(channels) > 1:
            fail(
                "SP-7",
                f"{rid} is graded by both channels ({sorted(channels)}). One observable is paid "
                "for once; paying twice makes a single mistake cost double.",
            )

    for name, weight in sorted(tests.items()):
        owners = claimed.get(name, [])
        if weight > 0 and not owners:
            fail(
                "SP-5",
                f"positive test {name!r} is not listed under any requirement. It grades behaviour "
                "the instruction never promised.",
            )
        elif weight != 0 and len(owners) > 1:
            fail("SP-5", f"test {name!r} is claimed by {owners}; a check serves exactly one requirement.")

    for cid, weight in sorted(criterion_weight.items()):
        owners = claimed.get(cid, [])
        if weight > 0 and not owners:
            fail(
                "SP-6",
                f"positive criterion {cid} is not listed under any requirement. This is the shape "
                "of the defect the client raised on 141 of 202 terminal tasks.",
            )
        elif weight != 0 and len(owners) > 1:
            fail("SP-6", f"criterion {cid} is claimed by {owners}; a criterion serves exactly one requirement.")

    for check in ("SP-4", "SP-5", "SP-6", "SP-7", "SP-8"):
        if not fails_for(check):
            ok(check, {
                "SP-4": "every requirement maps to at least one check with nonzero weight.",
                "SP-5": "every positive test and every mapped penalty test has one requirement.",
                "SP-6": "every positive criterion and every mapped penalty criterion has one requirement.",
                "SP-7": "no requirement is graded by both channels.",
                "SP-8": "every graded_by name resolves to a real check.",
            }[check])


# ---------------------------------------------------------------------------
# OC: outcome-driven grading
# ---------------------------------------------------------------------------


def check_outcome_shape(reqs: list[dict[str, Any]], criteria_list: list[dict[str, Any]]) -> None:
    observable_of = {
        str(req.get("id")): req.get("observable")
        for req in reqs
        if isinstance(req, dict)
    }
    owner_of: dict[str, str] = {}
    for req in reqs:
        graded = req.get("graded_by")
        if isinstance(graded, list):
            for name in graded:
                if isinstance(name, str):
                    owner_of.setdefault(name, str(req.get("id")))

    for entry in criteria_list:
        cid = str(entry.get("id"))
        weight = entry.get("weight")
        if not isinstance(weight, int) or weight == 0:
            continue
        target = criterion_target(entry)
        description = str(entry.get("description", ""))
        lowered = description.lower()
        observable = observable_of.get(owner_of.get(cid, ""), None)

        allowed = TARGET_OBSERVABLE.get(target)
        if allowed is not None and isinstance(observable, str) and observable not in allowed:
            fail(
                "OC-1",
                f"criterion {cid} has evaluation_target {target!r} but serves a {observable!r} "
                f"requirement; {target!r} may only serve {sorted(allowed)}.",
            )

        hits = [p for p in PROCESS_PHRASES if p in lowered]
        if hits and weight > 0 and observable != "process":
            fail(
                "OC-4",
                f"criterion {cid} pays for process wording {hits!r} while its requirement is "
                 f"{observable!r}. Rewrite it to grade the end state, or map it to an explicit "
                 "process requirement in the instruction.",
            )

    for check in ("OC-1", "OC-4"):
        if not fails_for(check):
            ok(check, {
                 "OC-1": "every mapped criterion's evaluation_target matches its requirement's observable.",
                "OC-4": "no outcome criterion is worded as process ceremony.",
            }[check])


# ---------------------------------------------------------------------------
# EX: exactness
# ---------------------------------------------------------------------------


def _literal(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _container_size(node: ast.AST) -> int:
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return len(node.elts)
    if isinstance(node, ast.Dict):
        return len(node.keys)
    return 0


def _is_membership_view(node: ast.AST) -> bool:
    """True where the comparison asks which names are present, not which values are right.

    The contract already settles this: a uniform set is one promise, not one per
    member. ``set(doc) == {...}`` says the declared schema was honoured, and a
    document missing a key has broken that one promise once. The defect this gate
    exists to catch is the other shape, where a single equality settles facts the
    instruction asks for separately, so one wrong figure zeroes the rest.
    """
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id in {"set", "frozenset", "sorted"}:
            return True
        if isinstance(node.func, ast.Attribute) and node.func.attr == "keys":
            return True
    return False


def _is_own_configuration(left: ast.AST, right: ast.AST) -> bool:
    """True when a literal is matched against the verifier's own settings.

    A graded fact reaches the verifier as parsed agent output, so it is read by
    subscripting or by calling a loader: ``doc["mode"] == "raw"``. The verifier's
    own build settings reach it as fields of a module level constant:
    ``GRAMMAR.delta_encoding == "zigzag_uvarint"``. That second shape is variant
    dispatch inside our reference implementation, deciding which of several
    generated grammars this bundle uses, and the literal names our own branch
    rather than anything the agent was asked to produce. Reporting it would send
    an author hunting for a sentence of instruction.md to cover a string the
    agent never sees.
    """
    for literal_side, other in ((left, right), (right, left)):
        if _literal(literal_side) is None:
            continue
        if (
            isinstance(other, ast.Attribute)
            and isinstance(other.value, ast.Name)
            and other.value.id.isupper()
        ):
            return True
    return False


def check_exactness(bundle: Path, corpus: str) -> None:
    path = bundle / "tests" / "test_output.py"
    src = read_text(path)
    if not src:
        fail("EX-1", "tests/test_output.py is missing or unreadable.")
        return
    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        fail("EX-1", f"tests/test_output.py does not parse: {exc}.")
        return

    unsourced: list[tuple[int, str]] = []
    tokens: list[tuple[int, str]] = []
    gates: list[tuple[int, int]] = []

    def consider(node: ast.AST, text: str, line: int) -> None:
        stripped = text.strip()
        if not stripped or stripped in LITERAL_EXEMPT_EXACT or stripped in PY_INTERNAL:
            return
        if stripped.startswith(LITERAL_EXEMPT_PREFIXES):
            return
        if normalise(stripped) in corpus:
            return
        looks_like_code = SOURCE_TOKEN_RE.match(stripped) and (
            len(stripped) >= MIN_TOKEN_LEN or "." in stripped or "=" in stripped
        )
        if looks_like_code:
            tokens.append((line, stripped))
        elif len(stripped) >= MIN_LITERAL_LEN:
            unsourced.append((line, stripped))

    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            for op, right in zip(node.ops, node.comparators):
                if isinstance(op, (ast.Eq, ast.NotEq)):
                    if not _is_own_configuration(node.left, right):
                        for side in (node.left, right):
                            text = _literal(side)
                            if text is not None:
                                consider(side, text, getattr(side, "lineno", 0))
                    if not any(_is_membership_view(side) for side in (node.left, right)):
                        for side in (node.left, right):
                            size = _container_size(side)
                            if size > MAX_CONTAINER_FACTS:
                                gates.append((getattr(node, "lineno", 0), size))
                elif isinstance(op, (ast.In, ast.NotIn)):
                    text = _literal(node.left)
                    if text is not None:
                        consider(node.left, text, getattr(node.left, "lineno", 0))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in {"startswith", "endswith"}:
                for arg in node.args:
                    text = _literal(arg)
                    if text is not None:
                        consider(arg, text, getattr(arg, "lineno", 0))

    # EX-1..EX-3 are leads (06_Specificity_QC.md): a derived answer need not appear in
    # the input, a token may be the verifier's own, and container size is not semantic.
    for line, text in unsourced:
        warn(
            "EX-1",
            f"tests/test_output.py:{line} compares against \"{text[:70]}\", which appears in "
            "neither instruction.md nor any input file recognized as shipped to the agent. "
            "Confirm it is a stated convention or an independently derived answer.",
        )
    for line, text in tokens:
        warn(
            "EX-2",
            f"tests/test_output.py:{line} requires the token {text!r}, which appears nowhere in "
            "instruction.md or in any input file recognized as shipped to the agent. Confirm "
            "it is the verifier's own name, not a reference-only name the agent must use.",
        )
    for line, size in gates:
        warn(
            "EX-3",
            f"tests/test_output.py:{line} settles {size} facts in one equality. If the facts are "
            "independent, one wrong fact zeroes all of them; score them separately.",
        )

    trims = [n for n, text in enumerate(src.splitlines(), 1) if TRIM_RE.search(text)]
    rule = whitespace_rule(corpus)
    if trims and rule:
        warn(
            "EX-4",
            f"agent-visible text says \"{rule}\" and tests/test_output.py trims at "
            f"lines {trims[:8]}. Confirm no trimmed field is one the contract treats as "
            "significant; feed the grader a padded value the contract rejects (CL-15).",
        )

    for check in ("EX-1", "EX-2", "EX-3", "EX-4"):
        if not any(c == check for c, _ in WARNS):
            ok(check, {
                "EX-1": "every compared literal is readable in agent-visible material.",
                "EX-2": "every checked token is readable in agent-visible material.",
                "EX-3": "no check folds more than three facts into one comparison.",
                "EX-4": "no trimming in tests/test_output.py meets a stated whitespace rule.",
            }[check])


# ---------------------------------------------------------------------------
# RW: reward integrity
# ---------------------------------------------------------------------------


def check_reward_integrity(
    bundle: Path, tests: dict[str, int], criteria_list: list[dict[str, Any]]
) -> None:
    test_pos = sum(w for w in tests.values() if w > 0)
    judge_pos = sum(
        int(c["weight"]) for c in criteria_list if isinstance(c.get("weight"), int) and c["weight"] > 0
    )
    if test_pos <= 0 or judge_pos <= 0:
        fail("RW-1", f"a channel has no positive weight (test_output={test_pos}, judge={judge_pos}).")
        return

    data = load_toml(bundle / "tests" / "reward.toml")
    entries = data.get("reward") if isinstance(data, dict) else None
    first = entries[0] if isinstance(entries, list) and entries else None
    weights = first.get("weights") if isinstance(first, dict) else None
    if not isinstance(weights, dict):
        fail("RW-1", "tests/reward.toml has no [[reward]] weights table.")
        return

    want_test = 0.5 / test_pos
    want_judge = 0.5 / judge_pos
    if weights.get("test_output") != want_test or weights.get("judge") != want_judge:
        fail(
            "RW-1",
            f"tests/reward.toml weights are {weights}; a perfect deliverable must reach exactly "
            f"1.0, which needs test_output={want_test!r} and judge={want_judge!r}.",
        )
    else:
        ok("RW-1", f"a perfect deliverable scores exactly 1.0 (0.5/{test_pos} + 0.5/{judge_pos}).")

    truth = read_text(bundle / "solution" / "TRUTH.md")
    if truth:
        claims = {int(m) for m in re.findall(r"positive (?:weight )?total(?:s)?[^\d]{0,16}(\d+)", truth, re.I)}
        bad = sorted(c for c in claims if c not in {test_pos, judge_pos})
        if bad:
            fail(
                "RW-2",
                f"solution/TRUTH.md claims positive totals {bad} but the shipped files total "
                f"test_output={test_pos} and judge={judge_pos}. Documented weights must be the "
                "shipped weights.",
            )
        else:
            ok("RW-2", "every weight total documented in TRUTH.md matches the shipped files.")

    dockerfile = read_text(bundle / "tests" / "Dockerfile")
    if dockerfile:
        from_lines = [ln for ln in dockerfile.splitlines() if ln.strip().upper().startswith("FROM ")]
        if not from_lines:
            fail("RW-3", "tests/Dockerfile has no FROM line.")
        else:
            line = from_lines[0]
            if "@sha256:" not in line:
                fail(
                    "RW-3",
                    f"tests/Dockerfile FROM is not digest-pinned: {line.strip()!r}. An unpinned "
                    "verifier base is how a grader that passed review later writes no reward.",
                )
            if "--platform=" not in line:
                fail(
                    "RW-3",
                    "tests/Dockerfile FROM declares no --platform. task.toml promises "
                    "linux/amd64; a verifier built for the host arch is not the one the client "
                    "runs.",
                )
        if not fails_for("RW-3"):
            ok("RW-3", "tests/Dockerfile is digest-pinned and platform-pinned.")


# ---------------------------------------------------------------------------


def main() -> int:
    if len(sys.argv) != 2:
        print(f"usage: {Path(sys.argv[0]).name} <bundle-path>", file=sys.stderr)
        return 2
    bundle = Path(sys.argv[1]).expanduser().resolve()
    if not bundle.is_dir():
        print(f"not a directory: {bundle}", file=sys.stderr)
        return 2

    tests = test_registrations(bundle / "tests" / "test_output.py")
    criteria_list = judge_criteria(bundle / "tests" / "judge.toml")
    corpus = visible_corpus(bundle)

    reqs = check_manifest(bundle)
    if reqs:
        check_quotes(bundle, reqs)
        check_coverage(bundle, reqs, tests, criteria_list)
    check_outcome_shape(reqs, criteria_list)
    check_exactness(bundle, corpus)
    check_reward_integrity(bundle, tests, criteria_list)

    for check, msg in PASSES:
        print(f"pass [{check}] {msg}")
    for check, msg in WARNS:
        print(f"WARN [{check}] {msg}")
    for check, msg in FAILS:
        print(f"FAIL [{check}] {msg}")
    print(f"SUMMARY: {len(PASSES)} pass, {len(WARNS)} warn, {len(FAILS)} fail")
    if FAILS:
        print("VERDICT: FAIL")
        return 1
    print("VERDICT: WARN - tasker approval needed" if WARNS else "VERDICT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
