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

The task requires exact semantic preservation, a measured relative speedup, and
ten deterministic artifacts covering five benchmark scenarios plus analysis.
Agents that only prettify the baseline, hardcode the visible CSV, omit scenario
outputs, or chase noisy single-run timings fail hidden correctness and stability
checks. The verifier generates larger hidden flat CSV/JSON workloads from
`{{EVAL_SEED}}`, derives expected aggregates independently, warms both baseline
and submission, and compares repeated medians with a conservative relative
threshold rather than any absolute host-speed limit.

## Solution explanation

The reference solution writes `/app/out/optimize.py`, performs one pass over each
CSV scenario, applies the generated kind/region/flag scoring rule for each event,
accumulates all requested groupings with dictionaries, sorts top accounts
deterministically, and writes the nine JSON analysis/result artifacts. It avoids
network, subprocess, multiprocessing, and clock-dependent output.

## Verification explanation

`tests/test_output.py` declares positive tests for every required artifact,
optimizer import and CLI shape, exact visible and hidden results, scenario files,
summary analysis files, tie-breaking, checksum, stdlib-only static constraints,
unprivileged execution, deterministic output, and stable relative median speedup.
Negative tests penalize hardcoded visible answers, reading verifier files, fake
performance reports, and timing or randomness tricks. Oracle reward remains
1.000.

## Measured scores

Not yet measured. Fill this in after running the bundle as shipped; do not
present target or estimated figures as measurements. The calibration targets the
author is aiming for are oracle at full reward, nop at zero, a baseline-copy
solver well short of full reward, and Opus 4.8 held under roughly half.

## Additional Notes

- Agent-visible data is flat and contains 13 checked-in files: five CSV
  workloads, seven JSON configuration/analysis inputs, and `schema.md`.
- The performance gate is relative to the verifier baseline on the same machine:
  median(submission) must be at most 70% of median(baseline) in both repeated
  median batches, with no absolute host-speed threshold.
