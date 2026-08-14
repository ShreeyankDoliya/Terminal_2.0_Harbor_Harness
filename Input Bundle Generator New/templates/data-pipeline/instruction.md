The flat local files under `/app/data` are exports from a small commerce data
pipeline. They include transaction feeds (`sales.csv`, `refunds.csv`,
`adjustments.jsonl`, `legacy.txt`) plus lookup/reference files for customers,
regions, products, inventory, calendar weeks, channels, and FX rates. Read
`/app/data/schema.md` for the column-level contract and parsing rules. Do not
search online; everything needed is local.

Create a reusable Python standard-library program at `/app/out/transform.py`.
It must be invocable as:

```bash
python3 /app/out/transform.py <DATA_DIR> <OUT_DIR>
```

When arguments are omitted it may fall back to `INPUT_DIR`/`OUTPUT_DIR` or
`/app/data`/`/app/out`. The program must regenerate every output deterministically
from the selected data directory, write only inside the selected output directory,
use no third-party dependencies and no network, sort rows and keys stably, and
use `json.dumps(..., sort_keys=True, ...)` with repeatable integer-cent rounding.

Required output artifacts, exactly:

1. `/app/out/transform.py` — reusable executable stdlib-only transform program.
2. `/app/out/normalized.jsonl` — one compact sorted-key JSON object per valid transaction, sorted by `event_id`; fields: `event_id`, `date`, `fiscal_week`, `customer_id`, `segment`, `region`, `sku`, `category`, `kind`, `quantity`, `amount_usd_cents`, `currency`, `source`.
3. `/app/out/summary.json` — global `record_count`, `skipped_count`, `total_usd_cents`, and deterministic `by_region`, `by_segment`, `by_kind`, and `by_category` maps.
4. `/app/out/data_quality.json` — sorted `input_files`, `records_by_source`, `skipped_count`, `missing_customer_ids`, and `missing_skus`.
5. `/app/out/product_summary.json` — `products` array sorted by SKU with category, record count, total USD cents, net units, on-hand, and reorder point.
6. `/app/out/region_central.json` — central-region record count, total USD cents, net units, customers, `by_kind`, and `by_category`.
7. `/app/out/region_east.json` — east-region record count, total USD cents, net units, customers, `by_kind`, and `by_category`.
8. `/app/out/region_north.json` — north-region record count, total USD cents, net units, customers, `by_kind`, and `by_category`.
9. `/app/out/region_south.json` — south-region record count, total USD cents, net units, customers, `by_kind`, and `by_category`.
10. `/app/out/region_west.json` — west-region record count, total USD cents, net units, customers, `by_kind`, and `by_category`.
11. `/app/out/segment_consumer.json` — consumer-segment record count, total USD cents, net units, customers, `by_kind`, and `by_category`.
12. `/app/out/segment_corporate.json` — corporate-segment record count, total USD cents, net units, customers, `by_kind`, and `by_category`.
13. `/app/out/segment_enterprise.json` — enterprise-segment record count, total USD cents, net units, customers, `by_kind`, and `by_category`.
14. `/app/out/segment_smb.json` — SMB-segment record count, total USD cents, net units, customers, `by_kind`, and `by_category`.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
