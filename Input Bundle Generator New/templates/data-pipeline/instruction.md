The flat files under `/app/data` are exports from a small commerce data pipeline that a {{PRODUCER_SYSTEM}} left behind, and your job is to build a deterministic pipeline that normalizes every transaction and rolls the results up by region and by customer segment. The written contract for the task lives at `/app/data/schema.md`; it describes the input files, their column layouts, the parsing and currency rules, the canonical normalized record, and the shape of every aggregate you must emit. Part of the work is reading that contract and the data together and deciding which files feed which figure, so treat the directory as something to explore rather than a list handed to you.

Deliver a reusable transform program at `/app/out/transform.py`. It must run as a script that takes an input directory and an output directory and writes all of the JSON artifacts under the output directory, so that the same code produces correct results for input directories it has never seen. The verifier runs it against freshly generated data drawn from the same schema, so nothing about your logic may depend on the particular identifiers or values present in the shipped sample.

```bash
python3 /app/out/transform.py <DATA_DIR> <OUT_DIR>
```

When invoked without arguments it should fall back to reading `/app/data` and writing `/app/out`. Start the file with the line `#!/usr/bin/env python3` and leave it executable, so it can also be run directly. Use only the Python standard library, and be aware that anything you pip install here will not be present at grading time. Every JSON artifact is written with sorted keys, and all money is expressed in integer USD cents as the contract describes.

The normalized transaction stream goes to `/app/out/normalized.jsonl`, one JSON object per accepted transaction, ordered as the contract specifies. The overall roll-up goes to `/app/out/summary.json`, the data-health report goes to `/app/out/data_quality.json`, and the per-product roll-up goes to `/app/out/product_summary.json`. Emit one file per canonical region at `/app/out/region_central.json`, `/app/out/region_east.json`, `/app/out/region_north.json`, `/app/out/region_south.json`, and `/app/out/region_west.json`, and one file per customer segment at `/app/out/segment_consumer.json`, `/app/out/segment_corporate.json`, `/app/out/segment_enterprise.json`, and `/app/out/segment_smb.json`. The exact keys inside each of these files are defined by the contract.

Everything this task asks of you is listed below. Deciding which files feed which figure is still yours to do; what is asked of the result is written out.

1. Write all fourteen artifacts under `/app/out` as regular files any user can read.
2. Start `/app/out/transform.py` with the line `#!/usr/bin/env python3` and leave it executable.
3. Write `/app/out/normalized.jsonl` as one JSON object per accepted transaction, in the order the contract specifies, carrying the canonical record the contract defines.
4. Write `/app/out/summary.json` with the keys and values `/app/data/schema.md` defines for the overall roll-up.
5. Write `/app/out/data_quality.json` with the keys and values the contract defines for the data-health report.
6. Write `/app/out/product_summary.json` with the keys and values the contract defines for the per-product roll-up.
7. Write one file per canonical region, each carrying the keys the contract defines.
8. Write one file per customer segment, each carrying the keys the contract defines.
9. Write every JSON artifact with sorted keys, and express all money in integer USD cents as the contract describes.
10. Produce the same artifacts when the same code runs against an input directory it has never seen, reading its input directory and its output directory from its command line arguments.
11. Apply the contract's row ordering and currency rules to data drawn from the same schema as the shipped sample.
12. Use only the Python standard library, reach no network host, and start no external process.
13. Write nothing outside the output directory you were given.
14. In your closing answer, explain why adjustments and shipping transactions obtain their region from different postal codes.
15. In your closing answer, explain how an empty transaction currency is resolved before the dated FX lookup.
16. In your closing answer, explain why a missing calendar date alone does not reject a transaction.
17. In your closing answer, explain when USD-cent rounding occurs in normalization.
18. In your closing answer, explain why treating inventory as one record per SKU would lose stock information.
19. In your closing answer, explain why the product rollup starts from the catalog rather than only the successfully normalized transactions.
20. In your closing answer, explain how refund amounts differ from already-signed adjustment amounts.
21. Do not retrieve task-specific solutions, prior submissions or hidden answers from external sources.

Keep the report schemas unchanged. The closing explanations above belong in the final response, may be brief, and accept equivalent terminology. No particular helper layout, inspection order or repeated local execution is required.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
