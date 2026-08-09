# Ledger log format

Each service appends one event per line to its own log.

```
<local-timestamp> <event-id> <kind> <payload>
```

`local-timestamp` is RFC 3339 in the service's own clock, which is not synchronised with the others. `event-id` is globally unique. `kind` is one of `sync`, `write`, or `ref`.

## Kinds

A `sync` event is emitted by two services at the same real instant and carries the same `event-id` in both logs. The difference between the two local timestamps is the clock offset between those services.

A `write` event records a state change. Its payload is the key it wrote.

A `ref` event records that a service observed an earlier `write` from any service. Its payload is the `event-id` of that write. A `ref` therefore proves the referenced write happened, even when the writing service's log does not contain it.

## Canonical order

The canonical timeline is every event from every service, ordered by corrected time, where corrected time is the local timestamp shifted by that service's offset relative to the reference service `alpha`. Ties break by `event-id` ascending, then by service name ascending. The second tie break matters because a `sync` pair carries the same `event-id` in two logs at the same corrected time, so without it the order would not be total.
