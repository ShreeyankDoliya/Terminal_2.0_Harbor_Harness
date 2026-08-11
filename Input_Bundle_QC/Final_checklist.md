# Final Checklist - Input Bundle QC

This folder is the complete quality-control process for one input bundle (one task
directory). It checks ONLY the input bundle: the files a task author wrote. It never
looks at model runs or output bundles. The single exception is step 10, the
oracle/nop execution gate, which runs the harness with the two utility agents
(no model involved) to prove the bundle actually grades correctly.

If you were not given a bundle path, STOP and ask the user for the absolute path to
the task directory before doing anything else.

## What a bundle looks like

```
<task-name>/
├── instruction.md               # prompt shown to the agent
├── README.md                    # metadata & maintainer notes (never seen by agent)
├── task.toml                    # config manifest
├── environment/
│   ├── Dockerfile               # agent-facing container
│   └── data/                    # ALL input artifacts the agent works on (flat, no subfolders)
├── solution/
│   ├── solve.sh                 # oracle entrypoint (must score 1.0)
│   └── solve.py                 # reference impl (OPTIONAL)
└── tests/                       # the reward function
    ├── Dockerfile               # verifier image (built from tests/ as context)
    ├── test.sh                  # computes reward, writes /logs/verifier/reward.txt
    ├── test_output.py           # deterministic tests
    ├── test_weights.json        # test name -> weight
    └── rubric.json              # LLM-judged criteria (consumed at runtime, as important as tests)
```

Nothing else may exist anywhere in the bundle. `reward.txt`, `reward.json`,
`ctrf.json`, `cheat/`, `__pycache__/`, `.git/`, `.pytest_cache/`, `.DS_Store`
are always forbidden.

## Key harness facts every reviewer must know

1. Harbor builds TWO containers. The agent works in a container built from
   `environment/Dockerfile` (data lives at `/app/data` because of
   `COPY data /app/data`). Grading happens in a SEPARATE fresh container built from
   `tests/Dockerfile` with `tests/` as the build context. The data folder does NOT
   exist in the grading container. Any grade-time read of `/app/data` is a guaranteed
   crash. This is why `[verifier] environment_mode = "separate"` is REQUIRED in
   task.toml: if it is absent Harbor silently falls back to SHARED mode, where
   tests/Dockerfile is never built, the verifier runs inside the agent's own
   container, the agent-visible `/app/data` becomes the grading corpus, and stale
   or agent-edited shipped answer keys would grade the agent. Absent or any value
   other than `"separate"` is a fail (structure_qc T2).
2. Artifacts MUST be declared as absolute container paths (e.g. `/app/decode.py`).
   Harbor copies each declared artifact out of the agent container and back into the
   verifier container using the declared path string verbatim
   (`artifact_handler.py: _upload_target_source` returns `artifact.source` verbatim;
   the copy is a `docker compose cp` on that raw string) and auto-creates parent
   directories (`ensure_dirs`). A relative or bare filename resolves against the
   image WORKDIR, which differs across images and providers (the template verifier
   image sets no WORKDIR, so a bare `decode.py` would land at `/decode.py` while the
   tests read `/app/decode.py`). Absolute paths are the only deterministic form;
   a non-absolute artifact entry is a fail (structure_qc T4). Tests must read each
   artifact at its exact declared absolute path.
3. In separate mode `tests/` is NOT uploaded into the verifier at runtime
   (`verifier.py: skip_tests_upload`); the image must own it, so `tests/Dockerfile`
   must `COPY . /tests/` and install every dependency the tests import.
4. The reward is whatever `test.sh` writes to `/logs/verifier/reward.txt` (and
   reward.json). The rubric is judged separately by an LLM; both channels count.

## Authoritative task.toml template

This is the exact shape every bundle's task.toml must match. Table order and key
order within each table are mandatory (structure_qc T2). Extra keys are a fail.

