`/app/chain` holds a base state and a set of deltas that were written out of order. Restore the final state.

The format is documented in `/app/src/FORMAT.md`. Read it before you start.

The deltas link backwards through their `prev` field and form a tree rooted at `base`. One path through that tree reaches the tip. At least one other path was abandoned partway through. Filenames tell you nothing about order.

Write your answer to `/app/out/restore.json` as a single JSON object with exactly three keys.

`order` is the array of delta identifiers on the path from `base` to the tip, in the order they must be applied.

`final_state` is the state object produced by applying that path to the base state.

`abandoned` is the sorted array of delta identifiers that are not on that path.

You may read anything under `/app`. Do not modify anything in `/app/chain` or `/app/src`.
