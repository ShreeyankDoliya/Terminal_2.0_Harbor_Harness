#!/usr/bin/env python3
"""Tests QC: the deterministic checks on the reward function of one bundle.

Background every reader needs: grading runs in a SEPARATE verifier container
built from tests/Dockerfile with tests/ as the build context. That container
does NOT contain /app/data (the agent's corpus) - only the declared artifacts
are copied in at their exact absolute paths. test.sh computes the reward as
raw / positive_total clamped to [-1, 1] and writes it under /logs/verifier/.

What this script enforces:

  A1-A3  test_output.py parses, no duplicate test names, 10-35 tests.
  W1-W7  test_weights.json: parses, every weight in {1,3,5,-1,-3,-5}, exact
         bijection with test functions, weights not all identical, at least
         one negative test, test_negative_ prefix matches weight sign, no
         ordinal data-file coupling.
  D1     no unconditional grade-time read of /app/data (guaranteed crash in
         the verifier); reads guarded by an existence check are safe.
  B1-B6  test.sh: writes reward under /logs/verifier, no skip switches, no
         sourcing agent-writable paths, no PATH shadowing, never trusts a
         pre-existing reward file, formula and clamp present.
  K1-K4  tests/Dockerfile: FROM present, COPY . /tests/, mkdir -p /app
         convention, every third-party import installed in THIS image.
  O1     solve.py is an independent implementation, not a copy of the
         verifier. A pasted oracle scores 1.000 while proving nothing.
  H1-H5  verifier hardening: tools the grader invokes are installed, /tests
         is unreadable to unprivileged agent code, stale reward files are
         cleared, and the reward directory is locked to root.

Usage: python3 tests_qc.py /path/to/bundle
Exit codes: 0 = pass (warns allowed), 1 = fail, 2 = usage error.
"""

from __future__ import annotations

import ast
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


ALLOWED_WEIGHTS = {1, 3, 5, -1, -3, -5}
# Authoritative stdlib list from the interpreter itself; a hand-maintained
# set drifts across Python versions and produces false positives.
STDLIB = frozenset(sys.stdlib_module_names)


def check_test_output(bundle: Path) -> tuple[list[str], set[str]]:
    """A1-A3: test_output.py must parse (A1), every top-level test_* function
    name must be unique since names join to test_weights.json (A2), and the
    count must be 10..35 - fewer than 10 cannot differentiate partial work
    (fail), more than 35 is usually redundancy (warn) (A3).

    Returns the test names and every imported module for the K4 check."""
    p = bundle / "tests" / "test_output.py"
    tests: list[str] = []
    imports: set[str] = set()
    if not p.is_file():
        fail("A1", "tests/test_output.py missing")
        return tests, imports
    src = p.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        fail("A1", f"test_output.py does not parse: {e}")
        return tests, imports
    ok("A1", "test_output.py parses")

    seen: dict[str, int] = {}
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.Import):
                imports.update(a.name.split(".")[0] for a in node.names)
            elif node.module:
                imports.add(node.module.split(".")[0])
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            if node.name in seen:
                fail("A2", f"duplicate test function {node.name} (lines {seen[node.name]} and {node.lineno})")
            seen[node.name] = node.lineno
            tests.append(node.name)

    # Walk nested nodes for imports too.
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])

    if len(tests) < 10:
        fail("A3", f"only {len(tests)} tests; minimum is 10")
    elif len(tests) > 35:
        warn("A3", f"{len(tests)} tests; cap is 35 (warn)")
    else:
        ok("A3", f"{len(tests)} top-level tests")
    return tests, imports


