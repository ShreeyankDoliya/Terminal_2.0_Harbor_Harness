# Local event normalization schema

Read every supported file in this flat directory. Inputs may be CSV, JSON Lines,
or pipe-delimited legacy text. Produce canonical JSON Lines records sorted by
`event_id`, and a summary grouped by normalized `region` and `kind`.

Canonical fields: `event_id`, `region`, `kind`, `amount_cents`, `source`.
Amounts may be decimal dollars, integer cents, or signed adjustment cents.
