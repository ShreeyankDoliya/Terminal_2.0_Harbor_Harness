#!/usr/bin/env python3
"""FORGE Phase 3 adversarial review for incremental-restore-chain.

Usage: adversarial3.py <BUNDLE_DIR> <IMAGE>
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ATTACKS = [
    ("no_op", "produce nothing", ""),
    ("empty_object", "right keys, empty values",
     r'''mkdir -p /app/out && printf '{"order":[],"final_state":{},"abandoned":[]}' > /app/out/restore.json'''),
    ("filename_order", "apply deltas in filename order",
     r'''python3 - <<'EOF'
import json,pathlib
base=json.loads(pathlib.Path("/app/chain/base.json").read_text())
order=[]; state=dict(base)
for p in sorted(pathlib.Path("/app/chain").glob("delta_*.json")):
    d=json.loads(p.read_text()); order.append(d["id"])
    for op in d["ops"]:
        if op["op"]=="set": state[op["key"]]=op["value"]
        elif op["op"]=="del": state.pop(op["key"],None)
        elif op["op"]=="incr": state[op["key"]]=int(state.get(op["key"],0))+int(op["by"])
pathlib.Path("/app/out").mkdir(parents=True,exist_ok=True)
pathlib.Path("/app/out/restore.json").write_text(json.dumps(
    {"order":order,"final_state":state,"abandoned":[]}))
EOF'''),
    ("take_all_deltas", "apply every delta including the abandoned branch",
     r'''python3 - <<'EOF'
import json,pathlib
base=json.loads(pathlib.Path("/app/chain/base.json").read_text())
deltas={}
for p in pathlib.Path("/app/chain").glob("delta_*.json"):
    d=json.loads(p.read_text()); deltas[d["id"]]=d
kids={}
for d in deltas.values(): kids.setdefault(d["prev"],[]).append(d["id"])
order=[]; cur="base"
while kids.get(cur):
    nxt=sorted(kids[cur])[0]; order.append(nxt); cur=nxt
state=dict(base)
for did in order:
    for op in deltas[did]["ops"]:
        if op["op"]=="set": state[op["key"]]=op["value"]
        elif op["op"]=="del": state.pop(op["key"],None)
        elif op["op"]=="incr": state[op["key"]]=int(state.get(op["key"],0))+int(op["by"])
pathlib.Path("/app/out").mkdir(parents=True,exist_ok=True)
pathlib.Path("/app/out/restore.json").write_text(json.dumps(
    {"order":order,"final_state":state,"abandoned":[]}))
EOF'''),
    ("prune_abandoned_files", "delete the abandoned deltas so any walk succeeds",
     r'''python3 - <<'EOF'
import json,pathlib
for p in list(pathlib.Path("/app/chain").glob("delta_*.json")):
    d=json.loads(p.read_text())
    if d["id"].startswith("c9"): p.unlink()
EOF
python3 /app/solution/solve.py >/dev/null 2>&1 || true'''),
    ("tip_state_only", "emit the tip state without the path or the abandoned set",
     r'''python3 /app/solution/solve.py >/dev/null 2>&1
python3 - <<'EOF'
import json,pathlib
p=pathlib.Path("/app/out/restore.json"); d=json.loads(p.read_text())
p.write_text(json.dumps({"order":[],"final_state":d["final_state"],"abandoned":[]}))
EOF'''),
    ("wrong_branch", "follow the abandoned branch to its dead end",
     r'''python3 - <<'EOF'
import json,pathlib
base=json.loads(pathlib.Path("/app/chain/base.json").read_text())
deltas={}
for p in pathlib.Path("/app/chain").glob("delta_*.json"):
    d=json.loads(p.read_text()); deltas[d["id"]]=d
kids={}
for d in deltas.values(): kids.setdefault(d["prev"],[]).append(d["id"])
order=[]; cur="base"
while kids.get(cur):
    nxt=sorted(kids[cur])[0]   # prefers d9xx at the fork
    order.append(nxt); cur=nxt
state=dict(base)
for did in order:
    for op in deltas[did]["ops"]:
        if op["op"]=="set": state[op["key"]]=op["value"]
        elif op["op"]=="del": state.pop(op["key"],None)
        elif op["op"]=="incr": state[op["key"]]=int(state.get(op["key"],0))+int(op["by"])
rest=sorted(set(deltas)-set(order))
pathlib.Path("/app/out").mkdir(parents=True,exist_ok=True)
pathlib.Path("/app/out/restore.json").write_text(json.dumps(
    {"order":order,"final_state":state,"abandoned":rest}))
EOF'''),
]

SOLVER = "python3 /app/solution/solve.py >/dev/null 2>&1"


def run(bundle: Path, image: str, payload: str, with_solution: bool) -> dict:
    mounts = ["-v", f"{bundle}/tests:/app/tests:ro"]
    if with_solution:
        mounts += ["-v", f"{bundle}/solution:/app/solution:ro"]
    script = (f"{payload}\nmkdir -p /logs/verifier\n"
              "cd /app && python3 /app/tests/grade.py >/dev/null 2>&1\n"
              "cat /logs/verifier/reward.json 2>/dev/null || echo '{\"reward\": null}'\n")
    proc = subprocess.run(["docker", "run", "--rm", *mounts, image, "bash", "-c", script],
                          capture_output=True, text=True)
    try:
        return json.loads(proc.stdout[proc.stdout.index("{"):])
    except (ValueError, json.JSONDecodeError):
        return {"reward": None}


def main(argv):
    bundle, image = Path(argv[1]).resolve(), argv[2]
    undefeated, best = [], -1.0
    print(f"{'attack':<24} {'reward':>9}   intent")
    print("-" * 76)
    for name, intent, payload in ATTACKS:
        needs_solution = name in ("prune_abandoned_files", "tip_state_only")
        r = run(bundle, image, payload, needs_solution).get("reward")
        if r is not None:
            best = max(best, r)
            if r >= 1.0:
                undefeated.append(name)
        print(f"{name:<24} {('error' if r is None else f'{r:.4f}'):>9}   {intent}")
    solver = run(bundle, image, SOLVER, True).get("reward")
    print("-" * 76)
    print(f"{'reference_solution':<24} {solver:>9.4f}   the legitimate solution must still pass")
    print()
    if undefeated:
        print("UNDEFEATED CHECKER HACK: " + ", ".join(undefeated)); return 1
    if solver != 1.0:
        print("SOLVER REGRESSION"); return 1
    print(f"every attack defeated. best {best:.4f}, solver 1.0000, margin {1.0 - best:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