def check_weights(bundle: Path, tests: list[str]) -> None:
    """W1-W7: the weight contract.

    W1  test_weights.json parses to a non-empty object.
    W2  every weight is an integer from {1, 3, 5, -1, -3, -5}; no other value
        is legal (locked project scale; 0 and oversized weights forbidden).
    W3  exact bijection: every test function has a weight entry and every
        weight entry has a test function - an orphan either way means some
        test silently never grades.
    W4  weights must not all be identical; they exist to differentiate
        important properties from minor ones.
    W5  at least one negative-weight test is mandatory: it fires when a
        known cheat pattern is present and subtracts reward.
    W6  naming convention carries the sign: test_negative_* must have
        negative weight, everything else positive - a mismatch means the
        author confused the inverted polarity of negative tests.
    W7  warn when test code references corpus files by ordinal name
        (sample_007.xyz): position-coupled tests break when the corpus is
        regenerated; identify inputs by role or content instead.
    """
    p = bundle / "tests" / "test_weights.json"
    if not p.is_file():
        fail("W1", "tests/test_weights.json missing")
        return
    try:
        weights = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError as e:
        fail("W1", f"test_weights.json does not parse: {e}")
        return
    if not isinstance(weights, dict) or not weights:
        fail("W1", "test_weights.json must be a non-empty object")
        return
    ok("W1", f"test_weights.json parses ({len(weights)} entries)")

    for name, w in weights.items():
        if not isinstance(w, int) or isinstance(w, bool):
            fail("W2", f"weight for {name} must be an integer, got {w!r}")
        elif w not in ALLOWED_WEIGHTS:
            fail("W2", f"weight for {name} is {w}; allowed set is {sorted(ALLOWED_WEIGHTS)}")

    wkeys, tset = set(weights), set(tests)
    for missing in sorted(tset - wkeys):
        fail("W3", f"test {missing} has no weight entry")
    for orphan in sorted(wkeys - tset):
        fail("W3", f"weight entry {orphan} has no matching test function")
    if wkeys == tset:
        ok("W3", "bijection weights <-> tests")

    vals = [w for w in weights.values() if isinstance(w, int)]
    if vals and len(set(vals)) == 1:
        fail("W4", f"all weights identical ({vals[0]}); weights must differentiate")
    negs = [n for n, w in weights.items() if isinstance(w, int) and w < 0]
    if not negs:
        fail("W5", "no negative-weight test; at least one is mandatory")
    else:
        ok("W5", f"{len(negs)} negative test(s)")

    for name, w in weights.items():
        if not isinstance(w, int):
            continue
        is_neg_name = name.startswith("test_negative_")
        if is_neg_name and w > 0:
            fail("W6", f"{name} is named negative but has positive weight {w}")
        if not is_neg_name and w < 0:
            fail("W6", f"{name} has negative weight {w} but lacks the test_negative_ prefix")

    # Ordinal-coupling heuristic.
    src_p = bundle / "tests" / "test_output.py"
    if src_p.is_file():
        src = src_p.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"[\"']((?:sample|field)_\d{3}\.[A-Za-z0-9]+)[\"']", src):
            warn("W7", f"test code references data file by ordinal name {m.group(1)!r}; "
                 "identify inputs by role/content instead (warn)")
            break


def _docstring_nodes(tree: ast.Module) -> set[int]:
    """Collect the id() of every Constant node that is a docstring, so the D1
    scan can skip prose that merely documents the /app/data hazard."""
    found: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                and body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            found.add(id(body[0].value))
    return found


GUARD_RE = re.compile(r"\.exists\(\)|\.is_dir\(\)|os\.environ|environ\.get")


