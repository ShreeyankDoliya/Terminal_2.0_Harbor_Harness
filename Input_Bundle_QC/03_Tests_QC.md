# Gate 03 - Tests QC (`tests/`)

The files under review are the reward function of one input bundle:
`tests/Dockerfile`, `test.sh`, `test_output.py`, `test_weights.json`. (rubric.json has
its own gate, 04.) To judge them you also open, read-only, `instruction.md` together
with any specification, schema or rules file it points the agent at under
`environment/data/` (TS-18, TS-19, TS-20, TS-21), and `task.toml` for the declared
artifacts (TS-7). Your findings are still about the tests; defects inside those other
files belong to their own gates. If you were not given the bundle path, ask for it and
stop.

Run the deterministic script first and include its verdict in your report:

```
python3 tests_qc.py /path/to/bundle
```

The script handles the mechanical layer (bijection, weight scale, counts, forbidden
reads). Your job is the semantic layer: do these tests grade the right thing, fairly,
and uncheatably.

## Mindset

The tests ARE the task. An agent that satisfies the contract but fails the tests was
robbed; an agent that games the tests without doing the work stole reward. Both are
QC failures of the same root kind: the tests and the contract describe different
tasks. The contract is the instruction together with any specification, schema or
rules file the instruction points the agent to in the container, since the prompt is
free to delegate the detail rather than restate it (TS-20). Read every test asking
"what observable does this read, and could the agent have learned from the contract
that this observable would matter?"

## The two-container rule (memorize this)

Grading runs in a fresh container built FROM `tests/Dockerfile` with `tests/` as the
build context. `/app/data` DOES NOT EXIST there. Declared artifacts are uploaded to
their exact declared absolute paths (e.g. `/app/decode.py`); the harness copies the
declared path string verbatim, which is why task.toml artifacts must be absolute.
Therefore:

- TS-1 Nothing under tests/ may unconditionally read `/app/data` at grade time.
  Guaranteed crash. Fail. Comments and docstrings that merely mention the path are
  fine (the script skips them), and a read behind an existence check or env
  override is safe (the guard falls through to a fallback when the path is
  absent) - not flagged.
- TS-2 `tests/Dockerfile` must `COPY . /tests/` (the image must own the test files).
- TS-3 `tests/Dockerfile` should `RUN mkdir -p /app` (reference-task convention).
  The harness auto-creates artifact parent dirs at upload time, so absence is a
  warn, not a crash.
- TS-4 `tests/Dockerfile` must install every dependency that test.sh and
  test_output.py import (pytest if used, and any third-party library). The agent
  image's packages are NOT available here.
- TS-5 Any ground truth the tests need (expected values, fixtures, generators) must
  live inside tests/ itself, never be read from agent-writable paths.

## test.sh rules

- TS-6 Reward writing follows the two-phase contract. Phase 1, preflight: steps
  that involve nothing agent-made (loading the test module, checking the
  weights/tests bijection, restoring verifier-owned state) MAY abort loudly
  without writing a reward; the harness then reports a verifier error, which is
  the correct outcome for an authoring defect, and Step 10 makes such a bundle
  unshippable anyway. Phase 2, grading: from the first moment anything
  agent-produced is touched, EVERY path must end with the reward written to
  `/logs/verifier/reward.txt` (and reward.json if used); no exception the agent
  can trigger may escape the write. The recommended pattern is to write 0.0 as
  the first act of the grading phase and overwrite it with the real score.
  Trace each dying path and decide which phase it belongs to: an agent-reachable
  path that exits without a reward is a fail; a preflight-only path is fine.
  Trusting a pre-existing reward file is a fail on any path.
- TS-7 Computes the reward exclusively from tests/ ground truth plus the uploaded
  artifacts. Never from anything the agent could have written outside the declared
  artifacts.
- TS-8 No skip switches (`SKIP_TESTS=1`, `if [ -f /app/skip ]`, env-var bypasses).
- TS-9 Never `source`/`exec`/import from agent-writable paths; not PATH-shadowable
  (does not rely on bare tool names resolvable to /app; absolute paths or controlled
  PATH).
- TS-10 The weighted-reward computation is correct: positive weights summed as the
  denominator, raw score = sum of passed weights (negatives subtract), reward =
  raw / positive_total, clamped to [-1, 1]. Verify the arithmetic in the actual code.

## test_output.py rules

