"""Deterministic snapshot-chain generator.

The chain is built rather than sampled so the fork, the abandoned branch, and
the tip are guaranteed to exist. Delta filenames are deliberately shuffled
against apply order, because a chain recoverable from filename order alone would
test sorting rather than chain reasoning.
"""

import hashlib
import json
import pathlib
import random

SEED = 20260811
CHAIN_LENGTH = 24
FORK_AT = 10          # index in the main chain where the abandoned branch splits
ABANDONED_LENGTH = 2
KEYS = [f"k{i:02d}" for i in range(14)]


def state_hash(state):
    return hashlib.sha256(
        json.dumps(state, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def apply_ops(state, ops):
    out = dict(state)
    for op in ops:
        kind = op["op"]
        if kind == "set":
            out[op["key"]] = op["value"]
        elif kind == "del":
            out.pop(op["key"], None)
        elif kind == "incr":
            out[op["key"]] = int(out.get(op["key"], 0)) + int(op["by"])
    return out


def make_ops(rng, state, i):
    ops = []
    for _ in range(rng.randint(1, 3)):
        key = rng.choice(KEYS)
        roll = rng.random()
        if roll < 0.6 or key not in state:
            ops.append({"op": "set", "key": key, "value": f"v{i:02d}_{rng.randint(10, 99)}"})
        elif roll < 0.85:
            ops.append({"op": "incr", "key": key, "by": rng.randint(1, 9)})
            if not isinstance(state.get(key), int):
                ops[-1] = {"op": "set", "key": key, "value": rng.randint(1, 50)}
        else:
            ops.append({"op": "del", "key": key})
    return ops


def main():
    rng = random.Random(SEED)
    out = pathlib.Path("/app/chain")
    out.mkdir(parents=True, exist_ok=True)

    base = {"k00": 0, "k01": "seed"}
    (out / "base.json").write_text(json.dumps(base, sort_keys=True, indent=2) + "\n")

    deltas = []
    state = dict(base)
    prev = "base"

    for i in range(CHAIN_LENGTH):
        ops = make_ops(rng, state, i)
        state = apply_ops(state, ops)
        did = f"d{i:03d}"
        deltas.append({
            "id": did, "prev": prev, "ops": ops, "state_sha256": state_hash(state),
        })
        prev = did
        if i == FORK_AT:
            # An abandoned branch splits here. It is internally consistent, so
            # nothing local marks it as wrong. Only the fact that it dead-ends
            # rather than reaching the tip distinguishes it.
            fork_state = dict(state)
            fork_prev = did
            for j in range(ABANDONED_LENGTH):
                fops = make_ops(rng, fork_state, 900 + j)
                fork_state = apply_ops(fork_state, fops)
                # The abandoned branch is named so it sorts BEFORE the main
                # continuation. A naive walk that always takes the first
                # child alphabetically must therefore take the wrong branch
                # and dead end, rather than stumbling onto the answer.
                fid = f"c9{j:02d}"
                deltas.append({
                    "id": fid, "prev": fork_prev, "ops": fops,
                    "state_sha256": state_hash(fork_state),
                })
                fork_prev = fid

    # Shuffle the write order so filenames carry no ordering information.
    order = list(range(len(deltas)))
    rng.shuffle(order)
    for n, idx in enumerate(order):
        (out / f"delta_{n:03d}.json").write_text(
            json.dumps(deltas[idx], sort_keys=True, indent=2) + "\n"
        )

    print(f"wrote base plus {len(deltas)} deltas, chain length {CHAIN_LENGTH}, "
          f"abandoned branch {ABANDONED_LENGTH} at fork {FORK_AT}")


if __name__ == "__main__":
    main()
