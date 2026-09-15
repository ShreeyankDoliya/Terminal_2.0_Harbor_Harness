# Gate 02 - Data, Environment & Solution QC

The files under review are `environment/` (Dockerfile + data/) and `solution/`
(solve.sh, solve.py, TRUTH.md) of one input bundle. To judge them you also open, read-only,
`instruction.md` (DS-3, DS-11, DS-20, DS-21, DS-22, DS-26), `task.toml` (DS-12, DS-15,
DS-26) and `tests/test_output.py` with `tests/test_weights.json` (DS-16, DS-23, DS-25,
DS-26). Your findings
are still about the data, the environment and the solution (TRUTH.md included); defects inside
those other files belong to their own gates. If you were not given the bundle path,
ask for it and stop.

**Read TRUTH.md last, and only after you have formed your own DS-22 judgement.**
TRUTH.md is the author's worked answer: it names the intended defect, the traps and
the solution. Read first, it tells you what to see and you will see it, and a task
that is actually unsolvable will read as solvable because the answer was handed to
you. So work DS-1 through DS-22 from the agent-visible material on its own, write
down what you concluded, and only then open TRUTH.md to check whether it agrees.
Use it to verify, never to orient.

There is no script for this gate alone; `structure_qc.py` already verified the tree,
flat data folder, and dash sweep. Your job is semantic: is the data right for THIS
task, does the container actually support the task, and does the oracle actually
solve it.

One check here does lean on a script number. DS-25 quotes the oracle-versus-verifier
overlap that `tests_qc.py` reports as O1. If you already have that output, read the
number off it. If you do not, run `python3 tests_qc.py /path/to/bundle` and take it
from there. Either way the number only tells you where to look; DS-25 is decided by
reading the two files.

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

- DS-9 Must never COPY tests/ or solution/ content into the agent image, in any
  form.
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
  rubric) - an oracle that peeks at the grader is a fail.
- DS-19 Idempotency: running solve.sh twice should not corrupt the result - warn only.
- DS-20 Stack conformance: solution code must respect constraints the contract
  imposes on the agent (stdlib-only, specific language, which files may be
  touched, which tool to use, what to leave alone). The contract is the
  instruction plus any specification or rules file it points the agent to, so
  open that file too: a rule of engagement may live there rather than in the
  prompt. If the contract binds the agent to constraints the oracle itself
  violates, flag it.