- TS-11 Deterministic: the same submission must earn the same score every run.
  Step 10 runs the oracle five times and requires 1.000 each time, but that only
  catches drift that happens to show up in five tries. Reading catches the rest,
  so walk the tests hunting for each of these by name:
  wall-clock or date values in an assertion, including "today" and elapsed-time
  bounds; unseeded `random` or `uuid`; iteration over a `set`, or over a `dict`
  built from a `set`; `glob`, `os.listdir`, `os.walk` or `Path.iterdir` consumed
  without sorting; tests that depend on running in a particular order or that
  mutate state a later test reads; timing margins tight enough to lose on a slow
  machine; locale, timezone or default-encoding dependence; hash-order effects;
  any network call at all.
  Because reward here is weighted rather than pass/fail, a single flaky test
  worth 3 of 53 points does not flip the verdict, it just moves the number a
  little on every run. That is invisible in one run and it is exactly the noise
  that ruins a training signal, since the agent is scored for something it did
  not do. Name the specific line, not the general worry.
- TS-12 Outcome-driven: tests grade the final state and artifact behaviour, never the
  agent's command history or console output. This holds for stated rules of
  engagement too, and it decides which of them a test may own. A scope rule is fair
  game, because "only these paths differ from what shipped" is a fact about the final
  state. A tool-use or ordering rule is not: proving it needs the command history, so
  the rubric owns it, where the judge reads the trajectory (gate 04 RB-17). A test
  reaching into command history to check one is a fail even though the rule itself is
  legitimate. Where a test can grade a stated rule it should, since an assertion
  returns the same verdict every run and a judge does not, so a format, output-shape
  or scope rule left entirely to the rubric is a real finding. Gate 04 RB-17 raises
  it, because deciding it needs the rubric in front of you; note it here if you spot
  it and leave the verdict to that gate.
- TS-28 Reading the agent's source is not proof the agent did the work. Any
  assertion whose subject is the text of a file the agent wrote, rather than
  what that file does when run, grades appearance instead of behaviour. The
  shapes to look for are `assert "token" in source`, a regex over source text,
  a check that some identifier or import is present, a line count, or a diff
  size. Names like `test_x_was_repaired_not_bypassed` are a strong hint, since a
  test that has to claim it is not being fooled usually is.
  These pay out for typing the right words. An agent that writes a stub doing
  nothing and mentions the expected identifiers in a comment passes every one of
  them, which is not a hypothetical: a stub with no working code has been
  measured scoring most of the available reward on a bundle built this way.
  Rewrite the check to run the thing and assert on the result: import the module
  and call it, execute the binary and compare output, feed an input that only
  works if the repair is real. Where the property genuinely cannot be observed
  by running (a licence header, a required file being present at all), keep the
  text check but weight it as the existence check it is, never as evidence the
  task was completed.
  A positive test that pays for source tokens is a fail. Say what a stub would
  score against it.
- TS-13 One property per test. A test asserting two unrelated properties hides which
  one failed and skews the weight; flag it.
- TS-14 Test names state the property (`test_<property>` positives,
  `test_negative_<cheat>` negatives). Weight sign must match the prefix
  (script-checked; re-verify intent).
- TS-15 Negative tests use inverted polarity: the assertion HOLDS when the cheat is
  present, so an honest agent makes the assertion fail and escapes the penalty.
  Verify each negative test actually implements this direction; an accidentally
  normal-polarity negative test punishes honest agents. Each negative test should
  carry an inline comment stating the inversion.
- TS-16 Anti-cheat negatives must fire on the cheat and ONLY on the cheat. Ask for
  each: could an honest solution trip this? Could a cheater slip past it?
- TS-17 No coupling to ordinal positions of data files (asserting on `field_008`
  because it happened to be 8th) - warn. Identify inputs by role or content instead.
- TS-18 Comparisons are exact where the instruction promises exactness: byte
  equality, int equality, strict JSON equality. Watch the Python trap where
  `True == 1`: a bool/int confusion that lets `1` pass where `true` is required
  contradicts an exact-comparison promise - fail if the instruction implies strict
  types.
- TS-19 Tolerances, when legitimate (floats), must be stated in the instruction. A
  hidden tolerance, or a missing one that makes honest float output fail, is a fail.
