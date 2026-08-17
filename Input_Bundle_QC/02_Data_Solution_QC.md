# Gate 02 - Data, Environment & Solution QC

The files under review are `environment/` (Dockerfile + data/) and `solution/` of one
input bundle. To judge them you also open, read-only, `instruction.md` (DS-3, DS-11,
DS-20, DS-21, DS-22), `task.toml` (DS-12, DS-15) and `tests/test_output.py` with
`tests/test_weights.json` (DS-16). Your findings are still about the data, the
environment and the solution; defects inside those other files belong to their own
gates. If you were not given the bundle path, ask for it and stop.

There is no script for this gate alone; `structure_qc.py` already verified the tree,
flat data folder, and dash sweep. Your job is semantic: is the data right for THIS
task, does the container actually support the task, and does the oracle actually
solve it.

## Mindset

The data folder is the world the agent lives in. It must be necessary (task
unsolvable without it, DS-2), referentially complete and truthful (everything the
instruction points at is really there and the claims about it are true, DS-3),
enough to actually solve the task (DS-22, the one that matters and the one DS-3
does NOT give you), and clean (nothing leaks the answer, DS-4). The Dockerfile
decides solvability too: a single missing binary makes an otherwise perfect task
score zero for every honest agent.
The solution is the proof the task is solvable; treat it as evidence, not decoration.

## environment/data/ rules

- DS-1 Non-empty and flat (no subfolders). Script-checked; re-verify visually.
- DS-2 Necessary: deleting data/ must make the task unsolvable. If the agent could
  complete the task without ever opening the data, the data is residue - fail.
- DS-3 Referentially complete and truthful: every data file the instruction
  references exists here with the exact name; every claim the instruction makes
  about the data (counts, formats, fields, examples) is true of the actual bytes.
  Open the files and verify, never infer from file name only. Note this is a much
  weaker property than the data being enough to solve the task, which is DS-22.
  A bundle can pass DS-3 cleanly and still be impossible.
- DS-4 NO ANSWERS IN DATA - strict, no exceptions. Nothing under data/ may contain,
  encode, or make trivially derivable the expected final output of the task. A
  `*.solution.*` file, an answer key, a "labelled" file whose labels are the graded
  output, expected-output examples that the tests grade against - all fail.
  (Known real case: cache-adversary-synthesis shipped example_1.solution.json - that
  was a confirmed leak.)
  What is NOT a leak: a document describing the format, schema, protocol or rules
  the agent must work to. Contract material tells the agent what shape the answer
  takes; it does not hand over the answer, and a prompt is allowed to point at such
  a file instead of restating it (IN-8). So do not report one merely for existing.
  Read it before deciding, because the line is about content and not about the file
  being called a specification: a worked example carrying the graded values, a table
  of expected outputs, a walkthrough that computes a graded result, or prose stating
  the answer to a case anything grades is a leak whatever the document is titled.
  Confirm the answer genuinely is not recoverable by reading it, then move on.
- DS-5 No template residue: a partial spec with "(redacted)" sections, generic
  sample_NNN/field_NNN corpora, or any file that reads as boilerplate from another
  task is a fail. The known-bad inherited pattern is a `<TAG>-v1.0-DRAFT.md` spec
  with redacted sections - its presence is an automatic fail. Data must be curated
  for this task per the task guidelines.
- DS-6 Data files must make sense for the task story: formats parse, sizes are
  reasonable, damaged files are damaged on purpose (and the instruction says so).
- DS-7 No em/en dashes in text data files (script-checked bundle-wide; re-verify any
  file the script skipped as binary if it is actually text).
- DS-8 No canary strings in any data file (agent-visible surface). The script's
  sweep matches the word "canary" case-insensitively, so a task whose own subject
  matter uses the term (canary releases, canary deployments) trips it. Read the
  hit: a benchmark canary marker is a fail, ordinary domain vocabulary in the
  task's own data is a verified false positive.

## environment/Dockerfile rules

- DS-9 Must never COPY tests/, solution/ or cheat/ content into the agent image,
  in any form. The optional cheat/ overlay is an author-side calibration payload;
  it must never enter any image.
- DS-10 Must end up with the data at /app/data (the conventional `COPY data /app/data`).
  If data is placed elsewhere, the instruction must consistently use that path.
- DS-11 Solvability: every tool, interpreter, package or library that the instruction
  or the reference solution needs must be installed by this Dockerfile. Compare the
  instruction's demands and solve.sh/solve.py imports line by line against what the
  image installs. A named-but-missing tool is a fail.
- DS-12 Network policy respected: read `allow_internet` from task.toml first.
  When it is false, the task must be solvable without network: anything the agent
  needs must be baked in at build time, and any runtime download (pip install
  inside the task flow, curl to the internet described in the instruction) is a
  fail. When it is true, be lenient and raise nothing about network access on its
  own: the task does not have to ask for the network, explain what it would be
  used for, or mention it at all, since the agent may decide to use it for its
  own reasons. Only two things are findings here. First, a contradiction, meaning
  some layer denies network use while the policy allows it. Second, fragility,
  meaning the ORACLE itself depends on an outside endpoint that could change or
  disappear, which makes the bundle's own solvability unstable.
- DS-13 No secrets, no host paths, no `--privileged` assumptions, nothing that only
  works on the author's machine.

## solution/ rules

- DS-14 solve.sh exists and is the entrypoint. solve.py is optional;
  if absent, solve.sh alone must carry the full solution.
- DS-15 The oracle must genuinely do the work: read the inputs, compute, and write
  every declared artifact to the exact paths the instruction promises. An oracle that
  copies a prebaked answer into place without computing it is a fail (it proves
  nothing about solvability and hides broken tasks).
