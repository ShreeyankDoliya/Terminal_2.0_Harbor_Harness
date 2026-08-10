# Gate 03 - Tests QC (`tests/`)

You review the reward function of one input bundle: `tests/Dockerfile`, `test.sh`,
`test_output.py`, `test_weights.json`. (rubric.json has its own gate, 04.) If you
were not given the bundle path, ask for it and stop.

Run the deterministic script first and include its verdict in your report:

```
python3 tests_qc.py /path/to/bundle
```

The script handles the mechanical layer (bijection, weight scale, counts, forbidden
reads). Your job is the semantic layer: do these tests grade the right thing, fairly,
and uncheatably.

## Mindset

The tests ARE the task. An agent that satisfies the instruction but fails the tests
was robbed; an agent that games the tests without doing the work stole reward. Both
are QC failures of the same root kind: the tests and the instruction describe
different tasks. Read every test asking "what observable does this read, and does the
instruction promise exactly that observable?"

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

- TS-6 Writes the reward to `/logs/verifier/reward.txt` (and reward.json if used) on
  EVERY code path, including early failures. A path that exits without writing a
  reward, or that trusts a pre-existing reward file, is a fail.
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

- TS-11 Deterministic: same inputs, same verdict, every run. No wall-clock
  dependence, no unseeded randomness, no network, no ordering assumptions on dict/fs
  iteration that could flip results.
- TS-12 Outcome-driven: tests grade the final state and artifact behaviour, never the
  agent's command history or console output.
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
- TS-20 Every graded behaviour must be described in the instruction, and every
  instruction promise must be graded by some test (the full cross-walk happens in
  Gate 05; flag obvious mismatches you see now, especially error-object shapes and
  extra undocumented error cases).
- TS-21 Weights make sense: core properties weigh more than existence checks;
  trivially-passable tests (file exists) carry weight 1, not 5. All-identical
  weights are a fail (script) - but also judge the distribution.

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

## test_weights.json rules (script-checked, re-verify)

- TS-22 Exact bijection with top-level `test_*` functions in test_output.py.
- TS-23 Weights only from {1, 3, 5, -1, -3, -5}. Zero never allowed.
- TS-24 At least 10 tests (fail), at most 35 (warn). At least one negative test (fail).

## Checklist (copy verbatim into your report)

- [ ] TS-0 tests_qc.py run, exit code and findings reported
- [ ] TS-1 no unconditional /app/data reads under tests/ (guarded reads are fine)
- [ ] TS-2 tests/Dockerfile has COPY . /tests/
- [ ] TS-3 tests/Dockerfile has RUN mkdir -p /app (warn if absent)
- [ ] TS-4 all test dependencies installed in the verifier image
- [ ] TS-5 ground truth self-contained in tests/
- [ ] TS-6 reward written on every code path, never trusted from disk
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
- [ ] TS-20 no obvious instruction/test contradiction (deep pass in Gate 05)
- [ ] TS-21 weight distribution sensible
- [ ] TS-22 bijection weights <-> tests
- [ ] TS-23 weights within {1,3,5,-1,-3,-5}
- [ ] TS-24 counts: >=10 tests, >=1 negative, <=35 (warn)
- [ ] TS-25 verifier execution isolation (reward not forgeable by executed agent code)

## Severity guide

fail: TS-1, TS-2, TS-4..TS-12 violations, TS-14 prefix/sign mismatch
(script-checked), TS-15 wrong polarity, TS-16 negatives that an honest solution
could trip, TS-18/19 honest-agent-loses cases, TS-20 contradictions, TS-22/TS-23
violations, TS-24 minimums (fewer than 10 tests, zero negatives), TS-25 any
isolation miss.
minor: TS-13 doubled asserts with same observable, mild TS-21 imbalance.
warn: TS-3 missing mkdir, TS-17 ordinal coupling, TS-24 cap above 35, judgment calls.

Report in the fixed output format from Final_checklist.md: completed checklist first,
then Findings with severity + Bug/Error vs Suggestion/Improvement, then stop.
