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
a reusable local transform over twelve flat heterogeneous input files. The task
requires fourteen artifacts: the transform, canonical JSONL, global summary,
quality report, product summary, five region files, and four segment files.

## Solution explanation

The oracle writes `/app/out/transform.py`, then runs it on `/app/data`. The script
reads transaction feeds and lookup tables, converts every amount to integer USD
cents with `decimal.Decimal`, joins customers/products/calendar/inventory,
sorts normalized records by `event_id`, and writes deterministic JSON outputs for
global, product, region, and segment aggregates.

## Verification explanation

`tests/test_output.py` declares 17 tests (13 positive summing to 51, four
negative summing to -16). Positive tests grade all requested artifacts, exact
normalized/global/quality/product/region/segment outputs, canonical formatting,
reusable regeneration into alternate directories, row-order robustness, stdlib
boundaries, executable script behavior, and no writes outside the output tree.
Rubric criteria cover trajectory/process only. Negative tests are
task-specific and polarity-inverted for hardcoded answers, embedded visible
records, network/dependency cheats, and nondeterministic output.

## Measured scores

Not yet measured. Fill this in after running the bundle as shipped; do not
present target or estimated figures as measurements. The calibration targets the
author is aiming for are oracle at full reward, nop at zero, a visible-output-only
solver around one fifth, and a partial-aggregate solver under half.

## Additional Notes

- `environment/data/` is flat and contains twelve checked-in input files.
- The oracle writes all fourteen declared artifacts; confirm its reward after a real run.
