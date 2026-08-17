# Performance workload schema

All files are flat under `/app/data`.

CSV workload columns: `id`, `account`, `region`, `kind`, `amount`, `units`, `latency_ms`, `flag`.
Scores are `amount * units * kind_weight + region_offset - flag_penalty - latency_ms // 10`.

The optimizer artifact `/app/out/optimize.py` must expose `aggregate(events_path, rules_path)`.
Summary artifacts must be deterministic JSON written with sorted keys.

The score of one row is `amount * units * kind_weight + region_offset -
flag_penalty - latency_ms // 10`, where `kind_weight`, `region_offset`, and
`flag_penalty` come from the `kind_weights`, `region_offsets`, and
`flag_penalties` maps in `rules.json`. The `aggregate(events_path, rules_path)`
return object carries `label` (from the rules), `event_count`, the maps
`account_totals`, `region_totals`, and `kind_totals` (each summing scores per
key, sorted by key), `flag_counts` (rows per flag, sorted by key), a
`top_accounts` list of `[account, score]` pairs sorted by score descending then
account ascending and truncated to the rules `top_n`, and a rolling `checksum`
folded over every row in file order.

Each scenario artifact carries `scenario`, `source` (the workload filename),
`result` (the aggregate object above), `metrics` (`average_score` rounded to
three places, `top_account`, `top_account_score`, and `total_score`), and
`thresholds` (`max_relative_median` and `max_latency_warning_ms` from
`thresholds.json`). The scenarios are `visible`, `peak`, `steady`, `burst`, and
`latency`, each drawn from its matching workload file.

`perf_report.json` carries `ok`, `module`, `benchmark_method`,
`observed_relative_median`, `relative_target`, `scenario_count`,
`artifact_count`, the `scenarios` name list, `baseline_name`, and
`hardware_profile`. `bottleneck_analysis.json` carries `primary_bottleneck`,
`baseline_complexities`, `optimized_complexities`,
`baseline_median_ms_by_scenario`, and `highest_baseline_scenario`.
`recommendations.json` carries `group_keys`, `top_accounts_order`,
`materialized_outputs`, `estimated_rewrite_fixed_cost`, and a `recommendations`
list. `data_quality.json` carries `flat_input_file_count`, an `input_files`
list of `{name, size_bytes}`, and a `scenario_checks` list of
`{scenario, event_count, missing_result_fields, unique_accounts, checksum}`.
