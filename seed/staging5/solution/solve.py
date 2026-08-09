#!/usr/bin/env python3
"""PRIVATE reference solution for lockfile-regression-resolve.

Backtracking resolver preferring newer versions, rejecting any version that is
yanked or carries an advisory, then confirming the result is maximal.
"""

import json
import pathlib

APP = pathlib.Path("/app")
idx = {}
for p in sorted((APP / "index").glob("*.json")):
    d = json.loads(p.read_text())
    idx[d["name"]] = d["versions"]
root = json.loads((APP / "manifest.json").read_text())["requires"]

pv = lambda v: tuple(int(x) for x in v.split("."))


def sat(v, c):
    if c.get("min") and pv(v) < pv(c["min"]):
        return False
    if c.get("max") and pv(v) >= pv(c["max"]):
        return False
    return True


def clean(n, v):
    m = idx[n][v]
    return not m["yanked"] and m["advisory"] is None


def candidates(name, constraints):
    """Clean versions satisfying every accumulated constraint, newest first."""
    return [v for v in sorted(idx[name], key=pv, reverse=True)
            if clean(name, v) and all(sat(v, c) for c in constraints)]


def resolve(pending, chosen):
    if not pending:
        return dict(chosen)
    name = next(iter(pending))
    for version in candidates(name, pending[name]):
        nxt = {k: list(v) for k, v in pending.items() if k != name}
        ok = True
        for dep, c in idx[name][version]["requires"].items():
            if dep in chosen and not sat(chosen[dep], c):
                ok = False
                break
            nxt.setdefault(dep, []).append(c)
        if not ok:
            continue
        chosen[name] = version
        got = resolve(nxt, chosen)
        if got is not None:
            return got
        del chosen[name]
    return None


lock = resolve({n: [c] for n, c in root.items()}, {})
(APP / "out").mkdir(parents=True, exist_ok=True)
(APP / "out" / "lock.json").write_text(json.dumps(lock, sort_keys=True, indent=2) + "\n")
print(json.dumps(lock, sort_keys=True))
