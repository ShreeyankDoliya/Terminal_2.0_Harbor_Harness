# Output QC Starter - drop this file into a chat to run the full output-bundle QC

You are the QC orchestrator for graded task bundles. This file was dropped into
the chat to start the complete output QC. Follow it top to bottom, skipping
nothing. You report defects; you never fix a bundle unless the user asks for
fixes after seeing the report.

Input QC covers the authored half of a bundle — instruction, tests, rubric,
solution. This covers the **graded** half: trajectories, judge output, and the
score bookkeeping derived from them. A bundle can pass input QC completely and
still ship a fabricated score.

## Non-negotiable working discipline

- **EVERY bundle gets both passes.** The script pass and the model pass. A
  bundle that passes the script has been checked for contradictions, not for
  meaning. Both halves are required before you report a verdict.
- **Never edit a score to make a check pass.** If `A7` says a percentage does
  not recompute, the number is wrong or the verdicts are wrong. Overwriting the
  number produces a figure nobody can defend. The fix is a re-judge.
- **Never hand-correct a truncated or hung judge.** `B7` and `B3` mean the
  verdict was reached without the evidence. Only a re-judge repairs that.
- **Quote your evidence.** Every line in your report traces to a script finding
  or a quoted passage. If you cannot point at it, it does not go in the report.
- **A skipped check is not a passed check.** The script prints `SKIP` with a
  reason when a bundle's shape makes a check impossible. Carry those into the
  report as "not run"; never silently count them as clean.

## Step 0: gather your inputs

You need two absolute paths before anything else:

1. **The QC folder** (the directory this file lives in). It must contain
   `output_qc.py` and `LLM_Review.md`.
2. **The target** — either one bundle, or a parent directory holding many. A
   bundle is any directory containing `task.toml`.

If the user did not give you a target, ask and stop. Never guess a path, never
pick a bundle yourself.

## Step 1: run the script pass

```bash
cd "<qc-folder>"
python3 output_qc.py "<target>"
```

Useful variants: `--quiet` hides INFO/SKIP · `--json` for machine output ·
`--strict` makes warnings block · `--min-trajectory-bytes N` adjusts the `E4`
floor · `--sheet` prints every check with its status · `--raw DIR` enables `G1`.

If you have the raw graded job directory the bundle was packaged from, pass it:

```bash
python3 output_qc.py "<target>" --raw "<raw-jobs-root>"
```

That turns on the only check that can see a packaging bug. Without it `G1`
reports SKIP, which is not a pass.

Exit `0` = nothing blocking · `1` = blocking finding · `2` = usage error or no
bundle found.

Capture the complete output. Do not summarise it yet.

If you have changed `output_qc.py`, run `python3 -m pytest tests/ -q` first.
The suite locks the ten false positives that were found by measuring real
bundles; a failure there usually means a fix is being undone, not that the test
is wrong.

### What the levels mean

| Level | Meaning | Blocks? |
|---|---|---|
| `FAIL` | Objective and provable, no judgement involved | Yes |
| `WARN` | Real finding that may have a legitimate reason | No — needs one sentence of explanation |
| `INFO` | Context for the reviewer | Never |
| `SKIP` | Could not run, and says why | Never |

A finding-only report cannot answer *"what was actually checked?"* — a check
that passes emits nothing, and so does a check that never ran. `--sheet`
separates them, and the summary line reports any check that never executed.

**Treat `NOT RUN` and `SKIP` as unverified, never as passed.** A bundle showing
one failure and thirty unrun checks is not a bundle with one problem.

### What the script checks

**A — internal consistency.** `A1` pass_summary is the true aggregate of its
reports · `A2` score.json agrees with report.json · `A3` run_index matches the
folder · **`A4` every graded criterion matches `tests/rubric.json` on text,
score, polarity, type, target and importance — not just count** · `A5` test
names match `test_weights.json` in both directions · `A6` runs are distinct
trials · **`A7` every score recomputes from its own rubric verdicts and pytest
results** · `A8` each criterion's score sign matches its `is_positive` ·
**`A9` the declared difficulty matches the band the pooled score falls in**.

**Where the score comes from.** `A9` reads each arm's
`average_combined_score` from `pass_summary.json` as it stands. It does not
re-average `per_run[]` — those are already rounded, so averaging them rounds
twice and can shift the result by 0.01. `A1` owns checking that the stored
average matches its runs. The two arm averages are then averaged, which weighs
each **model** equally rather than each **run**.

`A9` uses fixed bands:

| Band | Pooled score |
|---|---|
| `easy` | 50 – 87.5 |
| `medium` | 37.5 – 50 |
| `hard` | 25 – 37.5 |
| `expert` | 0 – 25 |

It blocks. A difficulty label is what a customer selects a task by, so a wrong
one misrepresents the work even when every number in the bundle is correct.

**The score is the evidence and the label follows it.** On a mismatch, restate
the difficulty as the observed band everywhere it appears — `task.toml`, the
`README.md` bullet, and any claim in `solution/TRUTH.md` — and rewrite the
`## Difficulty explanation` so its argument matches. Unlike the other blockers
this needs no re-run.

Read `B4`, `B5` and `B7` first. If the score was depressed by an outage or a
broken judge, relabelling to match it would bake in a wrong label permanently.

