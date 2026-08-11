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

This is a domain-calculation task: the answer is a substantive exact report, not
a format conversion. The visible input is intentionally small, while the hidden
verifier generates fresh flat CSV/JSON records from `{{EVAL_SEED}}`. Solvers must
handle signed credits, half-up tax and multiplier rounding, per-transaction
minimum clamps, posting-lag date arithmetic, deterministic tie-breaking, and
alert thresholds without reading any shipped answer file.

## Solution explanation

The oracle installs `/app/derive_report.py`, reads the flat transaction CSV and
policy JSON, calculates each transaction independently in integer cents,
aggregates department/site/category sections, chooses the largest transaction by
amount then id, computes max and average posting lag, emits variance alerts, and
writes canonical sorted JSON to `/app/report.json`.

## Verification explanation

`tests/test_output.py` declares 14 tests (10 positive summing to 36, four
negative summing to -16). The verifier derives expected reports independently
from visible and hidden flat data and checks schema, exact totals, rounding,
credits/clamps, lag arithmetic, deterministic serialization, stdlib-only source,
unprivileged execution, and task-specific negative patterns.

## Measured scores

oracle: 1.000
nop: 0.000
sample-hardcode estimate: <0.30
totals-only estimate: ~0.45
Opus 4.8 target: <0.55

## Additional Notes

- Agent-visible data is flat: `transactions.csv` and `policy.json` only.
- Hidden expected outputs are never stored in the bundle; the verifier derives
  them independently from generated CSV/JSON inputs.
