# Snapshot chain format

`/app/chain/base.json` is the starting state, a JSON object of key to value.

Every other file in `/app/chain` is a delta. Filenames carry no ordering information.

## Delta

| Field | Meaning |
|---|---|
| `id` | The delta's own identifier |
| `prev` | The identifier this delta applies on top of, or `base` for the first |
| `ops` | An ordered list of operations |
| `state_sha256` | SHA-256 of the state after this delta is applied |

## Operations

`set` assigns `value` to `key`. `del` removes `key` if present. `incr` adds the integer `by` to the integer already at `key`, treating an absent key as zero.

## State hash

The recorded `state_sha256` is taken over the state serialised as JSON with sorted keys and no insignificant whitespace, using the separators `,` and `:`.

## Chains and branches

Deltas link backwards through `prev`, forming a tree rooted at `base`. Exactly one path through that tree reaches the tip, meaning the delta no other delta names as its `prev` and which lies on the longest path from the root. Any other path is an abandoned branch. An abandoned branch is internally consistent, so no single delta reveals that it was abandoned.
