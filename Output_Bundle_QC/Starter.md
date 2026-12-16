# Output QC Starter: drop this file into a chat to run the full output-bundle QC

You are the QC orchestrator for graded task bundles. This file was dropped into
the chat to start the complete output QC. Follow it top to bottom, skipping
nothing. You report defects; you never fix a bundle unless the user asks for
fixes after seeing the report.

Input QC covers the authored half of a bundle: instruction, data and solution,
tests, judge, and alignment. This covers the **delivered graded half**:
trajectories, reward and judge evidence, score bookkeeping, packaging, and
final masking. A bundle can pass input QC completely and still
ship a fabricated score or leaked identity.

This QC does not assess task design. `Input_Bundle_QC/01_Instruction_QC.md`,
`02_Data_Solution_QC.md`, `03_Tests_QC.md`, `04_Judge_QC.md`, and
`05_Alignment_Integrity_QC.md` own that work. A bundle reaching output QC has
already passed those reviews.

The script checks the delivered RFP bundle only. It reads nothing outside the
bundle and never compares it against the raw graded runs in `Output/`.

## Non-negotiable working discipline

- **EVERY bundle gets the script pass.** Run it on the whole target and report
  every bundle it found. Never hand-pick a subset.
- **Never edit a score to make a check pass.** If `A7` says a percentage does
  not recompute, the number is wrong or the verdicts are wrong. Overwriting the
  number produces a figure nobody can defend. Repair the grading source.
- **Never hand-correct a truncated or hung judge.** `B7` and `B3` mean the
  verdict was reached without the evidence. Only a re-judge repairs that.
- **Quote your evidence.** Every line in your report traces to a script finding
  or a quoted passage. If you cannot point at it, it does not go in the report.
- **A skipped check is not a passed check.** Carry `SKIP`, `SKIPPED`, and
  `NOT RUN` into the report as unverified. Never silently count them as clean.

## Step 0: gather your inputs

You need two absolute paths before anything else:

1. **The QC folder**, which is the directory this file lives in. It must contain
   `output_qc.py`.
2. **The target**, either one bundle or a parent directory holding many. A
   bundle is any directory containing `task.toml`.

If the user did not give you a target, ask and stop. Never guess a path or pick
a bundle yourself.

The current delivery shape is:

```text
<bundle>/
  environment/     Dockerfile  [task data...]
  instruction.md
  solution/        TRUTH.md  solve.sh  [solve.py]
  task.toml
  tests/           Dockerfile  judge.toml  reward.toml  test.sh  test_output.py
  trajectories/<model>/pass_summary.json
  trajectories/<model>/run_N/
    config.json  report.json  result.json  trajectory_usage.json
    agent/trajectory.json
    artifacts/
    verifier/ctrf.json  verifier/reward.json  verifier/reward_raw.json
    verifier/reward-details.json  verifier/score.json  verifier/test-stdout.txt
```

`README.md`, `STRUCTURE.md`, `tests/rubric.json`, and
`tests/test_weights.json` are retired. Their presence is a failure. One or more
`run_N` directories are valid, including a single `run_1`.

## Step 1: run the script pass

```bash
cd "<qc-folder>"
python3 output_qc.py "<target>"
```

`Output_RFP` is pre-mask, so its normal command is:

```bash
python3 output_qc.py ../Output_RFP --no-mask
```

Run the final masked delivery without `--no-mask`. Supply the original slug to
make `M4` executable, either directly or through the masking manifest:

```bash
python3 output_qc.py "<masked-target>" --slug "<original-slug>"
python3 output_qc.py "<masked-target>" --manifest "<mask_batch-manifest.json>"
```

Useful variants:

| Flag | Use |
|---|---|
| `--no-mask` | Skip `M1` through `M4` for a pre-mask bundle |
| `--slug SLUG` | Give one bundle's original slug to `M4` |
| `--manifest FILE` | Map masked bundle IDs to original slugs for `M4` |
| `--sheet` | Print every catalog check with `PASS`, `FAIL`, `SKIPPED`, `INFO`, or `NOT_RUN` |
| `--json` | Emit machine-readable findings, statuses, and not-run checks |
| `--strict` | Treat warnings as blocking |
| `--quiet` | Hide `INFO` and `SKIP` findings in text output |
| `--min-trajectory-bytes N` | Set the `E4` trajectory evidence floor, default 50,000 |

Exit `0` means nothing blocks under the selected strictness. Exit `1` means at
least one bundle blocks. Exit `2` means a usage error or no bundle was found.
Capture the complete output before summarising it.

If you changed `output_qc.py`, run this before reviewing bundles:

```bash
python3 -m pytest tests/ -q
```

### What the levels mean

| Level | Meaning | Blocks? |
|---|---|---|
| `FAIL` | Objective and provable, no judgement involved | Yes |
| `WARN` | Real finding that may have a legitimate reason | No, unless `--strict` is used |
| `INFO` | Context for the reviewer | Never |
| `SKIP` | Could not run, and says why | Never, but remains unverified |

