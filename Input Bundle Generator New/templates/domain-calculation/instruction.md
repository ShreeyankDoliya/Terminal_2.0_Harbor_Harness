The flat files in `/app/data` describe a {{CONTAINER_NOUN}} reconciliation
extract from {{PRODUCER_SYSTEM}}. Read the data contract in
`/app/data/schema.md` before deriving outputs. The ten input files are:
`policy.json`, `transactions.csv`, `customers.csv`, `rate_table.csv`,
`tax_rules.json`, `discount_rules.json`, `fx_rates.csv`, `regions.csv`,
`calendar.csv`, and `thresholds.json`.

Produce exactly these ten artifacts at these paths:

1. `/app/out/derive_report.py` — reusable stdlib-only program runnable as
   `python3 /app/out/derive_report.py DATA_DIR OUT_DIR`.
2. `/app/out/summary.json` — whole-corpus exact report.
3. `/app/out/policy_audit.json` — applied tax, discount, multiplier, and
   threshold rules.
4. `/app/out/data_quality.json` — deterministic input-count and lag/date checks.
5. `/app/out/region_North.json` — North region rollup.
6. `/app/out/region_South.json` — South region rollup.
7. `/app/out/region_West.json` — West region rollup.
8. `/app/out/region_East.json` — East region rollup.
9. `/app/out/segment_commercial.json` — commercial customer-segment rollup.
10. `/app/out/segment_public.json` — public customer-segment rollup.

Derive every JSON artifact from the inputs, not by handwriting sample answers.
Use integer cents. Convert transaction amounts and tax bases to USD cents with
half-up basis-point rounding from `fx_rates.csv`. Apply region tax basis points
from `tax_rules.json`, customer discount basis points from `discount_rules.json`,
department multipliers from `rate_table.csv`, site adjustments and region names
from `regions.csv`, and clamps/alert thresholds from `thresholds.json`. Join
transactions to customers by `customer_id` and to regions by `site`. Posting lag
is `posted_date - service_date`; calendar periods come from `calendar.csv`.

`summary.json` must contain `report_id`, `transaction_count`, `gross_cents`,
`tax_cents`, `adjusted_net_cents`, `department_totals`, `site_totals`,
`category_units`, `period_totals`, `largest_transaction`, `posting_lag_days`,
and `alerts`. Region and segment artifacts must contain their name,
transaction count, gross/tax/adjusted totals, department totals, category units,
customer ids, and alerts. Serialize all JSON deterministically with sorted keys
and a trailing newline.

Only use the Python standard library. Do not use network access, external data,
or verifier files. The verifier independently derives additional flat input
cases with the same schema and checks your reusable script against them.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by
using online solutions or hints specific to this task.
