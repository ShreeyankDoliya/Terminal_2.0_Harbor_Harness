Three services in `/app/logs` each append to their own event log. Their clocks are not synchronised, and one of the logs stops early without recording any error.

Reconstruct the true timeline and write it to `/app/out/timeline.json`.

The log format, the meaning of each event kind, and the definition of canonical order are documented in `/app/src/FORMAT.md`. Read it before you start.

Your output must be a single JSON object with exactly three keys.

`offsets` maps each service name to its clock offset in whole seconds relative to service `alpha`, so `alpha` is always zero. Derive each offset from the evidence in the logs rather than assuming it.

`timeline` is an array of every event that appears in any log, ordered canonically. Each element is an object with `event_id`, `service`, `corrected_ts`, `kind`, and `payload`, where `corrected_ts` is the RFC 3339 timestamp in `alpha` time.

`gaps` is a sorted array of the `event-id` values that some service proves happened but which appear in no log. An empty array asserts there is no such evidence, so do not emit one unless that is what the logs show.

You may read anything under `/app`. Do not modify anything in `/app/logs` or `/app/src`.
