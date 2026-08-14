# Performance workload schema

All files are flat under `/app/data`.

CSV workload columns: `id`, `account`, `region`, `kind`, `amount`, `units`, `latency_ms`, `flag`.
Scores are `amount * units * kind_weight + region_offset - flag_penalty - latency_ms // 10`.

The optimizer artifact `/app/out/optimize.py` must expose `aggregate(events_path, rules_path)`.
Each scenario JSON must include `scenario`, `source`, `result`, `metrics`, and `thresholds`.
Summary artifacts must be deterministic JSON written with sorted keys.
