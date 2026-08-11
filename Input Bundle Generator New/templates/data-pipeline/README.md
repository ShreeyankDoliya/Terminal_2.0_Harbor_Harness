# {{BUNDLE_TITLE}}

## Task Metadata

- **Archetype:** `{{ARCHETYPE}}`
- **Difficulty:** `{{DIFFICULTY}}`
- **Category:** `{{CATEGORY}}` (internal taxonomy: `{{CATEGORY_CANONICAL}}` / `{{SUBCATEGORY}}`)
- **Tags:** {{TASK_TAGS}}
- **Expert time:** {{EXPERT_TIME_HR}} hours ({{EXPERT_TIME_MIN}} min)
- **Junior time:** {{JUNIOR_TIME_HR}} hours ({{JUNIOR_TIME_MIN}} min)
- **Agent timeout:** {{AGENT_TIMEOUT_HR}} hours ({{AGENT_TIMEOUT_SEC_INT}}s)
- **Generator seed:** `{{SEED_HEX}}`

## Difficulty explanation

This is an ETL/data-pipeline task. It is intentionally different from repairing a
source repository or recovering a binary format: the core challenge is designing
a reusable local transform over heterogeneous flat input files. Hidden verifier
cases vary filenames, row order, input casing, malformed lines, signed amounts,
and source format mixtures, so a one-off visible output dump earns only partial
credit.

## Solution explanation

The oracle writes `/app/out/transform.py`, then runs it on `/app/data`. The script
discovers CSV, JSONL, and pipe-delimited text files, normalizes rows to canonical
records, converts decimal and cent amounts with `decimal.Decimal`, sorts records
by `event_id`, skips malformed rows with accounting in the summary, and writes
deterministic JSON outputs.

## Verification explanation

`tests/test_output.py` declares 15 tests (11 positive summing to 39, four
negative summing to -16). Positive tests grade submitted output state: exact
artifact presence, visible normalized output, visible summary, deterministic
formatting, reusable hidden-case transformation, malformed-row handling,
environment-variable I/O, source labels, static stdlib boundaries, executable
script behavior, and no writes outside the output tree. Rubric criteria cover
trajectory/process only. Negative tests are task-specific and polarity-inverted
for hardcoded visible outputs, filename-only logic, network/dependency cheats,
and nondeterministic output.

## Measured scores

oracle: 1.000
nop: 0.000
visible-output-only estimate: ~0.28
csv-only estimate: ~0.35

## Additional Notes

- `environment/data/` is flat and contains no hidden answers.
- Hidden input corpora are derived from `{{EVAL_SEED}}` inside the verifier at
  runtime.
