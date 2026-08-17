# Local commerce normalization schema

All files live directly in this flat directory. Build a deterministic stdlib-only
pipeline that normalizes local commerce transactions and aggregates them by fixed
regions and customer segments.

## Transaction inputs

- `sales.csv`: `event_id,date,customer_id,sku,quantity,unit_price,currency,channel`. Each row is a positive `sale`; amount is `quantity * unit_price` in the listed currency.
- `refunds.csv`: `event_id,date,customer_id,sku,quantity,refund_amount,currency,reason`. Each row is a `refund`; amount is negative `refund_amount` in the listed currency.
- `adjustments.jsonl`: one JSON object per line with `event_id,date,customer_id,sku,kind,amount_cents,currency,note`. `amount_cents` is signed cents in the listed currency; `kind` is usually `fee` or `credit`.
- `legacy.txt`: pipe-delimited rows after optional `#` comments: `event_id|date|customer_id|sku|kind|quantity|amount|currency|note`. `sale` is positive, `refund`/`credit` are negative, and `fee` is positive.

## Reference inputs

- `customers.csv`: maps `customer_id` to `name`, `segment`, and canonical `region`.
- `regions.csv`: fixed canonical regions and managers.
- `product_catalog.csv`: maps `sku` to `name`, `category`, `unit_cost_usd`, and `active`.
- `fx_rates.csv`: `currency,usd_rate`; convert all money to integer USD cents using Decimal half-up rounding.
- `calendar.csv`: maps dates to fiscal weeks and holiday flags.
- `inventory.csv`: stock by `sku,warehouse,region,on_hand,reorder_point`; include in product summaries.
- `channels.csv`: maps transaction channels to channel groups.

## Canonical transaction record

Emit one JSON object per valid transaction with keys sorted on disk:
`event_id`, `date`, `fiscal_week`, `customer_id`, `segment`, `region`, `sku`,
`category`, `kind`, `quantity`, `amount_usd_cents`, `currency`, `source`.
Sort `normalized.jsonl` rows by `event_id`. Skip malformed transaction rows but
count them in `data_quality.json`; do not skip valid rows just because optional
notes/reasons/channels are absent.

## Aggregate outputs

Every JSON artifact is written with sorted keys and integer USD cents. The
aggregate figures are sums of the per-transaction `amount_usd_cents` over the
matching records, and net units are signed quantities (sales positive, refunds
and credits negative).

`summary.json` carries `record_count`, `skipped_count`, `total_usd_cents`, and
the breakdown maps `by_region`, `by_segment`, `by_kind`, and `by_category`, each
mapping a bucket name to its summed USD cents.

`data_quality.json` carries `input_files`, `records_by_source`, `skipped_count`,
`missing_customer_ids`, and `missing_skus`. `records_by_source` maps each source
name (`sales`, `refunds`, `adjustments`, `legacy`) to its accepted-record count;
the two missing lists hold the sorted distinct identifiers referenced by
transactions but absent from `customers.csv` or `product_catalog.csv`.

`product_summary.json` carries a `products` array sorted by SKU, each entry
holding the SKU, its `category`, record count, total USD cents, net units,
on-hand stock, and reorder point.

Each `region_<name>.json` and `segment_<name>.json` file carries the bucket
`name`, record count, total USD cents, net units, the sorted `customers` that
contributed, and the nested `by_kind` and `by_category` maps for that bucket.
The region files cover the canonical regions `central`, `east`, `north`,
`south`, and `west`; the segment files cover `consumer`, `corporate`,
`enterprise`, and `smb`.