```toml
schema_version = "1.1"
artifacts = ["/app/<deliverable>", "/app/<deliverable2>"]

[task]
name = "terminal-bench/<bundle-dir-name>"
description = "<one paragraph, under 100 words>"
keywords = ["<at least one>"]

[metadata]
difficulty = "<trivial|easy|medium|hard|expert, lowercase>"
category = "<exactly one of the 16 canonical strings>"
tags = ["<at least one>"]
estimated_duration_sec = <expected model solve time, positive number>
expert_time_estimate_min = <positive number>
junior_time_estimate_min = <must be greater than expert_time_estimate_min>

[verifier]
timeout_sec = <positive number>
environment_mode = "separate"

[agent]
timeout_sec = <positive number, must equal the N in "You have N seconds">

[environment]
build_timeout_sec = <positive number>
allow_internet = <true or false>
mcp_servers = []
```

Rules the template encodes:

- `artifacts` are absolute container paths (start with `/`, no `..`, no backslash).
  Bare filenames are a fail (see harness fact 2).
- `[verifier] environment_mode = "separate"` is required; absent or any other value
  is a fail (see harness fact 1). `timeout_sec` comes before `environment_mode`
  (aligned with the upstream generator template).
- `allow_internet` is a boolean and it is the task's declared network policy:
  `false` runs the task offline, `true` opens the network. The value must agree
  with the instruction, the Dockerfile and the solution (gates 02 and 05 check
  this). `mcp_servers` must be `[]`.
- The 16 canonical categories: Software Engineering, System Administration,
  Data Science, Security, Scientific Computing, File Operations, Debugging,
  Data Processing, Model Training, Mathematics, Machine Learning, Games,
  Video Processing, Data Querying, Optimization, Personal Assistant.

## How to run the QC

Run the four scripts first, then the five model gates, then the oracle/nop execution
gate, then the final fresh-eyes re-check, in this order. Use a fresh session (no
carried context) for each numbered gate. Scripts take the bundle path as their only
argument and exit 0 = pass, 1 = fail, 2 = usage error.

| Step | What | How |
|------|------|-----|
| 1 | `structure_qc.py` | `python3 structure_qc.py /path/to/bundle` |
| 2 | `instruction_qc.py` | `python3 instruction_qc.py /path/to/bundle` |
| 3 | `tests_qc.py` | `python3 tests_qc.py /path/to/bundle` |
| 4 | `rubric_qc.py` | `python3 rubric_qc.py /path/to/bundle` |
| 5 | `01_Instruction_QC.md` | give the file + bundle path to a fresh agent session |
| 6 | `02_Data_Solution_QC.md` | same |
| 7 | `03_Tests_QC.md` | same |
| 8 | `04_Rubric_QC.md` | same |
| 9 | `05_Alignment_Integrity_QC.md` | same (this one reads the whole bundle) |
| 10 | Oracle/nop execution gate | run the two harbor commands below, verbatim |
| 11 | Final fresh-eyes coverage and overlap re-check | Part A: model redoes it in-session; Part B: paste-ready prompt for a new chat |

## Step 10: the oracle/nop execution gate (mandatory before ship)

```
harbor run --path /path/to/bundle --agent oracle --env docker
harbor run --path /path/to/bundle --agent nop    --env docker
```

Required outcomes, no exceptions:

- oracle reward must be exactly `1.000`.
- nop reward must be strictly less than `1.000` (expected `0.000`).

Rules:

- The scores MUST come from real, freshly executed runs of the two commands above
  on the exact bytes being shipped. Paste the actual command output and the job
  directory path into the sign-off as evidence.
- Fabricating, estimating, or copying these numbers from a previous run, a sibling
  bundle, or a README is an automatic fail of the entire QC.
- If the numbers come out wrong, the bundle has a real defect (broken test, wrong
  weight, broken solution, rubric issue...). The tasker/author FIXES that defect
  properly, then re-runs BOTH commands on the fixed bundle. Fix-and-rerun loops
  are expected and fine; the evidence in the sign-off must come from the final
  shipped version of the bundle.
- What is forbidden is making the numbers without fixing anything: pre-writing
  reward files, skipping or stubbing tests, weakening a test just so the oracle
  squeaks past while the underlying defect stays, or running a modified copy of
  the bundle that is not what ships.