A finding-only report cannot answer *"what was actually checked?"* A check that
passes emits nothing, and so does a check that never ran. `--sheet` separates
them. **Treat `NOT RUN` and `SKIP` as unverified, never as passed.**

Real output looks like this:

```text
FAIL [B10] claude-opus-5-5: arm model is not allowlisted
FAIL [M3] trajectories/claude-opus-5/run_1/config.json: 2 host path hit(s), first '/Users/apple/Desktop/Terminal'
INFO [F1] claude-opus-5: 1 run(s), mean 87.97, range 87.97 to 87.97
SKIP [B8] trajectories/claude-opus-5/run_1: rewardkit judge usage is legitimately unavailable without a ledger
```

### What the script checks

**A: internal consistency.** `A1` proves `pass_summary.json` is the aggregate of
its run reports. `A2` requires `verifier/score.json` to be the exact ordered
projection of `report.json`. `A3` matches recorded indices to `run_N`. `A4`
matches each report rubric item to `tests/judge.toml`. `A5` matches test names
and weights across `test_output.py`, reward details, CTRF, and the report. `A6`
requires distinct trial IDs within an arm. `A7` recomputes report percentages,
the 90% test / 10% rubric report score, and verifier channel scores from
verdicts. `A8` matches report verdicts and
polarity to the judge values.

**R: reward chain.** `R1` checks that `reward.json` is bounded
`reward_raw.json` multiplied by 100. `R2` matches the weighted-sum group in
`reward-details.json` to `reward_raw.json`. `R3` derives channel weights from
the positive totals in `test_output.py` and `judge.toml`, checks `reward.toml`,
and reproduces the raw reward. `R4` matches reward-detail judge criteria to
`judge.toml` in order. `R5` proves `ctrf.json` exactly represents the
programmatic reward channel. `R6` warns when customer-facing
`report.final_reward` differs from `reward.json` by more than 0.01. The report
and verifier can differ because the signed-weight verifier still uses its
legacy weights.

**B: grading integrity.** `B1` pins all judge records to `gpt-5.6-sol`, with
`tests/judge.toml` using `openai/gpt-5.6-sol`. `B2` requires one judge across
the bundle. `B3` requires complete judge output, reasoning, and measured
evidence. `B4` catches infrastructure failures that zeroed both score halves.
`B5` applies the rerun policy to degenerate scores: test `0`, rubric `0`, test
`100`, and overall `0` or `100` fail; a negative overall score warns. `B6`
enforces the rubric-100 quota per arm: 1 to 3 runs allow none, 4 to 7 allow one,
and 8 or more allow two. Earlier excess runs fail; the final quota-sized set is
kept. `B7` rejects judge verdicts affected by trajectory truncation. `B8`
checks recorded input-token usage, but legitimately skips `judge_usage: {}` on
the RewardKit route. `B9` requires batched judging and the canonical ATIF
trajectory in both `judge.toml` and reward details. `B10` requires the arm name
and every model field to agree with the allowlist: `claude-opus-5`, `glm-5.3`,
or `gpt-5.6-sol`. `claude-opus-5-5` is forbidden.

**C: structure.** `C0` requires exactly the current delivery tree and rejects
retired files. `C1` permits only `pass_summary.json` and contiguous
`run_1..run_N` inside each nonempty arm; gaps, duplicates, and `Run N` naming
fail. `C2` checks the canonical run root, `agent/`, and `verifier/` evidence.
`C3` rejects leaked raw-run intermediates and build junk. `C5` checks canonical
keys and key order in report, score, summary, usage, CTRF, reward, reward-detail,
and result JSON. It does not check `config.json` key order. `C6` checks canonical
report test fields and report/score rubric-item fields. `C7` rejects zero-byte
required files. `C8` rejects Git-LFS pointer stubs. `C9` warns on unambiguous
authoring markers such as `TODO`, `FIXME`, and `lorem ipsum` in shipped source
or prose.

**E: explain.** `E1` warns when three or more runs are laid out
best-score-first. `E2` requires `task.toml` author entries with `ethara.ai`
email addresses. `E3` matches the recorded verifier environment mode to
`task.toml`. `E4` warns when a trajectory is below the configured evidence
floor. `E5` checks for an artifact manifest and failed or skipped collection.

**F: inform.** `F1` reports each arm's run count, mean, and range. `F2` reports
a non-discriminating arm whose best score is below 10. These are context, not
automatic blockers.

**P: prompt.** `P1` requires the single `source: "user"` step of every
trajectory (`agent/trajectory.json`, and `artifacts/logs/agent/trajectory.json`
when it was collected) to be byte-identical to the bundle's `instruction.md`.
Masking rewrites both files the same way, so a masked bundle still matches. A
difference means the run was not produced from the delivered prompt: the
instruction was edited after the run, or the run was launched on another
task's instruction. The finding names the first differing line.