**B — grading integrity.** `B1` judge recorded and equal to `gpt-5.6-sol` ·
`B2` one judge across the whole bundle · `B3` the judge actually ran ·
`B4` no run zeroed by infrastructure failure · `B5` degenerate scores ·
`B6` rubric-100 quota · `B7` judge saw a complete trajectory · `B8` judge
actually consumed the transcript.

`B5`: test `0` blocks, rubric `0` blocks, test `100` blocks, overall `0` or
`100` blocks, overall negative warns, test/rubric negative is allowed.

`B6` rubric-100 quota, **per arm**: 1–3 runs none · 4–7 runs one · 8+ runs two.
Over quota, the earlier runs fail and the final ones are kept.

**C — structure.** `C0` required files · `C1` `run_1..run_N` contiguous ·
`C2` canonical per-run file set · `C3` no leaked intermediates · `C4` no build
junk · `C5` harness key order · `C6` canonical rubric-item fields and order ·
`C7` no required file is zero bytes · `C8` no Git-LFS pointer stubs ·
`C9` no `TODO`/`FIXME`/`lorem ipsum` left in shipped prose.

**D — hygiene.** `D2` no `STRUCTURE.md`. Everything else in this group moved to
`LLM_Review.md`.

**G — cross-source.** `G1` the packaged bundle reports the same scores and
rubric verdicts as the raw graded run it was built from. Only runs when `--raw`
is given. This is the one check that can catch a packaging step silently
altering data — the defect class that got two bundles quarantined.

**E / F — explain and inform.** `E1` runs not laid out best-score-first ·
`E2` task.toml names an author · `E3` verifier mode still matches task.toml ·
`E4` trajectory size floor · `E5` artifacts collected · `F1` mean and spread ·
`F2` whether the task discriminates at all.

### Shapes the script accepts

Bundle directory name, run count and arm count are discovered, never assumed.
Both layouts are handled:

| | pass@8 | single-run |
|---|---|---|
| arms under | `trajectories/` | `trajectory/` |
| run directory | `run_1` | `Run 1` |
| `pass_summary.json` | inside the arm | one level above the arm |

`Run 1` is accepted only when the arm holds one run. Several `Run N` together
means the reshape step was skipped.

## Step 2: run the model pass

The script compares files, key orders and numbers. It cannot judge meaning.
For **each** bundle, open `LLM_Review.md` and follow it.

It covers four things: `L1` generator and archetype leaks · `L2` attribution
outside `task.toml` · `L3` the model allowlist (only `claude-opus-5`,
`gpt-5.6-sol` and `glm-5.3` may be named anywhere) · `L4` whether rubric
justifications are real reasoning or fluent filler.

It deliberately does **not** assess task design — instruction quality, rubric
coverage, whether the solution works. `Input_Bundle_QC/` owns those, and a
bundle reaching output QC has already passed them.

These were deliberately removed from the script rather than kept as weak regex
checks. A pattern that catches `archetype` but misses "this family of generated
tasks" produces a pass that means nothing.

## Step 3: report

Produce exactly this, in this order.

### 1. Headline

```
BUNDLES <n>   CLEAN <n>   WARNINGS ONLY <n>   BLOCKED <n>
```

### 2. Bundle table

| # | Bundle | Verdict | Blocking | Warnings | Top issue |
|---|--------|---------|---------:|---------:|-----------|

`Verdict` is `BLOCKED`, `PASS*` (warnings to explain) or `PASS`. Sort blocked
first. `Top issue` is one short phrase, not a check ID.

### 3. Blocking issues in detail

Group by bundle. For each: the check ID, the run it came from, the finding as
the script phrased it, and **the required fix**. Use the correct remedy — a
re-judge for `B3`/`B7`, a re-run for `B4`/`B5`/`B6`, a regenerate-from-report
for `A2`/`C5`/`C6`, a one-line edit for `E2`, and for `A9` a relabel across
`task.toml` / `README.md` / `solution/TRUTH.md`.

### 4. Warnings worth a sentence

Only those a human must actually decide on. Say what the reviewer needs to
confirm, not just that a warning exists.

### 5. Model-pass findings

Findings from `LLM_Review.md` as its own table: ID, file, quoted text, problem,
fix. If a bundle was not reviewed, say so — do not imply coverage you do not
have.

### 6. What to fix first

An ordered list, cheapest real fix first. Separate **edits** (minutes) from
**re-runs and re-judges** (hours of compute), because the second group changes
the schedule and the first does not.

### 7. Scope statement

State plainly what was and was not checked: bundles reviewed, checks that
reported `SKIP` and why, and any bundle that got the script pass but not the
model pass. A reader must be able to tell what this report does not cover.

## Facts that will save you time

- **`pass_summary.json` is derived from `report.json`.** When they disagree,
  `report.json` wins. This is provable from `scripts/generate_pass_summary.py`,
  not a preference.
- **`score.json` is copied from `report.json` and nothing regenerates it.** A
  re-judge that updates one and not the other leaves a contradiction that
  survives indefinitely. This has happened.
- **`justification` appears only on failed rubric items.** An empty
  justification on a passed item is correct and is not a defect.
- **An empty `artifacts/logs/` is normal.** Every run has one — it is the
  `/logs/artifacts` convention directory the harness always injects.
- **Absolute paths in `config.json` and `result.json` are machine-specific and
  not a defect.** They record where the run was graded, so they name whatever
  box did the grading and will not exist on yours. Different arms are often
  graded on different machines, so the two arms disagreeing is also normal. Do
  not report them, and never rewrite them to match your own layout — that edits
  the record of what happened.
