#!/usr/bin/env python3
"""Instruction QC: prose mechanics of instruction.md (two-pass code-aware scan).

Project rule: the prompt must read like natural human paragraphs. No headings,
bullets, tables, em/en dashes or HTML comments; no high-register vocabulary an
Indian speaker would not use day to day; no AI-tell phrases. Code blocks ARE
allowed and are exempt from all formatting rules, so the scan runs in two passes:

Pass 1 (P1-P8) strips fenced code blocks and inline backtick spans, then checks
the prose residue for the banned formatting above.
Pass 2 (C1-C6) checks the FULL text (code included) for content rules: the
mandatory timeout sentence, no mention of the grading surface, no canary, every
mentioned data path exists, every declared artifact is requested.

Usage: python3 instruction_qc.py /path/to/bundle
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


BANNED_VOCAB = [
    "leverage", "utilize", "utilise", "delve", "meticulous", "meticulously",
    "comprehensive", "comprehensively", "endeavor", "endeavour", "furthermore",
    "moreover", "subsequently", "aforementioned", "henceforth", "myriad",
    "plethora", "paradigm", "robustly", "seamless", "seamlessly",
    "holistic", "pivotal", "facilitate", "streamline", "elucidate", "ascertain",
]
AI_TELLS = [
    "it's important to note", "it is important to note", "let's dive",
    "in this task, you will",
]
# NOTE: "kindly" and "please note" are deliberately NOT in this list: they are
# ordinary polite Indian workplace English. The model gate judges register in context.
TESTS_SOLUTION_TOKENS = [
    "test.sh", "test_output.py", "test_weights.json", "rubric.json",
    "solve.sh", "solve.py", "/logs/verifier", "tests/", "solution/",
    "reward.txt", "reward.json", "ctrf.json",
    "cheat/", "/cheat", "cheat.py",
]
CANARY_RE = re.compile(r"canary|BENCHMARK DATA SHOULD NEVER", re.I)
FENCE_RE = re.compile(r"^[ \t]*(```|~~~).*?^[ \t]*\1[ \t]*$", re.S | re.M)
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")


def strip_code(text: str) -> str:
    """Remove fenced code blocks (``` or ~~~) and inline backtick spans, leaving
    only the prose the formatting rules apply to. Code blocks are allowed in
    instruction.md and must never trigger prose violations."""
    return INLINE_CODE_RE.sub("", FENCE_RE.sub("", text))


def line_no(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def check_prose(prose: str) -> None:
    """P1-P8: formatting and register rules on the code-stripped prose.

    P1  no markdown headings - the prompt is plain paragraphs.
    P2  no bullet or numbered lists.
    P3  no table rows.
    P4  no em/en dashes (U+2013/U+2014); plain hyphen-minus is fine.
    P5  no HTML comments.
    P6  no high-register vocabulary (leverage, delve, comprehensive...). The
        list is deliberately not exhaustive; the model gate judges same-kind
        words in context. "crucial"/"robust" are excluded here (false-hit risk).
    P7  no AI-tell phrases ("it's important to note", "let's dive"...).
    P8  warn: code-looking lines sitting in prose without a fence - authors
        should wrap them in backticks so Pass 1 can exempt them.
    """
    for m in re.finditer(r"^\s*#{1,6}\s", prose, re.M):
        fail("P1", f"heading in prose (line ~{line_no(prose, m.start())})")
    for m in re.finditer(r"^\s*([-*+]\s|\d+[.)]\s)", prose, re.M):
        fail("P2", f"bullet/numbered list in prose (line ~{line_no(prose, m.start())})")
    for m in re.finditer(r"^\s*\|.*\|\s*$", prose, re.M):
        fail("P3", f"table row in prose (line ~{line_no(prose, m.start())})")
    for m in re.finditer("[\u2013\u2014]", prose):
        fail("P4", f"em/en dash (line ~{line_no(prose, m.start())})")
    for m in re.finditer(r"<!--", prose):
        fail("P5", f"HTML comment (line ~{line_no(prose, m.start())})")

    lower = prose.lower()
    hits = sorted({w for w in BANNED_VOCAB if re.search(rf"\b{re.escape(w)}\b", lower)})
    for w in hits:
        fail("P6", f"banned high-register word: {w!r} (list is not exhaustive; "
             "the model gate judges same-kind words)")
    for phrase in AI_TELLS:
        if phrase in lower:
            fail("P7", f"AI-tell phrase: {phrase!r}")

    # Unfenced code heuristic: 4-space-indented lines that look like code.
    for m in re.finditer(r"^(?:    |\t)\S.*$", prose, re.M):
        ln = m.group(0).strip()
        if re.search(r"[=;{}()\[\]<>|&$]|^(import|def|for|if|while|echo|cat|python|bash)\b", ln):
            warn("P8", f"code-looking line not fenced in backticks (line ~{line_no(prose, m.start())}): {ln[:60]!r}")


def check_content(text: str, bundle: Path) -> None:
    """C1-C6: content rules on the full instruction text, code included.

    C1  the sentence "You have N seconds to complete this task." is mandatory
        and N must equal [agent] timeout_sec in task.toml.
    C2  the instruction must never name the grading/solution surface: no
        test.sh, test_output.py, test_weights.json, rubric.json, solve.sh,
        solve.py, tests/, solution/, /logs/verifier, reward files, and no
        cheat/ overlay paths (the word "cheat" alone is fine, e.g. in a
        prohibition sentence; the path forms cheat/, /cheat, cheat.py are
        the fail). Stating WHAT the work is judged on (the acceptance
        surface) is fine and expected; describing the machinery that checks
        it is the fail.
    C3  the word "reward" is banned - the agent must not be told a reward
        mechanism exists.
    C4  no canary-like strings.
    C5  every /app/data/<file> path the instruction mentions must exist in
        environment/data/ - a path that exists nowhere breaks solvability.
    C6  every artifact declared in task.toml must be explicitly requested by
        the instruction; the agent cannot deliver a file it was never asked
        to create, and the verifier would find nothing to grade.
    """
    m = re.search(r"[Yy]ou have (\d+) seconds", text)
    if not m:
        fail("C1", 'mandatory sentence missing: "You have N seconds to complete this task."')
    else:
        n = int(m.group(1))
        toml_p = bundle / "task.toml"
        if toml_p.is_file():
            try:
                cfg = tomllib.loads(toml_p.read_text(encoding="utf-8", errors="replace"))
                agent_t = cfg.get("agent", {}).get("timeout_sec")
                if not isinstance(agent_t, (int, float)):
                    warn("C1", f"instruction says {n} seconds but [agent] timeout_sec is "
                         f"missing/non-numeric; could not cross-check")
                elif int(agent_t) != n:
                    fail("C1", f"instruction says {n} seconds but [agent] timeout_sec is {agent_t}")
                else:
                    ok("C1", f"timeout sentence matches agent timeout ({n}s)")
            except tomllib.TOMLDecodeError:
                warn("C1", "task.toml unparseable; could not cross-check timeout")

    lower = text.lower()
    for tok in TESTS_SOLUTION_TOKENS:
        if tok.lower() in lower:
            fail("C2", f"instruction mentions grading/solution surface: {tok!r}")
    if re.search(r"\breward\b", lower):
        fail("C3", "instruction mentions 'reward'")
    if CANARY_RE.search(text):
        fail("C4", "canary-like string in instruction")

    # Paths mentioned must exist in data/ or be plausible deliverables.
    data = bundle / "environment" / "data"
    data_files = {p.name for p in data.iterdir() if p.is_file()} if data.is_dir() else set()
    artifacts: list[str] = []
    toml_p = bundle / "task.toml"
    if toml_p.is_file():
        try:
            artifacts = tomllib.loads(toml_p.read_text(encoding="utf-8", errors="replace")).get("artifacts", [])
        except tomllib.TOMLDecodeError:
            pass
    for m in re.finditer(r"/app/data/([A-Za-z0-9._-]+)", text):
        # Strip sentence-final punctuation the regex may have swallowed.
        fname = m.group(1).rstrip(".")
        if fname and fname not in data_files:
            fail("C5", f"instruction references /app/data/{fname} which is not in environment/data/")
    for art in artifacts:
        if not isinstance(art, str):
            continue  # structure_qc T4 fails non-string artifact entries
        if art not in text:
            fail("C6", f"declared artifact {art!r} never requested by the instruction")

    # Online-lookup sentence: tasker decision - no check of any kind. The sentence
    # may be present or absent; neither state is reported or judged.


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    bundle = Path(sys.argv[1]).resolve()
    inst = bundle / "instruction.md"
    if not bundle.is_dir() or not inst.is_file():
        print(f"usage error: {bundle} is not a bundle with instruction.md")
        return 2

    text = inst.read_text(encoding="utf-8", errors="replace")
    check_prose(strip_code(text))
    check_content(text, bundle)

    print(f"instruction_qc: {bundle.name}")
    print("=" * 60)
    for line in PASSES + WARNS + FAILS:
        print(line)
    print("=" * 60)
    print(f"SUMMARY: {len(PASSES)} pass, {len(WARNS)} warn, {len(FAILS)} fail")
    print("VERDICT:", "FAIL" if FAILS else ("WARN - tasker approval needed" if WARNS else "PASS"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