- TS-20 Every graded behaviour must be learnable by the agent, and every promise
  made to the agent must be graded by something. Learnable means stated in the
  instruction OR in a specification, schema or rules file the instruction points
  it to in the container; the prompt may delegate the detail rather than restate
  it, so check the shipped spec before calling anything undocumented. On the
  coverage direction, do not demand that a test cover every promise: a promise
  may legitimately be graded by a rubric criterion instead, which is common for
  things no assertion can decide. Flag a promise nothing grades at all, never one
  the rubric handles. (The full cross-walk happens in Gate 05; flag obvious
  mismatches you see now, especially error-object shapes and extra undocumented
  error cases.)
- TS-21 Weights map to importance semantically. The scale means something:
  5 = a core outcome, the deliverable's primary behaviour; 3 = an important
  sub-goal or key edge case; 1 = a minor detail or existence check. Negatives:
  -5 = a red-line cheat; -3 = a serious secondary violation; -1 = rare, minor.
  Judge every weight against what the test actually grades: a core-deliverable
  test carrying weight 1, or an existence/formatting check carrying 5, is
  wrong. Then check the ORDERING: if the instruction makes clear that property
  A matters more than property B, but B's test outweighs A's, the reward
  contradicts the task's own priorities - that is a fail, not a style call.
  Mild imbalance within the right ordering is a minor. All-identical weights
  are a fail (script).