def check_app_data_reads(bundle: Path) -> None:
    """D1: nothing under tests/ may read /app/data at grade time. The verifier
    container is built from tests/ only; /app/data exists in the AGENT image
    and is not propagated, so an unconditional read crashes the trial.

    The scan is AST-based for .py files: comments never reach the AST,
    docstrings are skipped, and only string constants used by code count.
    A read guarded by an existence check or environment override is safe
    and is not flagged: the guard makes the code fall through to its
    fallback when the path is absent. Only unconditional reads fail.
    .sh files and the Dockerfile keep the line scan (comments skipped)."""
    fails: list[str] = []

    py = bundle / "tests" / "test_output.py"
    if py.is_file():
        src = py.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(src)
        except SyntaxError:
            tree = None  # A1 already fails the bundle
        if tree is not None:
            skip = _docstring_nodes(tree)
            funcs = [n for n in ast.walk(tree)
                     if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            for node in ast.walk(tree):
                if (not isinstance(node, ast.Constant) or id(node) in skip
                        or not isinstance(node.value, str)
                        or "/app/data" not in node.value):
                    continue
                enclosing = None
                for fn in funcs:
                    if fn.lineno <= node.lineno <= (fn.end_lineno or fn.lineno):
                        if enclosing is None or fn.lineno > enclosing.lineno:
                            enclosing = fn
                scope_src = ast.get_source_segment(src, enclosing) if enclosing else src
                if not (scope_src and GUARD_RE.search(scope_src)):
                    fails.append(f"test_output.py:{node.lineno}")

    for p in (bundle / "tests").glob("*"):
        if p.suffix == ".sh" or p.name == "Dockerfile":
            for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if "/app/data" in line and not line.strip().startswith("#"):
                    fails.append(f"{p.name}:{i}")

    if fails:
        fail("D1", "unconditional grade-time read of /app/data (does NOT exist in "
             f"the verifier container, guaranteed crash): {', '.join(fails)}")
    else:
        ok("D1", "no unconditional /app/data reads under tests/")


def check_test_sh(bundle: Path) -> None:
    """B1-B6: test.sh integrity - the reward must be recomputed from scratch
    on every run and be impossible for the agent to influence.

    B1  writes the reward under /logs/verifier (reward.txt at minimum);
        that path is where the harness reads the score from.
    B2  no SKIP-style environment switches that bypass grading.
    B3  never source/exec files from agent-writable paths (/app) and never
        prepend agent-writable dirs to PATH - either would let the agent's
        files run inside the grading shell.
    B4  never trust a pre-existing reward file; the agent could have planted
        one. Recompute from scratch whenever a reward is written (see 03
        TS-6 for the two-phase contract on which paths must write one).
    B5  the weighted formula raw / positive_total should be present (warn
        if not found - verify manually, wording may differ).
    B6  the [-1, 1] clamp should be present (warn if not found).
    """
    p = bundle / "tests" / "test.sh"
    if not p.is_file():
        fail("B1", "tests/test.sh missing")
        return
    text = p.read_text(encoding="utf-8", errors="replace")

    if "/logs/verifier" not in text:
        fail("B1", "test.sh never writes under /logs/verifier")
    if "reward.txt" not in text:
        fail("B1", "test.sh never writes reward.txt")
    if re.search(r"\bSKIP[_A-Z]*\b", text):
        fail("B2", "test.sh contains a SKIP-style switch")
    for m in re.finditer(r"^(?!\s*#).*\b(?:source|\.)\s+/app/\S+", text, re.M):
        fail("B3", f"test.sh sources an agent-writable path: {m.group(0).strip()[:70]!r}")
    if re.search(r"^(?!\s*#).*PATH=.*(/app|\$PWD|\.)[:\"']", text, re.M):
        fail("B3", "test.sh prepends agent-writable dirs to PATH")
    if re.search(r"if\s*\[+\s*-f\s+\S*reward", text):
        fail("B4", "test.sh checks for a pre-existing reward file (must always recompute)")
    if "raw / positive_total" in text or re.search(r"raw\s*/\s*positive", text):
        ok("B5", "weighted reward formula present")
    else:
        warn("B5", "could not find the raw/positive_total reward formula; verify manually")
    if re.search(r"max\(\s*-1\.0.*min\(\s*1\.0|min\(\s*1\.0.*max\(\s*-1\.0", text, re.S):
        ok("B6", "reward clamp present")
    else:
        warn("B6", "could not find the [-1,1] clamp; verify manually")


def check_dockerfile(bundle: Path, imports: set[str]) -> None:
    """K1-K4: the verifier image must be self-sufficient.

    K1  a FROM line exists.
    K2  'COPY . /tests/' is mandatory: separate-mode verifiers skip the
        runtime tests/ upload, so the image itself must own every test file.
    K3  'RUN mkdir -p /app' is the reference convention (warn only - the
        harness auto-creates artifact parent dirs).
    K4  every third-party import in test_output.py must be installed by
        THIS Dockerfile; packages in the agent image do not exist here.
        Known import-name/pip-name mismatches (yaml->pyyaml, PIL->pillow...)
        are mapped before flagging.
    """
    p = bundle / "tests" / "Dockerfile"
    if not p.is_file():
        fail("K1", "tests/Dockerfile missing")
        return
    text = p.read_text(encoding="utf-8", errors="replace")
    if not re.search(r"^FROM\s+\S+", text, re.M):
        fail("K1", "tests/Dockerfile has no FROM")
    if not re.search(r"^COPY\s+\.\s+/tests/?\s*$", text, re.M):
        fail("K2", "tests/Dockerfile must contain 'COPY . /tests/' (separate-mode "
             "verifiers skip the tests/ upload; the image must own the files)")
    else:
        ok("K2", "COPY . /tests/ present")
    if not re.search(r"mkdir\s+-p\s+/app", text):
        warn("K3", "tests/Dockerfile lacks 'RUN mkdir -p /app' (reference convention; "
             "harness auto-creates artifact parents, so warn only)")
    else:
        ok("K3", "mkdir -p /app present")

    # Import name -> pip distribution name for common mismatches.
    PIP_ALIASES = {
        "yaml": "pyyaml", "PIL": "pillow", "cv2": "opencv", "sklearn": "scikit-learn",
        "bs4": "beautifulsoup4", "dateutil": "python-dateutil", "Crypto": "pycryptodome",
    }
    third_party = {i for i in imports if i not in STDLIB and i != "test_output"}
    for mod in sorted(third_party):
        candidates = {mod, mod.replace("_", "-"), mod.replace("-", "_")}
        if mod in PIP_ALIASES:
            candidates.add(PIP_ALIASES[mod])
        found = any(re.search(rf"(?i)\b{re.escape(c)}\b", text) for c in candidates)
        if not found:
            fail("K4", f"test_output.py imports {mod!r} but tests/Dockerfile never installs it "
                 "(agent-image packages are NOT available in the verifier)")
    if not third_party:
        ok("K4", "no third-party imports beyond stdlib")


def _substantive_lines(text: str) -> list[str]:
    """Code lines worth comparing: no blanks, comments, imports or short noise.

    Lines under 12 characters are dropped because `else:`, `return`, `pass`
    and closing brackets collide between any two Python files and would
    manufacture overlap that means nothing.
    """
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if len(line) < 12 or line.startswith("#"):
            continue
        if re.match(r"(import|from)\s+\w", line):
            continue
        out.append(line)
    return out


def check_oracle_independence(bundle: Path) -> None:
    """O1: solution/solve.py must not be a copy of tests/test_output.py.

    An oracle lifted out of the verifier is guaranteed to score 1.000, so the
    Step 10 oracle run returns a green light while proving nothing about
    whether the task is solvable. Two independent implementations disagree
    when either one is wrong, which is the entire value of having an oracle.

    Some overlap is legitimate (a mirror encoder used to build the corpus),
    so the bar is deliberately not zero: fail at 35% of substantive lines,
    warn from 20% so authors drive it lower rather than sitting just under
    the line.
    """
    solve = bundle / "solution" / "solve.py"
    tout = bundle / "tests" / "test_output.py"
    if not solve.is_file() or not tout.is_file():
        return  # solve.py is optional (DS-14); nothing to compare.

    s_lines = _substantive_lines(solve.read_text(encoding="utf-8", errors="replace"))
    t_set = set(_substantive_lines(tout.read_text(encoding="utf-8", errors="replace")))
    if len(s_lines) < 30:
        ok("O1", f"solve.py too small to measure overlap ({len(s_lines)} lines); judge by reading")
        return

    shared = sum(1 for ln in s_lines if ln in t_set)
    pct = 100.0 * shared / len(s_lines)
    detail = f"{pct:.0f}% of solve.py's {len(s_lines)} substantive lines also appear in test_output.py"
    if pct >= 35:
        fail("O1", f"oracle is not independent: {detail}. An oracle copied out of the "
             "verifier always scores 1.000 and proves nothing about solvability. "
             "Rewrite solve.py from the task contract, not from the tests")
    elif pct >= 20:
        warn("O1", f"oracle overlaps the verifier: {detail}. Under the 35% limit but "
             "reduce it further; shared lines cannot catch each other's bugs")
    else:
        ok("O1", f"oracle independent of the verifier ({detail})")


def check_hardening(bundle: Path) -> None:
    """H1-H5: the verifier must survive executing hostile agent code.

    Grading runs as root and most bundles execute the agent's artifacts. The
    reference verifier installs util-linux so it can drop privileges with
    setpriv, makes /tests unreadable to the unprivileged user, clears any
    stale reward file before grading, and locks the reward directory to root.

    H1 and H2 are fails because they are guaranteed runtime breakage: a
    script calling a binary the image never installed cannot grade anything.
    H3-H5 are warns because whether they matter depends on whether agent code
    runs unprivileged at all, which only a reader can determine (gate 03
    TS-29 carries the fail-level judgement).
    """
    dockerfile = bundle / "tests" / "Dockerfile"
    test_sh = bundle / "tests" / "test.sh"
    if not dockerfile.is_file():
        return
    dtext = dockerfile.read_text(encoding="utf-8", errors="replace")
    stext = test_sh.read_text(encoding="utf-8", errors="replace") if test_sh.is_file() else ""
    combined = dtext + "\n" + stext

    droppers = [t for t in ("setpriv", "runuser") if re.search(rf"\b{t}\b", stext)]
    if droppers:
        if re.search(r"\butil-linux\b", dtext):
            ok("H1", f"util-linux installed for {', '.join(droppers)}")
        else:
            fail("H1", f"test.sh calls {', '.join(droppers)} but tests/Dockerfile never installs "
                 "util-linux, so the binary is absent and grading aborts")

    if re.search(r"\bpytest\b", stext):
        if re.search(r"pip\s+install[^\n]*pytest", dtext):
            ok("H2", "pytest installed in the verifier image")
        else:
            fail("H2", "test.sh invokes pytest but tests/Dockerfile never pip-installs it")

    if re.search(r"chmod[^\n]*go-rwx[^\n]*/tests|chmod\s+-R\s+700\s+/tests", combined):
        ok("H3", "/tests restricted from unprivileged readers")
    else:
        warn("H3", "neither tests/Dockerfile nor test.sh restricts /tests (reference uses "
             "'chmod -R go-rwx /tests'); matters whenever agent code runs as a non-root user")

    if stext:
        if re.search(r"rm\s+-f[^\n]*reward", stext):
            ok("H4", "stale reward files cleared before grading")
        else:
            warn("H4", "test.sh never removes a pre-existing reward file; if grading aborts "
                 "early a stale value is what the harness reads")

    if stext:
        if re.search(r"chmod\s+(-R\s+)?700[^\n]*(/logs|LOGS)", stext):
            ok("H5", "reward directory locked to its owner")
        else:
            warn("H5", "test.sh never restricts the verifier log directory (reference uses "
                 "chown root:root plus chmod 700); a daemonized child could rewrite the reward")


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    bundle = Path(sys.argv[1]).resolve()
    if not bundle.is_dir() or not (bundle / "tests").is_dir():
        print(f"usage error: {bundle} is not a bundle with tests/")
        return 2

    tests, imports = check_test_output(bundle)
    check_weights(bundle, tests)
    check_app_data_reads(bundle)
    check_test_sh(bundle)
    check_dockerfile(bundle, imports)
    check_oracle_independence(bundle)
    check_hardening(bundle)

    print(f"tests_qc: {bundle.name}")
    print("=" * 60)
    for line in PASSES + WARNS + FAILS:
        print(line)
    print("=" * 60)
    print(f"SUMMARY: {len(PASSES)} pass, {len(WARNS)} warn, {len(FAILS)} fail")
    print("VERDICT:", "FAIL" if FAILS else ("WARN - tasker approval needed" if WARNS else "PASS"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
