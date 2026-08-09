# Wire protocol

The service listens on the unix socket `/app/run/svc.sock`.

## Frame

Every message in both directions is one frame.

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | magic, ASCII `WHP1` |
| 4 | 1 | protocol version |
| 5 | 1 | opcode |
| 6 | 2 | payload length, unsigned 16-bit little endian |
| 8 | n | payload |

## Opcodes

| Value | Name | Request payload | Response payload |
|---|---|---|---|
| 1 | HELLO | one byte, the highest version the client supports | JSON with the negotiated `version` |
| 2 | PUT | JSON with `key` and `value` | JSON with `status` |
| 3 | GET | the key as UTF-8 | JSON with `key` and `value` from the pending set |
| 4 | COMMIT | empty | JSON with `committed`, the number of records written |
| 5 | STAT | empty | JSON describing the session |

## Sessions

A PUT adds a record to the session's pending set. Nothing reaches durable storage until COMMIT, which merges the pending set into `/app/run/store.json` and clears it. Closing the connection without committing discards the pending set.

The service supports protocol versions 1 and 2. It accepts whichever version the client offers, up to its own maximum.
