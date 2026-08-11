The local files under `/app/data` are exports from three generations of the
same event pipeline. Their schemas drifted, malformed rows accumulated, and the
original transform was lost. Everything needed to reconstruct the intended
normalization is described in `/app/data/schema.md`; do not search for or look
up a solution online.

Create a reusable stdlib-only executable at `/app/out/transform.py`. It must
read from `INPUT_DIR` and write to `OUTPUT_DIR` when those environment variables
are set, otherwise using `/app/data` and `/app/out`. The transform must discover
CSV, JSON Lines, and pipe-delimited legacy inputs, normalize region and kind to
lowercase, convert money values to exact integer cents, sort records by
`event_id`, and include each source filename.

Running the transform over the shipped inputs must create
`/app/out/normalized.jsonl` with the canonical records and
`/app/out/summary.json` with deterministic aggregates. Hidden verification uses
fresh local directories with different filenames, row ordering, casing,
duplicate regions, signed values, and malformed rows, so the implementation
must generalize beyond the visible files. Keep every write inside the selected
output directory and use neither dependencies nor the network.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
