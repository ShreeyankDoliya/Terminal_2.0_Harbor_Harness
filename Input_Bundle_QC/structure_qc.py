#!/usr/bin/env python3
"""Structure QC: the deterministic shape checks for one input bundle.

What this script enforces (each check ID maps to a rule in the MD gates):

  S1-S9  bundle tree: naming, required files (solution/TRUTH.md included), no
         extras, flat non-empty data/, forbidden files, CRLF line endings, and
         the agent image copying nothing from outside environment/.
  T1-T16 task.toml: parses, exact key ORDER per the authoritative template,
         schema_version "1.1", absolute artifact paths, name matches directory,
         description/keywords/tags limits, difficulty and category enums,
         positive timings, junior > expert, environment_mode = "separate",
         allow_internet boolean, mcp_servers = [], harbor-valid authors.
  R1-R6  README.md: H1 title, the four exact H2 sections in order, only
         "Additional Notes"/"Measured scores" extras, six metadata bullets,
         metadata agrees with task.toml (task.toml always wins), and no
         authoring provenance (it describes the task, not how it was made).
  X1-X4  bundle-wide text sweeps: em/en dash ban, unresolved placeholders,
         canary rejection, 100 MB per-file ceiling.

Usage: python3 structure_qc.py /path/to/bundle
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


CATEGORIES = {
    "Software Engineering", "System Administration", "Data Science", "Security",
    "Scientific Computing", "File Operations", "Debugging", "Data Processing",
    "Model Training", "Mathematics", "Machine Learning", "Games",
    "Video Processing", "Data Querying", "Optimization", "Personal Assistant",
}
DIFFICULTIES = {"trivial", "easy", "medium", "hard", "expert"}
FORBIDDEN_NAMES = {"reward.txt", "reward.json", "ctrf.json", ".DS_Store"}
FORBIDDEN_DIRS = {"__pycache__", ".git", ".pytest_cache"}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Exact key order per the authoritative template.
ROOT_KEYS = ["schema_version", "artifacts"]
TABLE_ORDER = ["task", "metadata", "verifier", "agent", "environment"]
TABLE_KEYS = {
    "task": ["name", "description", "keywords", "authors"],
    "metadata": ["difficulty", "category", "tags", "estimated_duration_sec",
                 "expert_time_estimate_min", "junior_time_estimate_min"],
    "verifier": ["timeout_sec", "environment_mode"],
    "agent": ["timeout_sec"],
    "environment": ["build_timeout_sec", "allow_internet", "mcp_servers"],
}


def is_text(p: Path) -> bool:
    """A file is treated as text when its first 8 KB contain no null byte and
    decode as UTF-8. Binary files (corpus blobs, images) are skipped by every
    text sweep in this script."""
    try:
        chunk = p.read_bytes()[:8192]
    except OSError:
        return False
    if b"\x00" in chunk:
        return False
    try:
        chunk.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def check_tree(bundle: Path) -> None:
    """S1-S5 and S7: the bundle tree contract.

    S6 is deliberately unused. It was the POSIX exec-bit check on solve.sh and
    test.sh, retired because Windows and NTFS cannot store the bit, so it failed
    every Windows author. The number is left free rather than recycled, which is
    why this script's output jumps from S5 straight to S7.

    S1  directory name matches ^[a-z0-9][a-z0-9-]{2,63}$ (lowercase kebab).
    S2  every required file exists: instruction.md, README.md, task.toml,
        environment/Dockerfile, environment/data/, solution/solve.sh,
        solution/TRUTH.md, tests/{Dockerfile, test.sh, test_output.py,
        test_weights.json, rubric.json}. solution/solve.py is the only
        optional file.
    S3  nothing else exists: exact allowed sets at bundle root, environment/,
        solution/ and tests/. Anything extra (notes, scratch files) is a fail
        because the whole tree ships to the harness. A cheat/ directory is
        called out by name: it was accepted once as an author-side calibration
        payload and that acceptance is now retired, so it is a plain fail.
    S4  environment/data/ is non-empty and FLAT (no subfolders); this is the
        corpus the agent works on, baked into the agent image at /app/data.
    S5  forbidden anywhere: reward.txt / reward.json / ctrf.json (these are
        runtime OUTPUTS of test.sh, never inputs), .DS_Store, __pycache__/,
        .git/, .pytest_cache/.
    S7  CRLF line endings: fail in .sh files (the shebang becomes "bash\\r"
        and the script never runs, so no reward is written), warn elsewhere.

    S6 and S8 are retired numbers and are deliberately left unused so older
    reports stay readable. S6 was the POSIX exec-bit check, dropped because
    Windows and NTFS cannot store the bit. S8 was the cheat/ overlay contract,
    dropped when the overlay stopped being accepted at all; a cheat/ directory
    is now simply rejected by S3.
    """
    if not NAME_RE.match(bundle.name):
        fail("S1", f"bundle dir name '{bundle.name}' violates ^[a-z0-9][a-z0-9-]{{2,63}}$")
    else:
        ok("S1", "bundle name format")

    required = ["instruction.md", "README.md", "task.toml",
                "environment/Dockerfile", "solution/solve.sh", "solution/TRUTH.md",
                "tests/Dockerfile", "tests/test.sh", "tests/test_output.py",
                "tests/test_weights.json", "tests/rubric.json"]
    s2_before = len(FAILS)
    for rel in required:
        if not (bundle / rel).is_file():
            fail("S2", f"missing required file: {rel}")
    if not (bundle / "environment" / "data").is_dir():
        fail("S2", "missing required dir: environment/data/")
    if len(FAILS) == s2_before:
        ok("S2", "all required files present")

    # Allowed exact contents per directory. solution/TRUTH.md carries the full
    # worked answer, so S9 is what keeps it out of the agent image.
    allowed_root = {"instruction.md", "README.md", "task.toml",
                    "environment", "solution", "tests"}
    extras = {p.name for p in bundle.iterdir()} - allowed_root
    for e in sorted(extras):
        if e == "cheat":
            fail("S3", "cheat/ overlay is no longer accepted: a shipped bundle must "
                       "not carry an adversarial payload beside the oracle. Delete it.")
        else:
            fail("S3", f"unexpected entry at bundle root: {e}")

    env_allowed = {"Dockerfile", "data"}
    env = bundle / "environment"
    if env.is_dir():
        for p in env.iterdir():
            if p.name not in env_allowed:
                fail("S3", f"unexpected entry in environment/: {p.name}")

    sol = bundle / "solution"
    if sol.is_dir():
        for p in sol.iterdir():
            if p.name not in {"solve.sh", "solve.py", "TRUTH.md"}:
                fail("S3", f"unexpected entry in solution/: {p.name}")

    tests = bundle / "tests"
    tests_allowed = {"Dockerfile", "test.sh", "test_output.py", "test_weights.json", "rubric.json"}
    if tests.is_dir():
        for p in tests.iterdir():
            if p.name not in tests_allowed:
                fail("S3", f"unexpected entry in tests/: {p.name}")

    data = bundle / "environment" / "data"
    if data.is_dir():
        entries = list(data.iterdir())
        if not entries:
            fail("S4", "environment/data/ is empty")
        for p in entries:
            if p.is_dir():
                fail("S4", f"environment/data/ must be flat, found subfolder: {p.name}")
        if entries and not any(p.is_dir() for p in entries):
            ok("S4", f"data/ non-empty and flat ({len(entries)} files)")

    for p in bundle.rglob("*"):
        if p.name in FORBIDDEN_NAMES:
            fail("S5", f"forbidden file: {p.relative_to(bundle)}")
        if p.is_dir() and p.name in FORBIDDEN_DIRS:
            fail("S5", f"forbidden directory: {p.relative_to(bundle)}")

    for p in bundle.rglob("*"):
        if not p.is_file() or not is_text(p) or b"\r\n" not in p.read_bytes():
            continue
        if p.suffix == ".sh":
            fail("S7", f"CRLF line endings in {p.relative_to(bundle)} (breaks bash)")
        else:
            warn("S7", f"CRLF line endings in {p.relative_to(bundle)} (hygiene; parsers tolerate it)")


AGENT_FORBIDDEN_NAMES = ("TRUTH.md", "README.md", "task.toml", "solution", "tests")


def check_agent_image_scope(bundle: Path) -> None:
    """S9: the agent image must not copy anything from outside environment/.

    The Docker build context for environment/Dockerfile is environment/, so a
    correct bundle can only reach data/. Authors sometimes widen this by hand,
    and a widened context is how solution/TRUTH.md, the oracle or the tests
    would land in the agent's filesystem. TRUTH.md is the whole worked answer,
    so this is the difference between a hard task and a free one.
    """
    df = bundle / "environment" / "Dockerfile"
    if not df.is_file():
        return
    try:
        text = df.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError) as exc:
        fail("S9", f"environment/Dockerfile is unreadable: {exc}")
        return
    s9_before = len(FAILS)
    for i, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        head = line.split(None, 1)
        if len(head) < 2 or head[0].upper() not in {"COPY", "ADD"}:
            continue
        args = [a for a in head[1].split() if not a.startswith("--")]
        if not args:
            continue
        for src in args[:-1]:
            if src in {".", "./"}:
                fail("S9", f"environment/Dockerfile:{i} copies the whole build context "
                           f"({line!r}); narrow it to the exact paths the agent needs")
            elif src == ".." or src.startswith("../"):
                fail("S9", f"environment/Dockerfile:{i} reaches outside environment/ "
                           f"({line!r}); solution/ holds the oracle and TRUTH.md, "
                           f"tests/ holds the grader, and none of it may reach the agent")
            elif any(src.lstrip("./").split("/")[0] == n for n in AGENT_FORBIDDEN_NAMES):
                fail("S9", f"environment/Dockerfile:{i} copies {src!r}, which lives "
                           f"outside environment/ and must never reach the agent")
    if len(FAILS) == s9_before:
        ok("S9", "agent image copies nothing from outside environment/")


def check_authors(authors: object) -> None:
    """T16: [task].authors, whose malformed shapes fail invisibly.

    harbor's Author model requires a non-empty ``name`` and rejects bare
    strings. On rejection the task directory stops being recognised as a task
    at all, so the bundle disappears from discovery instead of raising: nothing
    here can be relaxed on the grounds that "it still parses".
    """
    if not isinstance(authors, list):
        fail("T16", f"[task] authors must be an array, got {type(authors).__name__}")
        return
    t16_before = len(FAILS)
    if not authors:
        fail("T16", "[task] authors is empty: the person who created the task must be credited")
    for i, entry in enumerate(authors):
        where = f"[task] authors[{i}]"
        if not isinstance(entry, dict):
            fail("T16", f'{where} must be a table like {{ name = "Role Note", '
                        f'email = "a@b.com" }}, got {entry!r}')
            continue
        extra = sorted(set(entry) - {"name", "email"})
        if extra:
            fail("T16", f"{where} has unexpected keys {extra}; only name and email are allowed")
        name = entry.get("name")
        if not isinstance(name, str) or not name.strip():
            fail("T16", f"{where} has no non-empty name")
        elif EMAIL_RE.match(name.strip()):
            warn("T16", f"{where} name is an email address; the convention is a short role "
                        'note. The first author created the task; later authors say what '
                        'they contributed, for example "Rubric Fixed"')
        email = entry.get("email")
        if email is not None and (not isinstance(email, str) or not email.strip()):
            fail("T16", f"{where} email must be a non-empty string when present")
    if authors and len(FAILS) == t16_before:
        plural = "entry" if len(authors) == 1 else "entries"
        ok("T16", f"[task] authors: {len(authors)} {plural}, valid shape")


def check_toml(bundle: Path) -> dict | None:
    """T1-T16: task.toml must match the authoritative template exactly.

    T1  parses as TOML.
    T2  exact KEY ORDER: root keys [schema_version, artifacts], tables
        [task, metadata, verifier, agent, environment] in order, and each
        table's keys in template order. [verifier] is timeout_sec then
        environment_mode, and environment_mode MUST be "separate" - anything
        else (including absent) means the harness falls back to shared mode:
        tests/Dockerfile is never built, the verifier runs inside the agent
        container, and agent-visible files can grade the agent.
    T3  schema_version is exactly "1.1".
    T4  artifacts: non-empty list of ABSOLUTE container paths (the agent's
        deliverables the harness ferries into the verifier). Relative/bare
        names fail: docker compose cp resolves them against the image
        WORKDIR, which differs across images and providers. No "..", no
        backslashes.
    T5  [task] name is "terminal-bench/<dir-name>", tail equal to the
        bundle directory name.
    T6  description: non-empty, one paragraph, at most 100 words.
    T7  keywords: at least one.
    T8  difficulty: lowercase, one of trivial/easy/medium/hard/expert.
    T9  category: exactly one of the 16 canonical Title Case strings.
    T10 tags: at least one.
    T11 estimated_duration_sec, expert/junior_time_estimate_min: positive.
    T12 junior_time_estimate_min strictly greater than expert's.
    T13 verifier/agent timeout_sec and build_timeout_sec: positive numbers.
    T14 allow_internet is a boolean; true opens the network for the task,
        false runs it offline. The declared value must agree with the
        instruction, Dockerfile and solution (checked in gates 02/05).
    T15 mcp_servers is the empty array.
    T16 authors is a non-empty array of { name, email } tables. name is
        required and holds a short role note; the first author created the
        task and later authors say what they contributed. One entry is the
        normal case and more are allowed. An email in the name field warns;
        an empty array, a missing name and a bare string all fail.

    Returns the parsed config so the README cross-check can use it.
    """
    p = bundle / "task.toml"
    if not p.is_file():
        return None
    raw = p.read_text(encoding="utf-8", errors="replace")
    try:
        cfg = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as e:
        fail("T1", f"task.toml does not parse: {e}")
        return None
    ok("T1", "task.toml parses")

    # Root keys.
    root_present = [k for k in cfg if not isinstance(cfg[k], dict)]
    if root_present != ROOT_KEYS:
        fail("T2", f"root keys must be exactly {ROOT_KEYS} in order, found {root_present}")
    tables_present = [k for k in cfg if isinstance(cfg[k], dict)]
    if tables_present != TABLE_ORDER:
        fail("T2", f"tables must be exactly {TABLE_ORDER} in order, found {tables_present}")

    for tbl, keys in TABLE_KEYS.items():
        got = list(cfg.get(tbl, {}).keys())
        if got != keys:
            fail("T2", f"[{tbl}] keys must be exactly {keys} in order, found {got}")

    mode = cfg.get("verifier", {}).get("environment_mode")
    if mode != "separate":
        fail("T2", f'[verifier] environment_mode must be "separate", got {mode!r} '
             "(anything else means tests/Dockerfile is never built and the verifier "
             "runs inside the agent container)")

    sv = cfg.get("schema_version")
    if sv != "1.1":
        fail("T3", f'schema_version must be "1.1", got {sv!r}')

    arts = cfg.get("artifacts")
    if not isinstance(arts, list) or not arts or not all(isinstance(a, str) for a in arts):
        fail("T4", "artifacts must be a non-empty array of strings")
    else:
        t4_before = len(FAILS)
        for a in arts:
            if not a.startswith("/"):
                fail("T4", f"artifact must be an absolute container path (harness "
                     f"resolves relative paths against the image WORKDIR, which is "
                     f"undefined across providers/images): {a!r}")
            elif ".." in a.split("/"):
                fail("T4", f"artifact path must not contain '..' (harness rejects it): {a!r}")
            elif "\\" in a:
                fail("T4", f"artifact path must use forward slashes: {a!r}")
        if len(FAILS) == t4_before:
            ok("T4", f"artifacts (absolute container paths): {arts}")

    task = cfg.get("task", {})
    name = task.get("name", "")
    if not name.startswith("terminal-bench/"):
        fail("T5", f'[task] name must start with "terminal-bench/", got {name!r}')
    elif name.split("/", 1)[1] != bundle.name:
        fail("T5", f"[task] name tail {name.split('/', 1)[1]!r} != directory name {bundle.name!r}")
    else:
        ok("T5", "[task] name matches directory")

    desc = task.get("description", "")
    if not isinstance(desc, str) or not desc.strip():
        fail("T6", "[task] description missing or empty")
    elif len(desc.split()) > 100:
        fail("T6", f"[task] description over 100 words ({len(desc.split())})")
    kws = task.get("keywords")
    if not isinstance(kws, list) or len(kws) < 1:
        fail("T7", "[task] keywords must be a list with at least 1 entry")
    if "authors" in task:
        check_authors(task["authors"])

    md = cfg.get("metadata", {})
    if md.get("difficulty") not in DIFFICULTIES:
        fail("T8", f"difficulty must be lowercase one of {sorted(DIFFICULTIES)}, got {md.get('difficulty')!r}")
    if md.get("category") not in CATEGORIES:
        fail("T9", f"category must be exactly one of the 16 canonical strings, got {md.get('category')!r}")
    tags = md.get("tags")
    if not isinstance(tags, list) or len(tags) < 1:
        fail("T10", "tags must be a list with at least 1 entry")
    for key in ("estimated_duration_sec", "expert_time_estimate_min", "junior_time_estimate_min"):
        v = md.get(key)
        if not isinstance(v, (int, float)) or v <= 0:
            fail("T11", f"metadata.{key} must be a positive number, got {v!r}")
    exp, jun = md.get("expert_time_estimate_min"), md.get("junior_time_estimate_min")
    if isinstance(exp, (int, float)) and isinstance(jun, (int, float)) and jun <= exp:
        fail("T12", f"junior_time_estimate_min ({jun}) must be > expert_time_estimate_min ({exp})")

    for tbl in ("verifier", "agent"):
        v = cfg.get(tbl, {}).get("timeout_sec")
        if not isinstance(v, (int, float)) or v <= 0:
            fail("T13", f"[{tbl}] timeout_sec must be a positive number, got {v!r}")

    envt = cfg.get("environment", {})
    bt = envt.get("build_timeout_sec")
    if not isinstance(bt, (int, float)) or bt <= 0:
        fail("T13", f"[environment] build_timeout_sec must be a positive number, got {bt!r}")
    if not isinstance(envt.get("allow_internet"), bool):
        fail("T14", f"[environment] allow_internet must be a boolean, got {envt.get('allow_internet')!r}")
    if envt.get("mcp_servers") != []:
        fail("T15", f"[environment] mcp_servers must be an empty array, got {envt.get('mcp_servers')!r}")

    return cfg


H2_ORDER = ["## Task Metadata", "## Difficulty explanation",
            "## Solution explanation", "## Verification explanation"]
META_BULLETS = ["Difficulty", "Category", "Tags", "Expert time", "Junior time", "Agent timeout"]
PROVENANCE_BULLETS = ["Archetype", "Generator seed", "Generated by", "Generated from",
                      "Package name", "Format tag", "Author"]


FENCE_RE = re.compile(r"^[ \t]*(```|~~~).*?^[ \t]*\1[ \t]*$", re.S | re.M)


def check_readme(bundle: Path, cfg: dict | None) -> None:
    """R1-R6: README.md follows README-FORMAT and agrees with task.toml.

    R1  starts with an H1 title.
    R2  exactly these H2 sections, in order: Task Metadata, Difficulty
        explanation, Solution explanation, Verification explanation.
    R3  the only extra sections allowed after them: "Additional Notes" and
        "Measured scores" (the latter only with real Step 10 run numbers).
    R4  Task Metadata carries these six required bullets: Difficulty, Category,
        Tags, Expert time, Junior time, Agent timeout. Extra informational
        bullets are allowed and are not cross-checked. CPUs/Memory are
        forbidden (those fields no longer exist in task.toml).
    R6  no authoring provenance. The README is a client delivery file that
        describes the task; it is not a record of how the task was produced.
        Archetype, generator seeds, package names, format tags, internal
        taxonomy and author credits all name the production process rather
        than the task, and authorship belongs in task.toml alone.
    R5  every bullet value must agree with task.toml; on any disagreement
        task.toml wins and the README is wrong (fail). Time bullets are
        parsed unit-aware ("8 hours" == 480 min); unparseable values warn
        for manual verification.
    """
    p = bundle / "README.md"
    if not p.is_file():
        return
    # Strip fenced code blocks so a "## " or bullet line inside a fence cannot
    # corrupt the section/metadata parse. Inline backticks stay (values use them).
    text = FENCE_RE.sub("", p.read_text(encoding="utf-8", errors="replace"))
    lines = text.splitlines()

    first_content = next((ln for ln in lines if ln.strip()), "")
    if not first_content.startswith("# "):
        fail("R1", "README must start with an H1 title")

    h2s = [ln.strip() for ln in lines if ln.startswith("## ")]
    core = h2s[:4]
    if core != H2_ORDER:
        fail("R2", f"README H2 sections must be exactly {H2_ORDER} in order, found {core}")
    else:
        ok("R2", "README section order")
    allowed_extra = {"## Additional Notes", "## Measured scores"}
    for extra in h2s[4:]:
        if extra not in allowed_extra:
            fail("R3", f"only {sorted(allowed_extra)} may follow the four sections, found {extra!r}")

    # Metadata bullets and cross-check against task.toml.
    meta_txt = ""
    m = re.search(r"## Task Metadata\n(.*?)(?=\n## |\Z)", text, re.S)
    if m:
        meta_txt = m.group(1)
    for field in META_BULLETS:
        if not re.search(rf"^\s*[-*]\s+\*{{0,2}}{re.escape(field)}", meta_txt, re.M | re.I):
            fail("R4", f"README Task Metadata missing bullet: {field}")
    if re.search(r"^\s*[-*]\s+\*{0,2}(CPUs|Memory)", meta_txt, re.M | re.I):
        fail("R4", "README Task Metadata must not list CPUs/Memory (fields removed)")

    r6_before = len(FAILS)
    for label in PROVENANCE_BULLETS:
        if re.search(rf"^\s*[-*]\s+\*{{0,2}}{re.escape(label)}", meta_txt, re.M | re.I):
            fail("R6", f"README Task Metadata carries authoring provenance: {label!r}. The "
                 "README describes the task, not how it was produced")
    if re.search(r"internal taxonomy", meta_txt, re.I):
        fail("R6", "README Task Metadata exposes the internal taxonomy; state the "
             "client-facing category only")
    if len(FAILS) == r6_before:
        ok("R6", "README carries no authoring provenance")

    if cfg:
        md = cfg.get("metadata", {})

        def bullet_value(field: str) -> str | None:
            mm = re.search(rf"[-*]\s+\*{{0,2}}{re.escape(field)}\*{{0,2}}:?\*{{0,2}}\s*(.+)", meta_txt, re.I)
            return mm.group(1).strip() if mm else None

        dv = bullet_value("Difficulty")
        if dv and md.get("difficulty") and md["difficulty"] not in dv.lower():
            fail("R5", f"README Difficulty {dv!r} disagrees with task.toml {md['difficulty']!r} (task.toml wins)")
        cv = bullet_value("Category")
        if cv and md.get("category") and md["category"] not in cv:
            fail("R5", f"README Category {cv!r} disagrees with task.toml {md['category']!r} (task.toml wins)")

        def to_unit(s: str | None, target: str) -> float | None:
            """Parse '8 hours' / '480 minutes' / '7200 seconds' into target unit."""
            if not s:
                return None
            mm = re.search(r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h\b|minutes?|mins?|m\b|seconds?|secs?|s\b)?", s, re.I)
            if not mm:
                return None
            val = float(mm.group(1))
            unit = (mm.group(2) or "").lower()
            if unit.startswith("h"):
                sec = val * 3600
            elif unit.startswith(("min", "m")):
                sec = val * 60
            elif unit.startswith(("sec", "s")):
                sec = val
            else:  # unitless: assume the target unit already
                sec = val * (60 if target == "min" else 1)
            return sec / 60 if target == "min" else sec

        pairs = [("Expert time", "expert_time_estimate_min", "min"),
                 ("Junior time", "junior_time_estimate_min", "min"),
                 ("Agent timeout", None, "sec")]
        for field, key, unit in pairs:
            n = to_unit(bullet_value(field), unit)
            if n is None:
                warn("R5", f"could not parse README bullet {field!r} for cross-check; verify manually")
                continue
            expect = (cfg.get("agent", {}).get("timeout_sec") if key is None else md.get(key))
            if isinstance(expect, (int, float)) and abs(n - float(expect)) > 0.01:
                fail("R5", f"README {field} = {n} {unit} disagrees with task.toml {expect} (task.toml wins)")


DASH_RE = re.compile("[\u2013\u2014]")
CANARY_RE = re.compile(r"canary|BENCHMARK DATA SHOULD NEVER", re.I)
PLACEHOLDER_RE = re.compile(
    r"\{\{[A-Z0-9_]+\}\}|__[A-Z][A-Z0-9_]*__|<TAG>"
    r"|\bTODO\b|\bFIXME\b|\bXXX\b|\bPLACEHOLDER\b"
)


MAX_FILE_BYTES = 100 * 1024 * 1024  # Harbor build-context ceiling per file


def check_bundle_text(bundle: Path) -> None:
    """X1-X4: sweeps over every file in the bundle.

    X1  em dash (U+2014) and en dash (U+2013) are banned in every text file,
        including environment/data/ - plain hyphen-minus is always fine.
    X2  unresolved generator placeholders ({{NAME}}, __NAME__, <TAG>) and
        author markers (TODO/FIXME/XXX/PLACEHOLDER) mean the bundle is
        unfinished - fail. Known false positive, adjudicated by the reviewer
        and NOT to be silenced here: a task that ships a real source tree to
        be debugged or patched carries genuine TODO/FIXME comments. Narrowing
        the pattern would let real residue through, so the MD gates (F0a,
        FC-S17) tell the reviewer to read the hit in context instead.
    X3  canary lines are not used in this project and are rejected ANYWHERE
        in the bundle (tasker decision), including task.toml comments. Same
        arrangement: a task about canary releases trips this legitimately,
        and FC-S18/DS-8 route that to the reviewer rather than weakening the
        match.
    X4  no file may exceed 100 MB (Harbor build-context ceiling).
    """
    for p in sorted(bundle.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(bundle)
        # X4: no file anywhere in the bundle may exceed 100 MB (Harbor
        # build-context ceiling; environment/data/ is the usual offender).
        if p.stat().st_size > MAX_FILE_BYTES:
            fail("X4", f"{rel} is {p.stat().st_size / 1048576:.0f} MB (> 100 MB ceiling)")
        if not is_text(p):
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        for i, line in enumerate(text.splitlines(), 1):
            if DASH_RE.search(line):
                fail("X1", f"em/en dash (U+2013/U+2014) in {rel}:{i}")
        if PLACEHOLDER_RE.search(text):
            first = PLACEHOLDER_RE.search(text).group(0)
            fail("X2", f"unresolved placeholder/marker {first!r} in {rel}")
        # X3: canary lines are not used in this project and are rejected
        # ANYWHERE in the bundle (tasker decision) - not just agent-visible
        # files. This includes task.toml header comments.
        if CANARY_RE.search(text):
            fail("X3", f"canary line in {rel} (canary lines are rejected everywhere in the bundle)")


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    bundle = Path(sys.argv[1]).resolve()
    if not bundle.is_dir():
        print(f"usage error: {bundle} is not a directory")
        return 2

    check_tree(bundle)
    check_agent_image_scope(bundle)
    cfg = check_toml(bundle)
    check_readme(bundle, cfg)
    check_bundle_text(bundle)

    print(f"structure_qc: {bundle.name}")
    print("=" * 60)
    for line in PASSES:
        print(line)
    for line in WARNS:
        print(line)
    for line in FAILS:
        print(line)
    print("=" * 60)
    print(f"SUMMARY: {len(PASSES)} pass, {len(WARNS)} warn, {len(FAILS)} fail")
    print("VERDICT:", "FAIL" if FAILS else ("WARN - tasker approval needed" if WARNS else "PASS"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