- oracle < 1.000 means the reference solution cannot earn full reward. nop >=
  1.000 means reward is obtainable with zero work. Either way: fix, re-run, and
  only ship when the real numbers are correct.

## Step 11: final fresh-eyes coverage and overlap re-check (mandatory, after everything else)

These two properties are important enough to check twice. After every other step is
done, this step has two parts. Both are mandatory.

Part A - the model running the QC does the check itself, once more, from scratch.
Re-read `instruction.md`, `tests/test_output.py` + `tests/test_weights.json`, and
`tests/rubric.json` directly from disk, ignoring every earlier gate report and every
conclusion already reached in this session, and redo:

1. Coverage, both directions. Every explicit requirement in the instruction must be
   checked by at least one test or rubric criterion (list each requirement, name its
   checker). And no test or criterion may verify anything the instruction never asked
   for (list each test and criterion, name the instruction sentence it enforces).
   Any requirement with no checker, or any checker with no requirement, is a fail.
2. No overlap. The tests and the rubric must stay distinct. Name the observable each
   test and each criterion reads; if a test and a criterion read the same observable,
   that is overlap and a fail, regardless of wording (same rule as RB-8/F0d).

Report Part A in the fixed format with two sections, "Coverage" and "Overlap", each
listing the full mapping. If Part A finds something the earlier gates missed, the
earlier gate report is also wrong; both get fixed before sign-off.

Part B - hand the user a paste-ready prompt for a truly fresh session. An agent
cannot open a new chat itself, and a re-check inside this session still carries
bias from everything already read. So after Part A, output the FIXED prompt below,
verbatim, in a code block. Do not rephrase it, do not shorten it, do not add to it.
The only edit allowed is replacing `<BUNDLE_PATH>` with the real absolute path of
the bundle being reviewed. The user pastes it into a brand-new chat and brings the
result back.

~~~
You are doing an independent coverage and overlap audit of one task bundle.
Read ONLY these four files, in full, from disk:

  <BUNDLE_PATH>/instruction.md
  <BUNDLE_PATH>/tests/test_output.py
  <BUNDLE_PATH>/tests/test_weights.json
  <BUNDLE_PATH>/tests/rubric.json

Do not read any other file in the bundle, any QC document, or any prior report.
Do not assume anything about this bundle from memory of similar bundles.

Do these two checks from scratch:

CHECK 1 - COVERAGE, BOTH DIRECTIONS.
List every explicit requirement the instruction places on the agent (deliverables,
formats, filenames, behaviours, edge cases, error handling, constraints). For each
requirement, name the test function or rubric criterion (by exact name / R-number)
that checks it. A requirement with no checker is a FAIL.
Then go the other way: for every test function and every rubric criterion, name the
instruction sentence that asks for the behaviour it checks. Quote the sentence. A
test or criterion that verifies something the instruction never asked for is a FAIL.

CHECK 2 - NO OVERLAP BETWEEN TESTS AND RUBRIC.
For every test function, state the observable it reads (the concrete fact about the
final state or output it asserts). For every rubric criterion, state the observable
it reads. If any test and any criterion read the same observable, that is overlap
and a FAIL, no matter how differently they are worded. Outcome checked by a test vs
the process that produced it judged by the rubric is NOT overlap; the same fact
restated from a different angle IS overlap.

Ground rules:
- Ground every claim in a line you actually read; quote it.
- Re-verify every FAIL a second time before reporting it.
- If you cannot verify something, report "could not verify", never guess.

Output format, nothing else:

## Coverage
[requirement -> checker mapping, then checker -> requirement mapping, complete]

## Overlap
[test -> observable list, criterion -> observable list, collisions]

## Findings
[each finding: severity fail/minor/warn, what, where, quoted evidence]
~~~

Sign-off requires BOTH the Part A report and the fresh-session Part B report to be
clean.

Rules for the agent running any gate:

- Ground every claim in a file you actually opened. Quote the line. Never assert from
  memory of "how these bundles usually look".
- Re-verify every FAIL a second time before reporting it. A false FAIL wastes a
  rework cycle.