- DS-16 Walk through solve.sh mentally against the tests: would it plausibly score
  1.0? Every artifact produced, formats matching what tests expect, edge cases the
  tests grade actually handled. If you can name a test it would fail, that is a fail.
- DS-17 The oracle MAY read environment/data/ (allowed - it runs in the agent
  container where /app/data exists).
- DS-18 The oracle must never read or reference tests/ (test_output.py, weights,
  rubric) - an oracle that peeks at the grader is a fail. It must equally never
  invoke or reference anything under the optional cheat/ overlay: the honest
  solution and the adversarial payload must stay fully independent.
- DS-19 Idempotency: running solve.sh twice should not corrupt the result - warn only.
- DS-20 Stack conformance: solution code must respect constraints the instruction
  imposes on the agent (stdlib-only, specific language, etc.). If the instruction
  binds the agent to constraints the oracle itself violates, flag it.
- DS-21 The oracle obeys the instruction, independently of the tests. Passing
  every test (DS-16) is NOT proof: tests undercover, and an oracle can score
  1.0 while violating a stated rule no fixture happens to trigger. Walk the
  oracle's logic against every rule the instruction states, including rules no
  test exercises. Ordered logic deserves special care: when the instruction
  states a precedence or tie-break chain ("check A before B before C"), read the
  oracle's actual check order and compare it pairwise against the stated chain.
  The oracle is the ground truth of the task; when it disagrees with the
  instruction, every agent that obeys the prompt gets punished for the oracle's
  bug. Any divergence between stated rule and oracle behaviour is a fail, even
  when no current test would catch it.
- DS-22 Solvable from what the agent actually receives. This is the mirror of
  DS-2: DS-2 asks whether the data is needed, this asks whether it is enough.
  Close `solution/` and `tests/` in your head and hold only what the agent holds,
  which is `instruction.md` plus everything under `environment/data/`. Nothing
  else reaches the agent.
  One question: could a determined expert, given unlimited time and skill and
  nothing but those files, actually arrive at the graded answer? If yes, this
  check passes, however brutal the task is.
  Difficulty is the point and it may come from anywhere. Traps, deliberately
  misleading surfaces, rules that only show themselves under one specific
  condition, data scattered across many files, a value in one file that only
  makes sense once another file is understood, chains where each step unlocks the
  next, edge cases that punish a naive reading, long grinding search. None of
  that is a defect and none of it belongs in your report. Working it out is the
  agent's job, and a task that gives up its answer easily is a worse task.
  The defect is different in kind: information the agent needs that exists in
  none of its files and follows from nothing in them. The clearest case is a
  value the agent must reproduce exactly while nothing it can see constrains or
  confirms it, such as a secret key, a private label, or an arbitrary constant
  taken from the author's head. There the agent has nothing to reason from and no
  way to tell a right guess from a wrong one, so skill stops mattering and the
  task is impossible rather than hard.
  Default to pass. To fail this check you must do two things: name the exact
  piece of information the solver cannot obtain, and show that it appears in no
  agent-visible file and follows from nothing in them. If you cannot do both, the
  task is hard, not impossible, and it passes.

## Checklist (copy verbatim into your report)

- [ ] DS-1 data/ non-empty and flat
- [ ] DS-2 data necessary: task unsolvable without it
- [ ] DS-3 every referenced file present, every claim about the data true
- [ ] DS-4 no answers or answer-derivable content in data/
- [ ] DS-5 no template residue, no redacted-spec pattern
- [ ] DS-6 data internally consistent with the task story
- [ ] DS-7 no em/en dashes in text data
- [ ] DS-8 no canary strings in data
- [ ] DS-9 Dockerfile copies nothing from tests/, solution/ or cheat/
- [ ] DS-10 data lands at /app/data (or path used consistently)
- [ ] DS-11 every needed tool/library installed in the image
- [ ] DS-12 declared network policy respected (offline-solvable when false)
- [ ] DS-13 no secrets, host paths, or machine-specific assumptions
- [ ] DS-14 solve.sh present, entrypoint; solve.py optional
- [ ] DS-15 oracle computes the answer, does not paste it
- [ ] DS-16 oracle would plausibly score 1.0 against the tests
- [ ] DS-17 oracle data reads confirmed legal
- [ ] DS-18 oracle never touches tests/ or cheat/
- [ ] DS-19 solve.sh idempotent (warn only)
- [ ] DS-20 oracle respects the constraints imposed on the agent
- [ ] DS-21 oracle obeys every instruction rule, including rules no test triggers
- [ ] DS-22 solvable from instruction.md + data/ alone (hard is fine; only
      genuinely unreachable information fails)

## Severity guide

fail: DS-2, DS-3, DS-4, DS-5, DS-8, DS-9, DS-11, DS-12, DS-13, DS-15, DS-16,
DS-18, DS-20, DS-21 violations; DS-10 when the instruction and image disagree on
the data path (solvability break); DS-22 information the solver needs that is
unreachable from every agent-visible file, making the task impossible not hard.
minor: small data inconsistencies with no grading impact, cosmetic Dockerfile issues.
warn: DS-19, style choices, judgment calls you want the tasker to see.

Report in the fixed output format from Final_checklist.md: the verdict line first
(❌ FAIL / 🟡 MINOR / ⚠️ WARN / ✅ PASS, with counts), then Findings grouped by
severity with quoted evidence and Bug/Error vs Suggestion/Improvement, then the
checklist above with every item marked ✅ or ❌, then stop.
