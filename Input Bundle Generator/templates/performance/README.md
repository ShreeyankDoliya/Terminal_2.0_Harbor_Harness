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
- **Format tag:** `{{FORMAT_TAG}}`

## Difficulty explanation

The task requires exact semantic preservation and a measured relative speedup.
Agents that only prettify the baseline, hardcode the visible CSV, or chase noisy
single-run timings fail hidden correctness and stability checks. The verifier
generates larger hidden flat CSV/JSON workloads from `{{EVAL_SEED}}`, derives the
expected report independently, warms both baseline and submission, and compares
repeated medians with a conservative relative threshold rather than any absolute
host-speed limit.

## Solution explanation

The reference solution performs one pass over the CSV, applies the generated
kind/region/flag scoring rule for each event, accumulates all requested groupings
with dictionaries, sorts top accounts deterministically, and writes a truthful
`/app/perf_report.json`. It avoids network, subprocess, multiprocessing, and
clock-dependent output.

## Verification explanation

`tests/test_output.py` declares 15 tests (11 positive summing to 39, four
negative summing to -16). Positive tests cover artifact existence, import and CLI
shape, exact sample and hidden results, tie-breaking, checksum, stdlib-only static
constraints, unprivileged execution, benchmark report truthfulness, deterministic
output, and stable relative median speedup. Negative tests penalize hardcoded
visible answers, reading verifier files, fake performance reports, and timing or
randomness tricks.

## Measured scores

oracle: 1.000
nop: 0.000
baseline-copy estimate: ~0.70
hardcoded-sample estimate: <0.35
Opus 4.8 target: <0.55

## Additional Notes

- Agent-visible data is flat: `events.csv` and `rules.json` only.
- The performance gate is relative to the verifier baseline on the same machine:
  median(submission) must be at most 70% of median(baseline) in both repeated
  median batches, with no absolute host-speed threshold.
