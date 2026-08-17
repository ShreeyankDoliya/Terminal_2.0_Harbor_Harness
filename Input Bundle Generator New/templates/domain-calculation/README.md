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

This is a domain-calculation task: the answer is a suite of substantive exact
reports, not a format conversion. The visible input now contains ten flat files:
`policy.json`, `transactions.csv`, `customers.csv`, `rate_table.csv`,
`tax_rules.json`, `discount_rules.json`, `fx_rates.csv`, `regions.csv`,
`calendar.csv`, and `thresholds.json` plus `schema.md` as the data contract. The
verifier generates fresh flat records from `{{EVAL_SEED}}`. Solvers must handle
joins, signed credits, currency basis-point conversion, region tax rules,
discounts, half-up multiplier rounding, per-transaction minimum clamps,
posting-lag date arithmetic, deterministic tie-breaking, and alert thresholds
without reading any shipped answer file.

## Solution explanation

The oracle installs `/app/out/derive_report.py`, reads the flat data directory,
calculates each transaction independently in integer cents, aggregates
department/site/category/period sections, chooses the largest transaction by USD
amount then id, computes max and average posting lag, emits variance alerts, and
writes canonical sorted JSON to `/app/out/summary.json`, `/app/out/policy_audit.json`,
`/app/out/data_quality.json`, four region rollups, and two segment rollups.

## Verification explanation

`tests/test_output.py` declares 20 tests (16 positive summing to 58, four
negative summing to -16). The verifier derives expected artifacts independently
from visible and seeded flat data and checks every declared JSON output, exact
totals, policy audit, data quality, region/segment rollups, rounding,
credits/clamps, currency conversion, lag arithmetic, deterministic
serialization, stdlib-only source, unprivileged execution, and task-specific
negative patterns.

## Measured scores

Not yet measured. Fill this in after running the bundle as shipped; do not
present target or estimated figures as measurements. The calibration targets the
author is aiming for are oracle at full reward, nop at zero, a totals-only solver
around one third, and Opus 4.8 held under roughly half.

## Additional Notes

- Agent-visible data is flat and has more than ten files under `environment/data`.
- Expected outputs are never stored in the bundle; the verifier derives them
  independently from generated CSV/JSON/Markdown inputs.
