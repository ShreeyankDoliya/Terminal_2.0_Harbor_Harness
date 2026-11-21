The flat files in `/app/data` are a {{CONTAINER_NOUN}} reconciliation extract from {{PRODUCER_SYSTEM}}, together with a written data contract at `/app/data/schema.md` that defines the records, the fields, the rounding and rule precedence, the join structure and the exact shape of every output. Read that contract and work out from it how the transactions, reference tables and rule files fit together; deciding which inputs feed which figure is part of the task. Produce an exact reconciliation report from the extract as the contract describes it, deriving every figure from the data rather than handwriting sample answers.

Deliver a single reusable program at `/app/out/derive_report.py`, runnable as `python3 /app/out/derive_report.py DATA_DIR OUT_DIR`, that reads an extract in this schema from `DATA_DIR` and writes the same set of reports into `OUT_DIR`. Run it on the shipped extract so that the whole-corpus report lands at `/app/out/summary.json`, the applied-rule audit at `/app/out/policy_audit.json`, and the input-count and lag checks at `/app/out/data_quality.json`. Write the four regional rollups to `/app/out/region_North.json`, `/app/out/region_South.json`, `/app/out/region_West.json` and `/app/out/region_East.json`, and the two customer-segment rollups to `/app/out/segment_commercial.json` and `/app/out/segment_public.json`. Serialize all JSON deterministically with sorted keys and a trailing newline, and use integer cents throughout as the contract requires.

The reusable program is graded on extracts you have not seen: the verifier independently derives additional cases in the same schema and runs your script against them, so it must implement the contract in general rather than memorizing the shipped numbers. Only the ten artifact paths named above are collected. Use only the Python standard library.

Everything this task asks of you is listed below. Deciding which inputs feed which figure is still yours to do; what is asked of the result is written out.

1. Write all ten artifacts under `/app/out` as regular files readable by any user, each holding valid JSON or runnable Python.
2. Give `/app/out/summary.json` the keys `/app/data/schema.md` defines for the whole-corpus report.
3. Set every figure in `/app/out/summary.json` to the value the contract derives from the shipped extract.
4. Write `/app/out/policy_audit.json` as the contract defines the applied-rule audit.
5. Write `/app/out/data_quality.json` as the contract defines the input-count and lag checks.
6. Write `/app/out/region_North.json` as the contract defines that regional rollup.
7. Write `/app/out/region_South.json` as the contract defines that regional rollup.
8. Write `/app/out/region_West.json` as the contract defines that regional rollup.
9. Write `/app/out/region_East.json` as the contract defines that regional rollup.
10. Write `/app/out/segment_commercial.json` as the contract defines that segment rollup.
11. Write `/app/out/segment_public.json` as the contract defines that segment rollup.
12. Produce the same reports when `/app/out/derive_report.py` runs against an extract in this schema it has never seen.
13. Apply the contract's rounding, signed credits, currency conversion, discount precedence and clamping rules.
14. Serialize all JSON with sorted keys and a trailing newline, using integer cents throughout.
15. Use only the Python standard library, reach no network host, and read nothing under the verifier's own directories.
16. Leave `/app/out/derive_report.py` runnable as `python3 /app/out/derive_report.py DATA_DIR OUT_DIR` by a user holding no special privileges.
17. In your closing answer, explain how site, region and default tax rates take precedence.
18. In your closing answer, explain why rounding only the final net figure can differ from stepwise rounding.
19. In your closing answer, explain which transaction date selects the FX rate.
20. In your closing answer, explain how one transaction can contribute two quality issues.
21. In your closing answer, explain where the site adjustment and minimum floor occur relative to the department multiplier.
22. In your closing answer, explain why combining regional and segment subtotals would double-count transaction amounts.
23. In your closing answer, explain why department multipliers retain their original decimal text in the audit.
24. Do not retrieve task-specific solutions, prior submissions or hidden answers from external sources.

Keep the report schemas unchanged. The closing explanations above belong in the final response, may be brief, and accept equivalent terminology. No particular helper layout, inspection order or repeated local execution is required.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
