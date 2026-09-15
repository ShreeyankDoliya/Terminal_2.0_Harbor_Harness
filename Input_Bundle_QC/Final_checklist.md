# Final Checklist - Input Bundle QC

This folder is the complete quality-control process for one input bundle (one task
directory). It checks ONLY the input bundle: the files a task author wrote. It never
looks at model runs or output bundles. The single exception is step 10, the
execution gate, which runs the harness with the utility agents and a hand-built
stub (no model involved) to prove the bundle actually grades correctly.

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
│   ├── solve.py                 # reference impl (OPTIONAL)
│   └── TRUTH.md                 # author-side golden trajectory (the worked answer, never seen by agent)
└── tests/                       # the reward function
    ├── Dockerfile               # verifier image (built from tests/ as context)
    ├── test.sh                  # computes reward, writes /logs/verifier/reward.txt
    ├── test_output.py           # deterministic tests
    ├── test_weights.json        # test name -> weight
    └── rubric.json              # LLM-judged criteria (consumed at runtime, as important as tests)
```

Nothing else may exist anywhere in the bundle. `reward.txt`, `reward.json`,
`ctrf.json`, `__pycache__/`, `.git/`, `.pytest_cache/`, `.DS_Store`
are always forbidden.

A `cheat/` directory is forbidden too, and it is called out separately because
it used to be allowed. It held an author-side adversarial payload, shipped
beside the oracle so the author could prove the verifier blocked it. That
acceptance is retired: a bundle must not carry an attack on its own grader, and
a `cheat/` directory at the bundle root is a fail (structure_qc S3). Verifier
hardening is still reviewed, through TS-6 and TS-25 in gate 03.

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
authors = [{ name = "<short role note>", email = "<address>" }]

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

Run the four scripts first, then the five model gates, then the execution gate,
then the final fresh-eyes re-check, in this order. Use a fresh session (no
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
| 10 | Execution gate | run the harbor commands below, verbatim: five oracle runs, one nop run, one stub run |
| 11 | Final fresh-eyes coverage and overlap re-check | Model redoes coverage and overlap from disk, ignoring earlier conclusions |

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
  one optional file). A stray file is template residue, a leak, or an
  unreviewed surface.
- FC-S3 environment/data/ is non-empty and flat: files only, no subfolders.
- FC-S4 Nothing in the tree carries a forbidden name: reward or CTRF files
  (those are runtime outputs of test.sh, so shipping one means a pre-baked
  score), OS junk like .DS_Store, or the directories __pycache__, .git,
  .pytest_cache.
- FC-S5 No shell script uses CRLF line endings: the kernel would read the
  shebang as "bash\r", the script never launches, and no reward is ever
  written. CRLF in any other text file is a hygiene warn.
- FC-S20 A cheat/ directory at the bundle root is a fail. It was once accepted
  as an author-side adversarial payload used to prove the verifier blocked it;
  that acceptance is retired, and a shipped bundle must not carry an attack on
  its own grader. The script names this case explicitly rather than lumping it
  in with other stray entries, so the author knows it is a policy change and
  not a typo.
- FC-S21 The agent image copies nothing from outside environment/. The Docker
  build context for environment/Dockerfile is environment/, so a correct bundle
  only ever reaches data/. A COPY or ADD of the whole context, a source path
  escaping upward with .., or a path naming TRUTH.md, README.md, task.toml,
  solution or tests, all fail. This is the guard that keeps solution/TRUTH.md
  out of the agent's filesystem, and TRUTH.md is the complete worked answer, so
  a widened build context turns a hard task into a free one.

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
- FC-S22 authors is a non-empty array of `{ name, email }` tables, and an empty
  array is a fail because the person who created the task must be credited. One
  entry is the normal case; more are allowed and simply mean more than one
  person worked on the bundle. The name is required and must not be empty:
  harbor rejects an author without one, and rejection does not raise, it makes
  the whole directory stop counting as a task, so the bundle silently vanishes
  from discovery. A bare email string in the array fails the same way. The name
  holds a short role note rather than a person's name, the first author is
  whoever created the task, and later authors say what they contributed
  ("Rubric Fixed"). A name that is itself an email address warns, since it
  means the role note was omitted.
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
  that describe the task are allowed and are not cross-checked, so judge only
  that they are truthful. CPUs and Memory are forbidden, because those fields no
  longer exist in task.toml.
- FC-S23 No authoring provenance in the README: no archetype or template name,
  generator seed, package name, format tag, internal taxonomy or author bullet.
  The README is a client delivery file that describes the task, not a record of
  how it was produced, and authorship belongs in task.toml alone. The script
  matches the known bullet labels; the same rule applied to prose anywhere in
  the file, and to TRUTH.md, is gate 05 AL-7 and gate 02 DS-28.
- FC-S15 Every metadata bullet agrees with task.toml after converting units
  (hours, minutes, seconds). Any disagreement is a fail and task.toml wins by
  definition; the README is what gets corrected.

Bundle-wide sweeps (every text file, including environment/data/):

- FC-S16 No em dash or en dash anywhere in the bundle. Hyphen-minus is fine.
- FC-S17 No unresolved placeholder or work marker of the double-brace,
  double-underscore, TODO/FIXME/XXX/PLACEHOLDER kind. These are template residue.
  The one known false positive: a task that deliberately ships a real source tree
  to be debugged or patched may carry genuine TODO or FIXME comments inside
  environment/data/. Read the hit in context. A marker that belongs to the shipped
  problem is the task's own content, and you record it as a verified false positive
  rather than a finding.
- FC-S18 No canary-style line anywhere, including task.toml header comments:
  this project rejects canary markers in every bundle file. The script matches the
  word "canary" case-insensitively, so a task whose own subject matter uses the
  term (canary releases, canary deployments, and System Administration is one of
  the 16 categories) will trip it. Read the hit: a benchmark canary marker is a
  fail, ordinary domain vocabulary is a verified false positive.
- FC-S19 No file anywhere in the bundle exceeds 100 MB, the Harbor
  build-context ceiling.

The script proves none of the semantics: whether content is true, consistent,
natural, solvable or honest lives entirely in gates 01-05.

## Step 10: the execution gate (mandatory before ship)

Preflight first, to establish whether this machine can run the gate at all. Run
these three and paste the output:

```
harbor --version
docker ps
ls "/path/to/bundle"
```

Never install, configure, or start anything. Do not install harbor, do not start
or reconfigure Docker, do not set up WSL, do not touch PATH. Reviewing a bundle
does not include provisioning the machine it is reviewed on, and a review agent
changing someone's toolchain is out of scope. Diagnose, report, hand back.

- `harbor: command not found` means harbor is not installed or not on PATH.
  Report that and stop; Step 10 is NOT RUN.
- `docker ps` failing with "cannot connect to the Docker daemon" means Docker is
  not running or not installed. On Windows this also covers Docker Desktop being
  stopped or not using the WSL2 backend. Report that and stop; Step 10 is NOT
  RUN.
- Quote every path. Paths in this project contain spaces (for example
  `/Users/.../Terminal Tasks/...`), and an unquoted path is the single most
  common cause of a run that appears to fail for no reason. This one is worth
  retrying with correct quoting before concluding anything, because it is a
  mistake in the command rather than a missing tool.

Then the runs. The oracle runs five times, not once, because one run cannot tell
a correct verifier from a flaky one:

```
harbor run --path "/path/to/bundle" --agent oracle --env docker --job-name oracle-1
harbor run --path "/path/to/bundle" --agent oracle --env docker --job-name oracle-2
harbor run --path "/path/to/bundle" --agent oracle --env docker --job-name oracle-3
harbor run --path "/path/to/bundle" --agent oracle --env docker --job-name oracle-4
harbor run --path "/path/to/bundle" --agent oracle --env docker --job-name oracle-5
harbor run --path "/path/to/bundle" --agent nop    --env docker --job-name nop-1
```

On Windows run these from PowerShell or from WSL. The commands themselves are
identical; only the path form changes, and forward slashes are accepted, so
`--path "C:/Users/you/bundles/my-task"` works and avoids backslash escaping.

Required outcomes, no exceptions:

- Every one of the five oracle runs must read exactly `1.000`. Report all five
  numbers, not a summary. Four ones and a `0.981` is a fail, and it is a more
  serious fail than a flat `0.9`, because the verifier is not measuring the
  submission: the same bytes scored two different ways. Reward that moves on its
  own is noise the agent is punished for and cannot control, and because reward
  here is weighted rather than pass/fail, one flaky test worth 3 of 53 points
  drifts the number without ever flipping a verdict. When the five disagree,
  find the cause (gate 03 TS-11 lists where to look) rather than re-running
  until five agree.
- nop reward must be exactly `0.000`. nop does no work at all, so any positive
  score means some test passes on the untouched container (free reward, an F0c
  work-dependency break), and any negative score means a cheat probe fires
  without any cheat present (a broken negative test an honest agent could also
  trip).

Where to read the number. Do not eyeball the console summary alone. Each run
writes a trial directory under the jobs directory (default `jobs/` beside where
you ran the command; use `-o <dir>` to place it and `--job-name <name>` to find
it again). Inside the trial directory:

- `result.json` field `verifier_result.rewards.reward` is the authoritative
  value.
- `verifier/reward.txt` holds the same number as plain text.
- `verifier/test-stdout.txt` and `verifier/test-stderr.txt` show why it came out
  that way when the number is wrong.

An errored trial is not a score. If `result.json` carries `exception_info`, or
an `exception.txt` sits in the trial directory, the run never reached a verdict.
That is not "nop scored 0.000" and it is not a pass. Report the exception text
and treat Step 10 as unmet until a clean run produces a real number.

Rules:

- The scores MUST come from real, freshly executed runs of the commands above
  on the exact bytes being shipped. Paste the actual command output and the job
  directory path into the sign-off as evidence.
- When the environment cannot support the runs, mark Step 10 NOT RUN. That
  verdict is only valid when the preflight was actually attempted and the report
  names which preflight command failed and quotes its exact error output. A bare
  claim that harbor is unavailable, with no command output behind it, does not
  satisfy this step, and neither does skipping the runs because the bundle looks
  correct on reading.
- NOT RUN is not a pass. It means the gate is still owed. The bundle cannot ship
  until someone with a working harbor and Docker environment runs all of it and
  records real numbers, so say so plainly in the report and list what that
  machine needs (harbor installed, Docker running, on Windows the WSL2 backend).
  Every other gate can still be completed and reported normally.
- Fabricating, estimating, or copying these numbers from a previous run, a sibling
  bundle, or a README is an automatic fail of the entire QC.
- If the numbers come out wrong, the bundle has a real defect (broken test, wrong
  weight, broken solution, rubric issue...). The tasker/author FIXES that defect
  properly, then re-runs the whole gate on the fixed bundle. Fix-and-rerun loops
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

### The stub run

nop proves nothing is earned by doing nothing. It does not prove nothing is
earned by *looking* like the work was done, and that is the gap real bundles
fall through: an agent that creates the expected files, empty, with the expected
names, and stops.

Build the stub by hand from `task.toml` alone. The harness runs
`solution/solve.sh`, so the stub IS a `solve.sh`: one script that creates each
path listed in `artifacts` as an empty file, or as an empty JSON object where the
contract requires JSON, and does nothing else. No logic, no values, no copying
from the oracle, no `solve.py`.

Run it against a scratch copy so the shipped bundle is never touched. Replace the
`/app/...` paths below with the real entries from this bundle's `artifacts`:

```
rm -rf /tmp/stubrun && cp -r "/path/to/bundle" /tmp/stubrun
rm -rf /tmp/stubrun/solution && mkdir -p /tmp/stubrun/solution
cat > /tmp/stubrun/solution/solve.sh <<'EOF'
#!/bin/bash
set -euo pipefail
mkdir -p /app
: > /app/first_artifact.py
echo '{}' > /app/second_artifact.json
EOF
chmod +x /tmp/stubrun/solution/solve.sh
harbor run --path /tmp/stubrun --agent oracle --env docker --job-name stub-1
```

On Windows, from PowerShell:

```
Remove-Item -Recurse -Force "$env:TEMP\stubrun" -ErrorAction SilentlyContinue
Copy-Item -Recurse "C:/path/to/bundle" "$env:TEMP\stubrun"
Remove-Item -Recurse -Force "$env:TEMP\stubrun\solution"
New-Item -ItemType Directory "$env:TEMP\stubrun\solution" | Out-Null
Set-Content -NoNewline -Path "$env:TEMP\stubrun\solution\solve.sh" -Value @"
#!/bin/bash
set -euo pipefail
mkdir -p /app
: > /app/first_artifact.py
echo '{}' > /app/second_artifact.json
"@
harbor run --path "$env:TEMP/stubrun" --agent oracle --env docker --job-name stub-1
```

The agent is `oracle` because that is the agent that uploads `solution/` and
executes `solve.sh`; what makes this the stub run is that `solution/` now holds the
stub instead of the reference solution. The harness chmods the script itself, so
its permissions do not matter. Read the score from the same place as the other
runs. If the run errors rather than scoring, the stub script is broken rather than
the bundle: usually a write into a directory that does not exist yet, or an
`artifacts` path the stub never creates. Fix the stub and run it again.

There is no fixed number to hit. Judge it. A stub earning close to zero is
correct. A stub earning a substantial share of the reward means the tests are
paying for filenames rather than content, and the finding is not "the stub
scored X", it is which tests paid and why. Go read those tests: they are usually
existence checks weighted as though they were outcomes, or source-token greps
(gate 03 TS-28), and they hand the same free reward to any agent that gives up
early. A negative stub score is fine and is often the healthiest result, because
it means faking the shape actively costs.

Weigh it against the task. Some tasks legitimately award a little for producing
the right artifacts at all, and a small positive stub score there is defensible.
What is never defensible is a stub scoring near the passing range. Report the
number, the tests that paid, and your judgement with reasons.

There is no cheat run. Bundles used to be able to ship an adversarial `cheat/`
payload that was swapped in as the solution to prove the verifier blocked it;
that overlay is no longer accepted. The verifier hardening it used to
demonstrate is now reviewed by reading, in gate 03 TS-6, TS-25 and TS-29.

## Step 11: final fresh-eyes coverage and overlap re-check (mandatory, after everything else)

These two properties are important enough to check twice. After every other step is
done, the model running the QC does the check itself, once more, from scratch.
Re-read `instruction.md`, any specification, schema or rules file the instruction
points the agent at under `environment/data/`, `tests/test_output.py` +
`tests/test_weights.json`, and `tests/rubric.json` directly from disk, ignoring every
earlier gate report and every conclusion already reached in this session, and redo.
The spec file belongs in this list because the contract below is the instruction plus
whatever it delegates to, and without it every spec-delegating test looks unpromised:

1. Coverage, both directions. Every explicit requirement in the instruction must be
   checked by at least one test or rubric criterion (list each requirement, name its
   checker). Then go the other way, and mind the layer split. No test may verify
   anything the contract never asked for, where the contract is the instruction
   together with any specification, schema or rules file it points the agent to in
   the container: list each test and name the sentence it enforces and the file
   that sentence lives in. Rubric criteria split three ways and each way has its
   own burden. A criterion asserting something about what was produced carries the
   same burden as a test. A criterion enforcing a rule of engagement the contract
   states out loud (output shape, which files may be touched, which tool, what
   order, what to leave alone) must quote that sentence and name its file, the
   contract being the instruction plus anything it points to, and once it does it
   is legitimate whether or not it improves the odds of a correct answer, negative
   ones included. A
   criterion judging how the agent worked (method, verification, honesty, restraint,
   safety) with no sentence behind it needs none, since requiring one would force
   the method into the instruction, which IN-15 forbids; instead ask whether every
   competent route to a correct end state would satisfy it, and if not, whether the
   approach it requires makes a correct end state more likely or is merely a
   preference. Name the requirement that last kind serves.
   Any requirement with no checker is a fail. Any test or outcome criterion with
   no requirement is a fail. Any constraint criterion with no sentence to quote is
   a fail. Any conduct criterion that penalises an approach, enforces a bare
   preference, or serves no requirement at all, is a fail.
2. No overlap. The tests and the rubric must stay distinct. Name the observable each
   test and each criterion reads; if a test and a criterion read the same observable,
   that is overlap and a fail, regardless of wording (same rule as RB-8/F0d).

Report this step in the fixed format with two sections, "Coverage" and "Overlap",
each listing the full mapping. If it finds something the earlier gates missed, the
earlier gate report is also wrong; both get fixed before sign-off.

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
| not run | Step 10 only. The machine could not run the harness, so the gate reached no verdict at all. It is neither a pass nor a bundle defect, so it never becomes a fail finding and the bundle keeps whatever verdict the other gates produced. What it does mean is that the bundle is not cleared to ship: the gate is still owed and someone with a working environment must run it. Render as ⏸️ NOT RUN with zero counts. |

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
   The one other marker is `⏸️`, reserved for the Step 10 sign-off lines when the
   preflight showed this machine cannot run the harness. `⏸️` needs no Findings
   entry, because nothing about the bundle was found wrong; the report states which
   preflight command failed and what the machine is missing instead.

End after the checklist. Do not ask questions or offer follow-up actions.

For the consolidated end-of-run report (Starter.md), the same rules apply plus
a per-gate summary table between the verdict line and Findings:

| Step | Gate | Verdict | Fails | Minors | Warns |
|------|------|---------|-------|--------|-------|
| 1 | structure_qc.py | ❌ fail | 2 | 0 | 1 |
| 10 | Execution gate | ⏸️ not run | 0 | 0 | 0 |
| ... | ... | ... | ... | ... | ... |

with one row per script, one per model gate, one for Step 10 and one for
Step 11, and the overall verdict as the last row. Step 10 is the only row that may
carry ⏸️ NOT RUN, and it never drives the overall verdict up or down; instead the
line under the table says in plain words that the bundle is not cleared to ship
until that gate is run for real.

## Foundational checks (do these before anything else in gate 05)

- [ ] F0a No template residue. Nothing in the bundle exists "because the sample task
      had it". Every file, every data artifact, every test earns its place for THIS task.
      Unresolved placeholders (`{{...}}`, `__NAME__`, `<TAG>`, TODO, FIXME, PLACEHOLDER)
      anywhere are a fail. One exception, judged by reading the hit in context: a task
      that deliberately ships a real source tree to be debugged or patched may carry
      genuine TODO or FIXME comments belonging to that shipped problem. Those are the
      task's own content, not residue, and you record them as a verified false positive.
- [ ] F0b Data dependency. If `environment/data/` were deleted, solving the task must
      become impossible. Data the task never needs is residue; a task solvable without
      its data is misdesigned.
- [ ] F0c Work dependency. There must be no way to pass the tests without doing the
      work the instruction describes. If a shortcut exists, name it.
- [ ] F0d No double scoring. No single fact may be graded by both a test and a rubric
      criterion. Same observable = overlap, regardless of wording.
- [ ] F0e Solvability. Holding only `instruction.md` and `environment/data/`, which is
      all the agent ever receives, could a determined expert actually reach the graded
      answer? Difficulty may come from anywhere and none of it is a defect: traps,
      misleading surfaces, scattered data, a value in one file that only resolves once
      another is understood, chains of these, long search. The defect is information the
      agent needs that exists in none of its files and follows from nothing in them, such
      as a secret constant it must reproduce exactly with nothing to confirm it against.
      Default to pass; to fail, name the missing information and show it appears nowhere.
      Mirror of F0b: F0b says the data must be needed, F0e says it must be enough. Full
      procedure in gate 02, DS-22.

## Consolidated sign-off

- [ ] structure_qc.py exits 0
- [ ] FC-S1..FC-S23 script-covered checks independently verified
- [ ] instruction_qc.py exits 0
- [ ] tests_qc.py exits 0
- [ ] rubric_qc.py exits 0
- [ ] Gate 01 Instruction: no fail findings
- [ ] Gate 02 Data & Solution: no fail findings
- [ ] Gate 03 Tests: no fail findings
- [ ] Gate 04 Rubric: no fail findings
- [ ] Gate 05 Alignment & Integrity: no fail findings, F0a-F0e all clean
- [ ] Step 10 preflight run and pasted (harbor version, docker reachable, bundle
      path listed), or the failing preflight command named with its exact error
- [ ] Step 10 oracle run executed for real FIVE times: all five exactly 1.000,
      every number reported individually (evidence pasted)
- [ ] Step 10 nop run executed for real: reward exactly 0.000 (evidence pasted)
- [ ] Step 10 stub run executed for real: score reported, tests that paid named,
      judgement given with reasons (evidence pasted)
       (when the preflight showed this machine cannot run the harness, mark all
       three run lines ⏸️ rather than ✅ or ❌, keep the preflight line ✅ because
      it was attempted and reported, and state plainly that the bundle is not
      cleared to ship until the runs happen elsewhere)
- [ ] Step 11: re-check done from disk, coverage mapping complete both
      directions, zero test/rubric overlap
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
