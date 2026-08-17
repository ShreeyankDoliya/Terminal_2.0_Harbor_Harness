# Domain calculation contract

## Inputs

All inputs are flat files in `/app/data`. `transactions.csv` references `customers.csv` by `customer_id` and `regions.csv` by `site`, and each posted date is looked up in `calendar.csv` by `date`. Amounts are integer cents in the transaction currency. `fx_rates.csv` converts amounts to USD cents with half-up basis-point rounding (rate in `rate_to_usd_basis_points`, divided by 10000). Region tax rules in `tax_rules.json` apply their basis-point rate to the converted tax basis cents, taking the region override when one exists for the transaction's region and the default otherwise. Customer discount basis points come from `discount_rules.json` keyed by the customer's `discount_code`, department multipliers from `rate_table.csv`, per-site adjustment cents from `regions.csv`, and the clamps, alert thresholds and required region and segment names from `thresholds.json`. A transaction's region name is the `region_name` of its site, and its segment is the `segment` of its customer. Posting lag is the number of days from `service_date` to `posted_date`. The reporting period of a transaction is the `period` its `posted_date` maps to in `calendar.csv`.

## Money figures

The three money figures each transaction contributes are defined in this exact order, and every step rounds half up to whole USD cents before the next step uses it. The `gross_cents` figure is the amount converted to USD cents. The `tax_cents` figure is the converted tax basis cents multiplied by the applicable tax basis points over ten thousand. The `adjusted_net_cents` figure starts from gross plus tax, then applies the customer discount as a `(10000 + discount_bps) / 10000` multiplier, then applies the department multiplier to that discounted subtotal, then adds the per-site adjustment cents, and finally takes the larger of that result and `minimum_net_cents`. The site adjustment is added after the department multiplier, and the minimum floor is applied last of all. Report and bucket totals sum these per-transaction figures.

## Outputs

Every JSON artifact is serialized with sorted keys and a trailing newline. Money is integer USD cents throughout.

`summary.json` carries `report_id`, `transaction_count`, `gross_cents`, `tax_cents`, `adjusted_net_cents`, `department_totals`, `site_totals`, `category_units`, `period_totals`, `largest_transaction`, `posting_lag_days` and `alerts`. The total maps are keyed by department, site, category and period respectively. `largest_transaction` has `txn_id` and `amount_cents`, selecting the greatest converted amount and breaking ties on the lowest `txn_id`. `posting_lag_days` has `max` and `average`, the average rounded to two decimal places. Summary `alerts` are per-site variance objects with `site` and `delta_cents`, raised when a site total departs from the sum of that site's gross amounts by at least the variance alert threshold.

`policy_audit.json` carries `report_id`, `tax_regions`, `discount_codes`, `department_multipliers`, `minimum_net_cents` and `variance_alert_cents`, echoing the rule tables the report was computed against.

`data_quality.json` carries `input_file_count`, `transaction_count`, `customer_count`, `region_count`, `quality_issue_count` and `quality_issues`. A quality issue is raised when a posting lag exceeds the configured maximum, or when a posted date is absent from `calendar.csv`.

Each `region_<name>.json` and `segment_<name>.json` describes one required region or segment and carries `name`, `transaction_count`, `gross_cents`, `tax_cents`, `adjusted_net_cents`, `department_totals`, `category_units`, `customers` and `alerts`. `customers` is the sorted set of contributing customer ids. A bucket alert is a single object with `name` and `delta_cents`, raised when the bucket's adjusted net departs from its gross by at least the variance alert threshold.