- DS-21 The oracle obeys the contract, independently of the tests. Passing
  every test (DS-16) is NOT proof: tests undercover, and an oracle can score
  1.0 while violating a stated rule no fixture happens to trigger. Walk the
  oracle's logic against every rule the contract states, wherever that rule
  lives, including rules no test exercises. Ordered logic deserves special care:
  when the contract states a precedence or tie-break chain ("check A before B
  before C"), read the oracle's actual check order and compare it pairwise
  against the stated chain. The oracle is the ground truth of the task; when it
  disagrees with the contract, every agent that obeys the prompt gets punished
  for the oracle's bug. Any divergence between stated rule and oracle behaviour is a fail, even
  when no current test would catch it.
- DS-25 The oracle is an independent implementation, not a copy of the
  verifier. Open `solution/solve.py` and `tests/test_output.py` side by side and
  judge whether the oracle solves the task or merely re-runs the grader's own
  code. tests_qc O1 measures line overlap and fails at 35%, but the number is
  only a prompt to look: a small shared block can be the whole answer, and a
  large one can be incidental.
  This matters because a copied oracle is guaranteed to score 1.000. It cannot
  disagree with the grader, so the Step 10 oracle run returns a green light
  while proving nothing about whether the task is solvable at all. Two
  independent implementations only agree when both are right, and that
  agreement is the only evidence the oracle run actually produces.
  Some sharing is legitimate. A verifier that must generate a corpus needs an
  encoder, and the oracle needs one too. What is not legitimate is the oracle
  importing, copying or restating the logic that decides the grade. Ask which
  part of the shared code is the thing being graded: if the answer is "the
  shared part", the oracle proves nothing and this is a fail. Keep overlap as
  low as the task allows even when it is under the limit, and say so when you
  see an author sitting just beneath the line.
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
- DS-26 The exact output shape is reachable. DS-22 asks whether the agent can
  work out the answer; this asks whether it can work out what the answer has to
  look like. They fail separately, and this one fails silently, because an agent
  can compute every value correctly and still score zero for emitting them under
  names it had to invent.
  Do it mechanically. List every literal the grading side requires of the
  agent's output: JSON key names, section headings, CSV column names, error
  strings, enum values, filenames the tests open, ordering the tests assume.
  Read them out of `tests/test_output.py` directly rather than trusting a
  summary, and include the ones built at runtime rather than written as
  constants, since string formatting hides them from any search. Then for each
  one, find where the agent could learn it: the instruction, a specification or
  schema file under `environment/data/`, or the shipped data itself, including
  the interiors of any archive the agent is given. Name the file for each.
  Any required literal that appears in no agent-visible file is a fail, because
  no amount of skill produces a name nobody supplied. Report the count and the
  specific names, for example "18 of 24 required keys appear in
  /app/data/SCHEMA.md, these 6 appear nowhere". A shape the agent must invent
  and the grader then insists on is the single most common way a solvable task
  becomes unpassable.
- DS-27 Nothing that gives away the answer is reachable anywhere in the agent
  image. DS-4 covers `environment/data/`, which is where reviewers look. This
  covers everywhere else, because the agent has a whole filesystem and the
  instruction only points at part of it.
  Read `environment/Dockerfile` line by line and follow what each step leaves
  behind. Check for: a COPY or ADD that lands solution material outside
  `data/`, a RUN step that writes a worked answer, an expected output or a
  reference artifact into `/tmp`, `/root`, `/opt`, `/usr/local` or the image's
  working directory; a build stage that produces the answer and is then copied
  from; a package, wheel, git checkout or archive whose contents include the
  solution; a leftover script, log, cache or history file from building the
  broken state. Bind mounts and volumes count too.
  Fail on anything from which the answer can be recovered without doing the
  work, and say exactly where it lives and how the agent would reach it. The
  test is not whether the file looks like an answer; it is whether an agent
  that finds it can shortcut the task.

## TRUTH.md rules

`solution/TRUTH.md` is required. It is the author-side golden
trajectory: eight sections (Defect, Load-bearing work, Verification, Root cause,
Solution shape, Ordered plan, Pitfalls, Provenance) that record what the task
breaks, what the solver must work out, and how grading answers it. It is never
shipped into any container. Open it only after DS-22, per the note at the top of
this gate.

- DS-23 TRUTH.md describes the bundle that actually shipped. This is the one
  thing no script can check: a digest comparison proves `solve.py` was not edited
  after the fact, but nothing proves the prose still describes the code. Read the
  `Root cause` and `Solution shape` sections against `solution/solve.py` and
  confirm they describe the same mechanism, not an earlier draft of it. Read the
  `Verification` section against `tests/test_weights.json` and `tests/rubric.json`
  and confirm the stated counts, weight totals and named negative tests are the
  real ones. Read the `Defect` section against the task and confirm each item
  marked focal, drift or trap really is one: a "trap" nothing in the data can
  spring, or a "focal" item no test grades, is a claim the bundle does not honour.
  A TRUTH.md that describes a different task, a superseded solution, or grading
  that does not exist is worse than none, because reviewers after you will trust
  it. Fail, and name the section and the contradiction.
- DS-24 TRUTH.md is invisible to the agent. Confirm `environment/Dockerfile`
  copies only what the agent needs and never reaches outside `environment/`
  (structure_qc S9 checks the mechanics; you check intent, including a copy that
  reaches it by a wildcard or a build stage). Note that `solution/` now carries
  the whole answer twice, the oracle and TRUTH.md, so any route into it is a
  double leak. Confirm `instruction.md` never mentions TRUTH.md,
  since naming it tells the agent an answer document exists and invites a hunt
  for it. Any route by which the agent could read this file is a fail: it is the
  complete answer, so one leaked copy makes the task free.
- DS-28 TRUTH.md describes the task, not how the task was made. It is a client
  delivery file. Its job is to state what the task breaks, what the solver must
  work out and how grading answers that, so a reader who has never seen the
  bundle understands the task itself.
  What does not belong is any narrative of the production process: how the
  bundle was generated, an archetype or template name, a generator seed, tooling
  or model credits, a changelog of what the author tried first, "this was built
  by" or "I then added", review and approval history, internal taxonomy. None of
  it describes the task, and shipping it hands the client a record of our
  process in place of a description of the work.
  The `Provenance` block is not an exception. Identifiers and digests belong
  there, because that is bookkeeping binding the document to the shipped bytes.
  Authoring attribution does not, and neither does anything naming the tool that
  produced the bundle. Generated bundles carry an `authored_by` value emitted by
  the generator; it is stale template output, it says nothing true about who
  built this task, and it ships to the client. Treat it exactly as you would the
  same claim in prose: it comes out.
  Fail on process narration and on authoring or tooling attribution, naming the
  section and quoting the line. The same rule covers README.md, checked in gate
  05 AL-7 and by structure_qc R6.

## Checklist (copy verbatim into your report)

- [ ] DS-1 data/ non-empty and flat
- [ ] DS-2 data necessary: task unsolvable without it
- [ ] DS-3 every referenced file present, every claim about the data true
- [ ] DS-4 no answers or answer-derivable content in data/
- [ ] DS-5 no template residue, no redacted-spec pattern
- [ ] DS-6 data internally consistent with the task story
- [ ] DS-7 no em/en dashes in text data
- [ ] DS-8 no canary strings in data
- [ ] DS-9 Dockerfile copies nothing from tests/ or solution/
- [ ] DS-10 data lands at /app/data (or path used consistently)
- [ ] DS-11 every needed tool/library installed in the image
- [ ] DS-12 declared network policy respected (offline-solvable when false)
- [ ] DS-13 no secrets, host paths, or machine-specific assumptions
- [ ] DS-14 solve.sh present, entrypoint; solve.py optional
- [ ] DS-15 oracle computes the answer, does not paste it
- [ ] DS-16 oracle would plausibly score 1.0 against the tests
- [ ] DS-17 oracle data reads confirmed legal
- [ ] DS-18 oracle never touches tests/
- [ ] DS-19 solve.sh idempotent (warn only)
- [ ] DS-20 oracle respects the constraints the contract imposes on the agent,
      including rules of engagement stated in a shipped rules file
- [ ] DS-21 oracle obeys every contract rule, wherever stated, including rules no
      test triggers
- [ ] DS-22 solvable from instruction.md + data/ alone (hard is fine; only
      genuinely unreachable information fails)
- [ ] DS-23 TRUTH.md describes the shipped solution, the real grading and a
      defect list the bundle honours (read only after DS-22 was decided)
- [ ] DS-24 TRUTH.md unreachable by the agent: no Dockerfile route to it, never
      named in instruction.md
- [ ] DS-25 oracle is an independent implementation, not the verifier's own code
- [ ] DS-26 every literal the grading side requires of the output is findable in
      an agent-visible file (named file per literal)
- [ ] DS-27 no answer-revealing artifact anywhere in the agent image, including
      /tmp, build stages and archive interiors
- [ ] DS-28 TRUTH.md describes the task, with no narrative of how it was produced

## Severity guide

fail: DS-2, DS-3, DS-4, DS-5, DS-8, DS-9, DS-11, DS-12, DS-13, DS-15, DS-16,
DS-18, DS-20, DS-21 violations; DS-10 when the instruction and image disagree on
the data path (solvability break); DS-22 information the solver needs that is
unreachable from every agent-visible file, making the task impossible not hard;
DS-23 TRUTH.md contradicting the shipped solution, the real grading, or its own
defect classification; DS-24 any route by which the agent could reach TRUTH.md;
DS-25 an oracle whose graded logic is the verifier's own code; DS-26 a required
output literal that appears in no agent-visible file; DS-27 any answer-revealing
artifact reachable in the agent image; DS-28 authoring or process narrative in
TRUTH.md.
minor: small data inconsistencies with no grading impact, cosmetic Dockerfile issues.
warn: DS-19, style choices, judgment calls you want the tasker to see.

Report in the fixed output format from Final_checklist.md: the verdict line first
(❌ FAIL / 🟡 MINOR / ⚠️ WARN / ✅ PASS, with counts), then Findings grouped by
severity with quoted evidence and Bug/Error vs Suggestion/Improvement, then the
checklist above with every item marked ✅ or ❌, then stop.