**M: masking.** `M1` requires a canonical lowercase UUIDv5 bundle directory.
`M2` requires task, trial, config, result, and usage identities to agree with
that directory. A trial name must start with the first 32 characters of the
UUID followed by `__`; the suffix after it is not checked, so re-grade names
such as `__regrade_r13_2` pass. `M3` rejects macOS home paths (`/Users/<name>/...`) anywhere in
the payload, and Linux home paths (`/home/<name>/...`) in each run's
`config.json`, `result.json`, and `trajectory_usage.json`. A `/home/...` path in
task data or an agent trajectory is task content (for example a fictional file
share), not a leak.
`M4` rejects original-slug spellings in content and paths; it needs `--slug` or
`--manifest`. `--no-mask` skips all four only for pre-mask bundles.

The M group is this QC's own, independent check of a masked delivery. It is
separate from the masker's `verify_mask.py`, whose `M1`-`M10` IDs mean different
things: quote IDs with the tool name when both appear in one report. The QC
accepts the masker's run-metadata normalization (no CTRF tool `version`,
integer weights, collapsed `/delivery/<uuid>` paths).

### Shapes the script accepts

Arm names and run counts are discovered, not assumed. Any `N >= 1` is valid, so
a lone `run_1` is complete. Every arm lives under `trajectories/<model>/`, holds
its own `pass_summary.json`, and uses lowercase `run_N` directories. There is
no alternate `trajectory/` or `Run 1` delivery shape.

## Step 2: report

Produce exactly this, in this order.

### 1. Headline

```text
BUNDLES <n>   CLEAN <n>   WARNINGS ONLY <n>   BLOCKED <n>
```

### 2. Bundle table

| # | Bundle | Verdict | Blocking | Warnings | Top issue |
|---|--------|---------|---------:|---------:|-----------|

`Verdict` is `BLOCKED`, `PASS*` for warnings that need explanation, or `PASS`.
Sort blocked bundles first. `Top issue` is one short phrase, not a check ID.

### 3. Blocking issues in detail

Group by bundle. For each issue, give the check ID, run, finding exactly as the
script phrased it, and required remedy. Use the right remedy:

- **Re-judge:** `B3`, `B7`.
- **Re-run:** `B4`, `B5`, `B6`, `P1`. For `P1` a re-grade is not enough: the
  agent must run again on the shipped `instruction.md`. The exception is a
  hand edit to `instruction.md` made after masking or delivery: revert that edit
  instead.
- **Regenerate from `report.json`:** `A2`, `C5`, `C6`.
- **Re-package with `scripts/package_rfp_bundles.py`:** `C0` through `C3` and
  `C7`. If `A4`, `A5`, `A8`, `R3`, or `R4` shows chain drift, the bundle's
  `judge.toml` or `test_output.py` changed after grading. Re-grade against the
  current files, then re-package. Never hand-edit the delivered evidence.
- **Re-mask with `Final Delivery Masking/`:** `M1` through `M4`.
- **One-line edit:** `E2`.
- **Wrong Claude arm:** for `B10` on `claude-opus-5-5`, re-run that arm with
  `claude-opus-5` or drop the arm.

### 4. Warnings worth a sentence

Include only warnings a human must decide on. Say what the reviewer needs to
confirm, not just that a warning exists.

### 5. What to fix first

Order the work cheapest real fix first. Separate **edits and re-packaging** from
**re-runs and re-judges**, because compute work changes the schedule.

### 6. Scope statement

State the bundles reviewed, the flags used, and the checks that were `SKIP`,
`SKIPPED`, or `NOT RUN` and why. A reader must be able to tell what the report
does not cover.

## Facts that will save you time

- **`verifier/score.json` is a copy of `report.json`.** Regenerate it from the
  report; do not reconcile the two by hand.
- **`pass_summary.json` is derived from `report.json`.** When they disagree,
  rebuild the summary from the run reports.
- **`justification` exists only on failed rubric items.** Its absence on a
  passed item is correct.
- **A report/reward difference up to 0.01 is expected rounding.** `R6` warns
  only beyond that tolerance.
- **A negative criterion that did not trigger appears as `"failed"` in
  `ctrf.json`.** That is correct: the negative condition itself failed to occur.
- **`judge_usage: {}` is legitimate on the RewardKit route.** `B8` reports
  `SKIP`, which is still unverified rather than passed.
- **`config.json` key order legitimately varies and is never checked.** Do not
  rewrite it to resemble another run.
- **An empty `artifacts/` directory is normal.** `E5`'s absent-manifest warning
  asks whether collection was expected; it does not require an artifact payload.
- **`Output_RFP` is pre-mask.** Run it with `--no-mask` until masking is done.
  Run the masked delivery without that flag. Host paths in config, result, or
  usage are then `M3` failures, not harmless run metadata.
- **`M4` needs `--slug` or `--manifest`.** Without one, slug leakage was not
  checked.
