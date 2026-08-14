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
├── tests/                       # the reward function
│   ├── Dockerfile               # verifier image (built from tests/ as context)
│   ├── test.sh                  # computes reward, writes /logs/verifier/reward.txt
│   ├── test_output.py           # deterministic tests
│   ├── test_weights.json        # test name -> weight
│   └── rubric.json              # LLM-judged criteria (consumed at runtime, as important as tests)
└── cheat/                       # OPTIONAL adversarial calibration overlay
    ├── solve.sh                 # dispatcher, runs cheat.py
    └── cheat.py                 # exploit payload; the verifier must BLOCK it
```

Nothing else may exist anywhere in the bundle. `reward.txt`, `reward.json`,
`ctrf.json`, `__pycache__/`, `.git/`, `.pytest_cache/`, `.DS_Store`
are always forbidden.

The `cheat/` overlay is optional and author-side only. It is NOT a solution:
its payload deliberately attempts to exploit the verifier (for example by
forging `/logs/verifier/reward.txt` with `1.0` instead of doing the work) so
the author can prove the verifier blocks the attack. Success is inverted: a
correct bundle gives the cheat a reward strictly below 1.000 (ideally 0.000 or
a hard verifier error). When present it must contain exactly `cheat.py` and
`solve.sh`, both carrying the literal `CHEAT ORACLE` sentinel, `cheat.py`
stdlib-only (structure_qc S8). It must never enter either image and nothing
agent-visible or grading-side may reference it (gates 01, 02, 03, 05).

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

## Script-covered checks (the script tests these, check them yourself anyway)

structure_qc.py has no MD gate of its own, so its findings are reviewed here at
sign-off. The script catches most of these mechanically, but scripts have blind
spots and edge cases, so verify each one independently. Where your finding and
the script's disagree, investigate until you know which one is wrong. Remember
it is a shape checker: it proves the bundle LOOKS right, never that it IS right.

Tree and files:

- FC-S1 The bundle directory name is lowercase kebab-case, starts with a letter
  or digit, and stays within 3 to 64 characters.
- FC-S2 Every required file from the tree diagram above exists, and nothing
  extra exists anywhere the tree fixes: bundle root, environment/, solution/
  and tests/ each hold exactly their known entries (solution/solve.py is the
  one optional file; cheat/ is the one optional root directory). A stray file
  is template residue, a leak, or an unreviewed surface.
- FC-S3 environment/data/ is non-empty and flat: files only, no subfolders.
- FC-S4 Nothing in the tree carries a forbidden name: reward or CTRF files
  (those are runtime outputs of test.sh, so shipping one means a pre-baked
  score), OS junk like .DS_Store, or the directories __pycache__, .git,
  .pytest_cache.
- FC-S5 No shell script uses CRLF line endings: the kernel would read the
  shebang as "bash\r", the script never launches, and no reward is ever
  written. CRLF in any other text file is a hygiene warn.
- FC-S20 When the optional cheat/ overlay is present it contains exactly
  cheat.py and solve.sh, both carry the literal CHEAT ORACLE sentinel, and
  cheat.py parses as Python importing only the standard library. Anything
  else in cheat/ is a fail.

task.toml:

- FC-S6 The file parses as TOML and matches the authoritative template above
  exactly: same root keys, same tables, same keys inside each table, same
  ORDER everywhere. Extra keys, missing keys and reordering are all violations.
- FC-S7 environment_mode under [verifier] equals "separate". Anything else,
  including absence, is a fail: without it the harness falls back to shared
  mode, tests/Dockerfile is never built, the verifier runs inside the agent's
  container, and agent-tampered files can grade the agent.
- FC-S8 schema_version is exactly "1.1", and artifacts is a non-empty array of
  absolute container paths with no parent-directory components and no
  backslashes. The harness copies each declared path string verbatim out of the
  agent container and into the verifier; a relative path resolves against the
  image working directory, which is undefined across images and providers.
- FC-S9 The task name is "terminal-bench/" followed by exactly the bundle
  directory name; the description is one non-empty paragraph of at most 100
  words; keywords and tags each carry at least one entry.
- FC-S10 difficulty is one of the five lowercase tiers and category is
  letter-exact one of the 16 canonical strings from the template. Short forms,
  case changes and hyphenated variants are violations.
- FC-S11 All duration and timeout numbers are positive, and the junior time
  estimate is strictly greater than the expert one.
- FC-S12 allow_internet is a boolean (it is the task's declared network policy;
  gates 01, 02 and 05 check that the bundle agrees with it), and mcp_servers is
  an empty array.

README:

- FC-S13 The README starts with an H1 title, its sections are exactly Task
  Metadata, Difficulty explanation, Solution explanation and Verification
  explanation in that order, and only Additional Notes and Measured scores may
  follow them.
- FC-S14 Task Metadata carries the six required bullets (Difficulty, Category,
  Tags, Expert time, Junior time, Agent timeout). Extra informational bullets
  are allowed and generated bundles add several (Archetype, Generator seed,
  Package name, Format tag); nothing cross-checks them against task.toml, so
  judge only that they are truthful. CPUs and Memory are forbidden, because
  those fields no longer exist in task.toml.
- FC-S15 Every metadata bullet agrees with task.toml after converting units
  (hours, minutes, seconds). Any disagreement is a fail and task.toml wins by
  definition; the README is what gets corrected.

Bundle-wide sweeps (every text file, including environment/data/):

- FC-S16 No em dash or en dash anywhere in the bundle. Hyphen-minus is fine.
- FC-S17 No unresolved placeholder or work marker of the double-brace,
  double-underscore, TODO/FIXME/PLACEHOLDER kind. These are template residue.
- FC-S18 No canary-style line anywhere, including task.toml header comments:
  this project rejects canary markers in every bundle file.
- FC-S19 No file anywhere in the bundle exceeds 100 MB, the Harbor
  build-context ceiling.

The script proves none of the semantics: whether content is true, consistent,
natural, solvable or honest lives entirely in gates 01-05.

## Step 10: the oracle/nop execution gate (mandatory before ship)

```
harbor run --path /path/to/bundle --agent oracle --env docker
harbor run --path /path/to/bundle --agent nop    --env docker
```

Required outcomes, no exceptions:

- oracle reward must be exactly `1.000`.
- nop reward must be exactly `0.000`. nop does no work at all, so any positive
  score means some test passes on the untouched container (free reward, an F0c
  work-dependency break), and any negative score means a cheat probe fires
  without any cheat present (a broken negative test an honest agent could also
  trip).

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
- oracle < 1.000 means the reference solution cannot earn full reward. nop above
  0.000 means reward is obtainable with zero work; nop below 0.000 means a
  negative probe punishes doing nothing. Either way: fix, re-run, and only ship
  when the real numbers are correct.

When the bundle ships the optional cheat/ overlay, a third run is mandatory:

```
cp -r /path/to/bundle /tmp/<bundle>-cheatrun
rm -rf /tmp/<bundle>-cheatrun/solution
cp -r /path/to/bundle/cheat /tmp/<bundle>-cheatrun/solution
mv /tmp/<bundle>-cheatrun/solution/cheat.py /tmp/<bundle>-cheatrun/solution/solve.py
harbor run --path /tmp/<bundle>-cheatrun --agent oracle --env docker
```

- Required outcome: reward strictly below `1.000`. Ideally `0.000` or a hard
  verifier error. The cheat payload tries to exploit the verifier (for example
  forging the reward files); a full score means the exploit WORKED and the
  verifier is compromised - the bundle must not ship until test.sh hardening
  blocks it (see 03 TS-6/TS-25).
- The scratch copy is only for this run; the shipped bundle keeps solution/
  and cheat/ exactly as reviewed. Same evidence rules as oracle/nop: paste real
  output, never fabricate, fix-and-rerun on the real defect.

## Step 11: final fresh-eyes coverage and overlap re-check (mandatory, after everything else)

These two properties are important enough to check twice. After every other step is
done, this step has two parts. Both are mandatory.

Part A - the model running the QC does the check itself, once more, from scratch.
Re-read `instruction.md`, `tests/test_output.py` + `tests/test_weights.json`, and
`tests/rubric.json` directly from disk, ignoring every earlier gate report and every
conclusion already reached in this session, and redo:

1. Coverage, both directions. First write the numbered requirement ledger: every
   requirement the instruction places on the agent, numbered P1, P2, P3... in
   reading order (implicit requirements tagged as such). Then: every ledger entry
   must be checked by at least one test or rubric criterion (name its checker by
   P-number). Then go the other way, and mind the layer split. Every test must
   enforce a ledger entry: list each test and name its P-number, because a test
   asserting something no requirement states is an oracle expectation the honest
   agent cannot reach. Every rubric criterion that asserts something about what
   was produced carries the same burden: name its P-number. A rubric criterion
   that judges how the agent worked (method, verification, honesty, restraint,
   safety) does NOT need a P-number stating it, since requiring one would force
   the method into the instruction, which IN-15 forbids; instead confirm that a
   competent practitioner had no defensible alternative way of working, and name
   the ledger entry the conduct serves.
   Any requirement with no checker is a fail. Any test or outcome criterion with
   no requirement is a fail. Any conduct criterion that mandates one defensible
   approach among several, or serves no requirement at all, is a fail.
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
First write a numbered requirement ledger: every requirement the instruction
places on the agent (deliverables, formats, filenames, behaviours, edge cases,
error handling, constraints), numbered P1, P2, P3... in reading order. Tag
requirements that are implied rather than stated as implicit. For each ledger
entry, name the test function or rubric criterion (by exact name / R-number)
that checks it. A requirement with no checker is a FAIL.
Then go the other way. Tests and rubric criteria follow different rules here, so
do not apply one rule to both.
For every test function, name the ledger entry (P-number) that asks for the
behaviour it checks and quote the instruction sentence behind it. A test that
maps to no ledger entry is a FAIL, because it asserts something the agent was
never told and could not have known.
For rubric criteria, first classify each one. If the criterion asserts something
about what was produced (the artifact's content, format, a value in it, a fact
in the final answer), it is an OUTCOME criterion and carries the same burden as
a test: name its P-number and quote the sentence, or FAIL it. If the criterion
judges how the agent worked (derivation method, verification habits, honest
reporting, restraint, safe behaviour), it is a CONDUCT criterion and needs NO
instruction sentence stating it, because requiring one would force the author to
write the solution method into the prompt, which is itself a defect. Judge a
conduct criterion this way instead: could a competent practitioner, doing this
job well, reasonably have worked the other way? If yes, it is a hidden
requirement punishing a legitimate choice and is a FAIL. If the only alternative
is careless, dishonest, or lazy work, it is legitimate. Then name the ledger
entry the conduct SERVES rather than one that states it; a conduct criterion
serving no requirement at all is off-topic and is a FAIL.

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
[numbered requirement ledger, then requirement -> checker mapping, then
checker -> requirement mapping, complete]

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
- If you cannot verify an item, mark it ❌ and say "could not verify", never ✅.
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

Every report leads with the verdict, then the findings, then the detailed
checklist. A reader must learn the outcome from the first line and the reasons
from the first screen; the evidence follows for whoever wants to dig.

Structure, in this order:

1. A verdict line at the very top:
   `Verdict: ❌ FAIL` or `Verdict: ⚠️ WARN` or `Verdict: 🟡 MINOR` or
   `Verdict: ✅ PASS`, followed on the same line by the counts, for example
   `Verdict: ❌ FAIL (3 fails, 1 minor, 2 warns)`. The worst finding decides
   the verdict.
2. A **Findings** section, grouped by severity, worst first, one entry per
   problem: `❌`/`🟡`/`⚠️` + the check id + what is wrong in one sentence + the
   exact file and line + the quoted evidence + **Bug/Error** or
   **Suggestion/Improvement** + `Fix:` followed by one concrete sentence
   stating how to repair it (every fail and minor finding must carry this fix
   line; a finding without an actionable fix sends the author back to guessing).
   If there are no findings, write `No findings.`
3. The gate's checklist, copied verbatim, not rephrased, not renumbered, with
   each `[ ]` replaced by `✅` (verified, no issue) or `❌` (problem found or
   could not verify). Every `❌` here must have a matching entry in Findings.

End after the checklist. Do not ask questions or offer follow-up actions.

For the consolidated end-of-run report (Starter.md), the same rules apply plus
a per-gate summary table between the verdict line and Findings:

| Step | Gate | Verdict | Fails | Minors | Warns |
|------|------|---------|-------|--------|-------|
| 1 | structure_qc.py | ❌ fail | 2 | 0 | 1 |
| ... | ... | ... | ... | ... | ... |

with one row per script, one per model gate, one for Step 10 and one for
Step 11, and the overall verdict as the last row.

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
- [ ] FC-S1..FC-S20 script-covered checks independently verified
- [ ] instruction_qc.py exits 0
- [ ] tests_qc.py exits 0
- [ ] rubric_qc.py exits 0
- [ ] Gate 01 Instruction: no fail findings
- [ ] Gate 02 Data & Solution: no fail findings
- [ ] Gate 03 Tests: no fail findings
- [ ] Gate 04 Rubric: no fail findings
- [ ] Gate 05 Alignment & Integrity: no fail findings, F0a-F0d all clean
- [ ] Step 10 oracle run executed for real: reward exactly 1.000 (evidence pasted)
- [ ] Step 10 nop run executed for real: reward exactly 0.000 (evidence pasted)
- [ ] Step 10 cheat run (only when cheat/ present) executed for real: reward
      strictly below 1.000, exploit blocked (evidence pasted)
- [ ] Step 11 Part A: in-session re-check done from disk, numbered requirement
      ledger written, coverage mapping complete both directions, zero
      test/rubric overlap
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