- If you cannot verify an item, mark it `[!]` and say "could not verify", never `[x]`.
- Report format is fixed (below). No conversational text, no praise, no offers to fix.

## Verdicts

Every finding gets one severity. The bundle verdict is the worst finding present.

| Verdict | Meaning |
|---------|---------|
| fail | Broken, misleading, unsolvable, cheatable, or violates a locked rule. Must fix before push. |
| minor | Real defect, low blast radius (typo in README prose, slightly awkward phrasing). Fix quickly. |
| warn | Style / judgment call. Push-ready once the tasker sees it and approves. |
| pass | No findings. |

## Output format (all gates)

Copy the gate's checklist verbatim. Do not rephrase or renumber items. For each item
replace `[ ]` with:

- `[x]` verified, no issue
- `[!]` problem found, or could not verify

Your response MUST start with the completed checklist. After it, add a **Findings**
section with one entry per `[!]` item: the item id, severity (fail / minor / warn),
what is wrong, the exact file and line, and classify it as **Bug/Error** or
**Suggestion/Improvement**. End after Findings. Do not ask questions or offer
follow-up actions.

## Foundational checks (do these before anything else in gate 05)

- [ ] F0a No template residue. Nothing in the bundle exists "because the sample task
      had it". Every file, every data artifact, every test earns its place for THIS task.
      Unresolved placeholders (`{{...}}`, `__NAME__`, `<TAG>`, TODO, FIXME, PLACEHOLDER)
      anywhere are a fail.
- [ ] F0b Data dependency. If `environment/data/` were deleted, solving the task must
      become impossible. Data the task never needs is residue; a task solvable without
      its data is misdesigned.
- [ ] F0c Work dependency. There must be no way to pass the tests without doing the
      work the instruction describes. If a shortcut exists, name it.
- [ ] F0d No double scoring. No single fact may be graded by both a test and a rubric
      criterion. Same observable = overlap, regardless of wording.

## Consolidated sign-off

- [ ] structure_qc.py exits 0
- [ ] instruction_qc.py exits 0
- [ ] tests_qc.py exits 0
- [ ] rubric_qc.py exits 0
- [ ] Gate 01 Instruction: no fail findings
- [ ] Gate 02 Data & Solution: no fail findings
- [ ] Gate 03 Tests: no fail findings
- [ ] Gate 04 Rubric: no fail findings
- [ ] Gate 05 Alignment & Integrity: no fail findings, F0a-F0d all clean
- [ ] Step 10 oracle run executed for real: reward exactly 1.000 (evidence pasted)
- [ ] Step 10 nop run executed for real: reward < 1.000 (evidence pasted)
- [ ] Step 11 Part A: in-session re-check done from disk, coverage mapping complete
      both directions, zero test/rubric overlap
- [ ] Step 11 Part B: paste-ready prompt given to the user, fresh-chat report came
      back clean
- [ ] All warn findings shown to the tasker and approved
- [ ] Sign-off recorded: reviewer name, date, bundle name, verdict

## Items currently ON HOLD (decisions the tasker still owes)

1. RESOLVED: `[verifier] environment_mode = "separate"` is now REQUIRED. Absent or
   any other value (including "shared") is a fail. The [verifier] table key order is
   `timeout_sec`, then `environment_mode` (aligned with the upstream generator
   template). Do not add further shared-mode-specific checks without tasker approval.
2. RESOLVED: the "do not look up solutions online" sentence in instruction.md has
   NO check of any kind. Its presence or absence is never reported, warned, or
   failed. (The Terminal-Bench paper does not require such a sentence; the tasker
   decided to leave it entirely alone.)
3. RESOLVED: artifacts must be absolute container paths. Harness source is
   definitive: the collect and re-upload steps both use the declared path string
   verbatim (`docker compose cp` on the raw source), so a bare filename resolves
   against the image WORKDIR - undefined across images and providers - and would
   break the verifier. Reference tasks all declare `/app/<file>`. structure_qc T4
   now fails any artifact entry that does not start with `/`, contains `..`, or
   contains a backslash. The authoritative task.toml template (above) now shows
   artifacts as absolute paths; the earlier "bare filenames" wording is retired.
