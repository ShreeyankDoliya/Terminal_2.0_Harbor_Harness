# {{FORMAT_TAG}} Log Spec v1.0 DRAFT

This draft describes the visible log record families. Some operational semantics are intentionally redacted; the labelled `sample_*.json` files are examples, not a complete rule book.

## 1. Common Log Format

```
IP - - [DD/Mon/YYYY:HH:MM:SS ±ZZZZ] "METHOD PATH HTTP/x.y" STATUS BYTES
```

`IP` is the request client identifier. `METHOD`, `PATH`, `STATUS`, and the bracketed timestamp are significant.

## 2. Combined, Extended, EVENT, and CUSTOM records

Combined records append quoted referrer/user-agent fields and optional `key=value` fields after Common Log Format. Extended records place the timestamp first:

```
DD/Mon/YYYY:HH:MM:SS ±ZZZZ IP METHOD PATH STATUS BYTES duration=...
EVENT ts=[DD/Mon/YYYY:HH:MM:SS ±ZZZZ] client=IP method=METHOD path=PATH status=STATUS duration=...
CUSTOM ts=[DD/Mon/YYYY:HH:MM:SS ±ZZZZ] ip=IP request="METHOD PATH HTTP/x" status=STATUS bytes=N duration=...
```

## 3. Format selection algorithm

REDACTED. There is no header row and no explicit selector. Implementations must recover the record type from line structure.

## 4. Session records

```
SESSION_START sid=A101 user=alice ts=[DD/Mon/YYYY:HH:MM:SS ±ZZZZ]
ACTION sid=A101 verb=upload path=/data.tar ts=[DD/Mon/YYYY:HH:MM:SS ±ZZZZ]
```

Record structure is public. Aggregation semantics are REDACTED.

## 5. Timestamp and hour windows

Timestamps use `DD/Mon/YYYY:HH:MM:SS ±ZZZZ`. Hour-window semantics, including timezone treatment, are REDACTED.

## 6. Paths, methods, ties, and durations

Top-path tie handling is documented only by labelled examples and field consistency. Encoding-normalisation and case-normalisation details are REDACTED. Duration fields may appear as `duration=150`, `duration=0.15s`, `duration=150ms`, `duration=150000μs`, `duration=150000us`, or `duration=150000000ns`; normalisation details are REDACTED.

## 7. Conditional output

The base report keys are `total_requests`, `unique_ips`, `top_path`, `hourly_top_path`, and `p95_duration_ms`. The structures of optional `errors` and `sessions` keys are shown in instruction.md; the exact conditions for when they appear are REDACTED.