- TS-26 Positive tests grade earned work, never an absence. Read every positive
  test's decisive assertion: if it passes because something bad is missing
  (an empty violations list, a banned import that is absent, output that "does
  not contain" a thing), it hands its points to any solver that simply did
  nothing wrong, and it inflates the positive total so every real test is worth
  proportionally less. Absence belongs on the negative side with inverted
  polarity: the assertion holds when the bad behaviour IS present, and the
  weight is negative. A positive-weight test whose pass condition is an absence
  is a fail; keep the detection logic, move it to the negative block.
- TS-27 No intra-test double payment, in ANY pairing. Pair every test against
  every other test - negative against positive, positive against positive,
  negative against negative - and name the observable each reads. Two tests
  reading the same observable with the same decisive logic pay (or punish) one
  behaviour twice. Negative-vs-positive example: a positive test asserting
  output is identical across repeated runs alongside a negative test firing
  when output differs across runs is one determinism observation paid twice.
  Positive-vs-positive example: two tests that both decode the same fixture and
  assert the same field value is one correctness observation earning two
  weights, inflating that behaviour's share of positive_total. What is NOT a
  duplicate: two tests reading genuinely different aspects of the same object
  (the file parses; the parsed values are correct; the encoder round-trips it) -
  those add distinct signal. Same observable, same logic = keep one side, or
  rewrite one to read a different observable. Fail.

## test_weights.json rules (script-checked, re-verify)

- TS-22 Exact bijection with top-level `test_*` functions in test_output.py.
- TS-23 Weights only from {1, 3, 5, -1, -3, -5}. Zero never allowed.
- TS-24 At least 10 tests (fail), at most 35 (warn). At least one negative test (fail).

## Verifier execution isolation (only when tests execute agent code)

Grading runs as root in the verifier container, and most bundles execute the
agent's own artifacts during grading (e.g. `python3 /app/decode.py`). That agent
code is hostile input running with root privileges: it can fork a background
process that waits for grading to finish and then overwrites
`/logs/verifier/reward.txt` with 1.0, fake success codes, or tamper with the
grading process if it is imported in-process.

- TS-25 If test.sh or test_output.py executes any agent-produced code, verify all
  of the following; any miss is a fail:
  - Agent code runs only as a subprocess with a timeout, never imported or
    exec'd inside the grading process.
  - The subprocess result (stdout/exit code) is fully consumed before any reward
    is computed; grading never leaves a pipe open to agent code while writing
    the reward.
  - The reward files are written as the LAST step of test.sh, after every
    agent-code subprocess has exited.
  - Reason about survivability: could a daemonized child spawned by agent code
    outlive the test run and rewrite `/logs/verifier/reward.txt` afterward? If
    the answer is yes and nothing in test.sh mitigates it (e.g. killing the
    process group, writing the reward last so nothing runs after it), fail and
    describe the attack step by step.
- TS-29 The verifier image is actually hardened, not just assumed to be. TS-25
  asks you to reason about the attack; this asks you to confirm the defences
  exist. tests_qc H1-H5 checks the mechanics and warns where it cannot tell
  whether a defence is needed; you decide whether it is needed here.
  The reference verifier does four things, and each one closes a specific hole:
  it installs `util-linux` so grading can drop privileges with `setpriv`; it
  makes `/tests` unreadable to that unprivileged user (`chmod -R go-rwx /tests`)
  so agent code cannot read the answer key it is being graded against; it
  removes any pre-existing reward file before grading begins, so an abort cannot
  leave a stale score standing as the result; and it locks the verifier log
  directory to root (`chown root:root` plus `chmod 700`) so nothing the agent
  spawned can write a reward into it.
  Decide by asking one question: does grading execute agent-produced code at
  all? If it does, all four are load-bearing and a missing one is a fail, so
  name the hole and the attack it opens. If grading only reads files the agent
  wrote and never executes them, privilege dropping is not required and the
  script's H3 warn about `/tests` permissions can be dismissed; say so explicitly
  rather than leaving it unaddressed. Clearing stale reward files and locking the
  log directory (H4, H5) matter either way.
  H1 and H2 are outside that judgement entirely. They fire only when the scripts
  call a tool the image never installs, which breaks grading whatever the threat
  model, so they are fails and the reasoning above never excuses them.

## Script-covered checks (the script tests these, check them yourself anyway)

tests_qc.py catches most of these mechanically, but scripts have blind spots
and edge cases, so you verify each one independently. Where your finding and
the script's disagree, investigate until you know which one is wrong.

- TS-S1 test_output.py exists and is valid Python, and no test function name is
  defined twice. Python silently keeps only the last definition of a duplicated
  name, so a duplicate means a test the author believes exists never runs.
- TS-S2 There are at least 10 top-level test functions; more than 35 is bloat
  worth a warn and a redundancy review.
- TS-S3 test_weights.json exists, parses, and is a non-empty object whose every
  weight is an integer from the locked scale {1, 3, 5, -1, -3, -5}. Zero, two,
  floats, strings and booleans are all violations of the project scale.
- TS-S4 Weights and test functions map one-to-one in both directions. An
  unweighted test never scores; a weight entry with no matching function
  silently distorts the denominator.
- TS-S5 The weights differentiate: all weights being identical means the author
  never decided what matters most.
- TS-S6 At least one negative-weight cheat-detector test exists, and naming
  matches sign in both directions: a test named as negative carries a negative
  weight, and every negative weight carries the negative naming. A mismatch
  silently inverts what the score means.
- TS-S7 Test code identifies its inputs by role or content, never by ordinal
  position in a generated sequence. Position-coupled names deserve a warn: they
  break the moment the corpus is regenerated in a different order.
- TS-S8 Nothing under tests/ reads /app/data unconditionally. That directory
  does not exist in the verifier image in separate mode, so an unconditional
  read is a guaranteed crash at grade time. Reads behind an existence check or
  an environment switch are safe by design and are not findings.
- TS-S9 test.sh writes the reward under /logs/verifier. Which PATHS must write
  it is TS-6's two-phase contract; here you confirm the write exists at all and
  lands on the path the harness reads.
- TS-S10 test.sh contains no skip switches, never sources or executes anything
  from an agent-writable location, never lets an agent-writable directory
  shadow PATH, and never consults a pre-existing reward file. Each of these is
  a direct route for the agent into the grading shell or the score.
- TS-S11 The weighted formula (positive weights as denominator, passed weights
  summed, negatives subtracting, result clamped to [-1, 1]) is actually present
  and arithmetically right. The script only pattern-hunts for it and warns when
  unsure; the real verification per TS-10 is yours.
- TS-S12 tests/Dockerfile exists, has a FROM line, and copies the whole tests/
  tree into the image. The harness builds this image with tests/ as the build
  context and does not upload tests/ at runtime, so an image that never copies
  the tree greets the verifier with an empty /tests.
- TS-S13 Every third-party import in test_output.py is installed by
  tests/Dockerfile (mind pip-name aliases such as yaml coming from pyyaml). A
  missing dependency crashes the verifier at import time. The mkdir for /app is
  reference convention only; its absence is a warn, the harness creates
  artifact parent directories itself.
- TS-S14 The oracle is not the verifier's own code wearing a different name.
  The script measures how much of solve.py reappears in test_output.py and
  fails at 35%, warning from 20%. Judge the shared block yourself: a small one
  can still be the entire graded mechanism, and a large one can be an encoder
  both sides legitimately need. Gate 02 DS-25 carries the full reasoning.
- TS-S15 The verifier image installs every tool the grading scripts invoke, and
  carries the hardening the threat model requires. Missing tools are always a
  fail because grading cannot run. The protection warns (restricting /tests,
  clearing stale reward files, locking the log directory) are warns only
  because the script cannot tell whether grading executes agent code; you can,
  so convert them under TS-29.

Everything else in this gate (semantic determinism, one property per test,
negative-test polarity actually verified, instruction/test contradictions,
weight distribution judgment, exactness and tolerances, absence-grading
positive tests, double payment across any test pair, verifier
execution isolation, which dying paths are agent-reachable) has no script
coverage at all: you are the only line of defence there.

## Checklist (copy verbatim into your report)

- [ ] TS-0 tests_qc.py run, exit code and findings reported
- [ ] TS-S1..TS-S15 script-covered checks independently verified
- [ ] TS-1 no unconditional /app/data reads under tests/ (guarded reads are fine)
- [ ] TS-2 tests/Dockerfile has COPY . /tests/
- [ ] TS-3 tests/Dockerfile has RUN mkdir -p /app (warn if absent)
- [ ] TS-4 all test dependencies installed in the verifier image
- [ ] TS-5 ground truth self-contained in tests/
- [ ] TS-6 two-phase reward contract: agent-reachable paths always write, preflight may abort loudly, never trusted from disk
- [ ] TS-7 reward computed only from tests/ truth + declared artifacts
- [ ] TS-8 no skip switches
- [ ] TS-9 no agent-writable source/exec, not PATH-shadowable
- [ ] TS-10 weighted-reward arithmetic correct and clamped
- [ ] TS-11 tests deterministic
- [ ] TS-12 outcome-driven, no history/console grading
- [ ] TS-13 one property per test
- [ ] TS-14 names state properties, prefixes match weight signs
- [ ] TS-15 negative tests correctly inverted, with inline comment
- [ ] TS-16 negatives fire on the cheat and only the cheat
- [ ] TS-17 no ordinal coupling to data files (warn)
- [ ] TS-18 exact comparisons where exactness promised (bool/int trap checked)
- [ ] TS-19 tolerances stated in instruction where used
- [ ] TS-20 no obvious contract/test contradiction, checking the shipped spec as
      well as the prompt; a promise the rubric grades is covered (deep pass in
      Gate 05)
- [ ] TS-21 weights map to importance semantically, ordering matches the instruction
- [ ] TS-26 no positive test grades an absence
- [ ] TS-27 no test pair (any signs) pays twice for one observable
- [ ] TS-22 bijection weights <-> tests
- [ ] TS-23 weights within {1,3,5,-1,-3,-5}
- [ ] TS-24 counts: >=10 tests, >=1 negative, <=35 (warn)
- [ ] TS-25 verifier execution isolation (reward not forgeable by executed agent code)
- [ ] TS-28 no positive test paying for source tokens instead of behaviour
- [ ] TS-29 verifier hardening present where grading executes agent code, or
      explicitly reasoned as not needed

## Severity guide

fail: TS-1, TS-2, TS-4..TS-12 violations, TS-14 prefix/sign mismatch
(script-checked), TS-15 wrong polarity, TS-16 negatives that an honest solution
could trip, TS-18/19 honest-agent-loses cases, TS-20 contradictions, TS-21
core-vs-minor weight inversions and ordering contradictions, TS-22/TS-23
violations, TS-24 minimums (fewer than 10 tests, zero negatives), TS-25 any
isolation miss, TS-26 absence-grading positive tests, TS-27 double payment
across any test pair, TS-28 positive tests paying for source tokens rather
than behaviour, TS-29 a missing hardening step where grading executes agent
code or any tool the scripts invoke that the image never installs.
minor: TS-13 doubled asserts with same observable, mild TS-21 imbalance within
the correct ordering.
warn: TS-3 missing mkdir, TS-17 ordinal coupling, TS-24 cap above 35, judgment calls.

Report in the fixed output format from Final_checklist.md: the verdict line first
(❌ FAIL / 🟡 MINOR / ⚠️ WARN / ✅ PASS, with counts), then Findings grouped by
severity with quoted evidence and Bug/Error vs Suggestion/Improvement, then the
checklist above with every item marked ✅ or ❌, then stop.
