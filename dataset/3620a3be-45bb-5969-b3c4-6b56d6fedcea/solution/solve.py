#!/usr/bin/env python3
"""PRIVATE reference solution for incremental-restore-chain."""

import hashlib
import json
import pathlib

APP = pathlib.Path("/app")
CHAIN = APP / "chain"


def apply_ops(state, ops):
    out = dict(state)
    for op in ops:
        if op["op"] == "set":
            out[op["key"]] = op["value"]
        elif op["op"] == "del":
            out.pop(op["key"], None)
        elif op["op"] == "incr":
            out[op["key"]] = int(out.get(op["key"], 0)) + int(op["by"])
    return out


base = json.loads((CHAIN / "base.json").read_text())
deltas = {}
for p in sorted(CHAIN.glob("delta_*.json")):
    d = json.loads(p.read_text())
    deltas[d["id"]] = d

children = {}
for d in deltas.values():
    children.setdefault(d["prev"], []).append(d["id"])


def longest(node):
    best = []
    for kid in sorted(children.get(node, [])):
        path = [kid] + longest(kid)
        if len(path) > len(best):
            best = path
    return best


order = longest("base")
state = dict(base)
for did in order:
    state = apply_ops(state, deltas[did]["ops"])
abandoned = sorted(set(deltas) - set(order))

(APP / "out").mkdir(parents=True, exist_ok=True)
(APP / "out" / "restore.json").write_text(json.dumps(
    {"order": order, "final_state": state, "abandoned": abandoned}, indent=2) + "\n")
print(f"path={len(order)} abandoned={abandoned}")
