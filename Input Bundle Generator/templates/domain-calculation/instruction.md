The flat files `/app/data/transactions.csv` and `/app/data/policy.json` describe
a {{CONTAINER_NOUN}} reconciliation extract from {{PRODUCER_SYSTEM}}. Produce two
artifacts: an exact JSON report at `/app/report.json` and a reusable stdlib-only
script at `/app/derive_report.py` that can run as
`python3 /app/derive_report.py TRANSACTIONS_CSV POLICY_JSON OUT_JSON`.

Your report must be derived from the input files, not handwritten for the sample.
It must contain `report_id`, `transaction_count`, `gross_cents`, `tax_cents`,
`adjusted_net_cents`, `department_totals`, `site_totals`, `category_units`,
`largest_transaction`, `posting_lag_days`, and `alerts`. Use integer cents,
round taxes half-up from basis points, apply department multipliers half-up per
transaction before adding the site adjustment, clamp adjusted transaction net at
`minimum_net_cents`, and sort object keys lexicographically. `alerts` should list
sites whose absolute difference between gross and adjusted net is at least
`variance_alert_cents`, sorted by site.

Only use the Python standard library. Do not use network access, external data,
or verifier files. The verifier independently derives hidden CSV/JSON cases with
the same flat schema and checks your reusable script against them.

Example output shape:

```json
{"report_id":"TAG-seed","transaction_count":1,"gross_cents":100,"tax_cents":8,"adjusted_net_cents":108,"department_totals":{"imaging":108},"site_totals":{"N1":108},"category_units":{"supply":2},"largest_transaction":{"txn_id":"t0001","amount_cents":100},"posting_lag_days":{"max":1,"average":1.0},"alerts":[]}
```

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
