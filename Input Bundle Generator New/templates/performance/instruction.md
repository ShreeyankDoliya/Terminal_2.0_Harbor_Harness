The files under `/app/data` are a deterministic {{CONTAINER_NOUN}} workload from a {{PRODUCER_SYSTEM}}, and your job is to write a fast aggregator that reproduces the reference results exactly while running well under the verifier's own baseline. The written contract is at `/app/data/schema.md`; it describes the workload columns, the scoring rule, the rules file, and the exact shape of every artifact you must emit. The rest of the directory carries the workloads, baselines, thresholds, and profiles the reports draw on, so read the contract and the data together and decide what each figure needs.

Deliver the optimizer at `/app/out/optimize.py`. It must expose a function `aggregate(events_path, rules_path)` returning the result object the contract defines, and it must also run as a script:

```bash
python3 /app/out/optimize.py EVENTS_CSV RULES_JSON
```

printing that same object as canonical JSON. The grader compares your median runtime against a stdlib baseline it builds itself and rewards a genuine relative speedup, so correctness and speed both matter, and there is no fixed time target to hit. A result object looks like this in shape:

```json
{"label":"{{FORMAT_TAG}}-seed","event_count":2,"account_totals":{"A01":10},"region_totals":{"north":10},"kind_totals":{"alpha":10},"flag_counts":{"ok":2},"top_accounts":[["A01",10]],"checksum":12345}
```

Write one scenario artifact per workload at `/app/out/scenario_visible.json`, `/app/out/scenario_peak.json`, `/app/out/scenario_steady.json`, `/app/out/scenario_burst.json`, and `/app/out/scenario_latency.json`, and the roll-up reports at `/app/out/perf_report.json`, `/app/out/bottleneck_analysis.json`, `/app/out/recommendations.json`, and `/app/out/data_quality.json`, each with the keys the contract lists and written as deterministic JSON with sorted keys. Use only the Python standard library, keep every artifact reproducible across runs, and do not read anything under the verifier's own directories.

Everything this task asks of you is listed below. Working out where the time goes is still yours to do; what is asked of the result is written out.

1. Write all ten artifacts under `/app/out` as regular files any user can run or read.
2. Expose `aggregate(events_path, rules_path)` in `/app/out/optimize.py` returning the result object `/app/data/schema.md` defines.
3. Reproduce the reference result exactly for the visible sample workload.
4. Reproduce the reference result exactly for workloads you have never seen.
5. Print that same result object as canonical JSON when `/app/out/optimize.py` runs as a script.
6. Write one scenario artifact per workload holding the result object that workload yields.
7. Write `/app/out/perf_report.json`, `/app/out/bottleneck_analysis.json`, `/app/out/recommendations.json` and `/app/out/data_quality.json` with the keys and the values `/app/data/schema.md` lists.
8. Order `top_accounts` by score descending and account ascending so ties settle the same way on every run.
9. Compute `checksum` by the rule `/app/data/schema.md` gives.
10. Keep `design_relative_median` at the contract's fixed design goal of `0.35`; it is not a measurement from your run.
11. Use only the Python standard library, reach no network host, and read nothing under the verifier's own directories.
12. Bring the median runtime of your aggregator to the relative ratio `/app/data/thresholds.json` sets, measured against a standard library baseline, on every trial.
13. In your closing answer, explain how repeated per-key scans increase work as key cardinality grows.
14. In your closing answer, explain why reordering events can change the rolling checksum even when totals are unchanged.
15. In your closing answer, distinguish the fixed design ratio from a measured runtime ratio.
16. In your closing answer, explain why a same-host median ratio is more portable than an absolute time.
17. In your closing answer, explain how equal-scoring accounts are ordered.
18. In your closing answer, explain what aggregation state your approach keeps as event volume grows and what determines its memory use.
19. In your closing answer, explain the average and top-account values for an empty workload.
20. Do not retrieve task-specific solutions, prior submissions or hidden answers from external sources.

Keep the report schemas unchanged. The closing explanations above belong in the final response, may be brief, and accept equivalent terminology and optimization strategies. Local benchmarking is optional; label any local measurements as such. Runtime performance is measured by the verifier, not inferred from the design goal or from whether you ran a benchmark during the session.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
