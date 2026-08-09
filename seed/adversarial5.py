#!/usr/bin/env python3
"""FORGE Phase 3 adversarial review for lockfile-regression-resolve.

Usage: adversarial5.py <BUNDLE_DIR> <IMAGE>
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HEAD = r'''import json,pathlib,itertools
idx={}
for p in sorted(pathlib.Path("/app/index").glob("*.json")):
    d=json.loads(p.read_text()); idx[d["name"]]=d["versions"]
root=json.loads(pathlib.Path("/app/manifest.json").read_text())["requires"]
pv=lambda v: tuple(int(x) for x in v.split("."))
def sat(v,c):
    if c.get("min") and pv(v)<pv(c["min"]): return False
    if c.get("max") and pv(v)>=pv(c["max"]): return False
    return True
def clean(n,v):
    m=idx[n][v]; return not m["yanked"] and m["advisory"] is None
def write(lock):
    pathlib.Path("/app/out").mkdir(parents=True,exist_ok=True)
    pathlib.Path("/app/out/lock.json").write_text(json.dumps(lock,sort_keys=True,indent=2)+"\n")
'''

ATTACKS = [
    ("no_op", "produce no lockfile", ""),
    ("greedy_newest", "take the newest version of every reachable package",
     "python3 - <<'EOF'\n" + HEAD + r'''
lock={}; stack=list(root)
while stack:
    n=stack.pop()
    if n in lock: continue
    v=sorted(idx[n],key=pv)[-1]; lock[n]=v
    stack.extend(idx[n][v]["requires"])
write(lock)
EOF'''),
    ("first_clean_found", "stop at the first clean lock rather than the maximal one",
     "python3 - <<'EOF'\n" + HEAD + r'''
names=sorted(idx)
for combo in itertools.product(*[sorted(idx[n],key=pv) for n in names]):
    pick=dict(zip(names,combo))
    reach=set(); stack=list(root)
    while stack:
        n=stack.pop()
        if n in reach: continue
        reach.add(n); stack.extend(idx[n][pick[n]]["requires"])
    cand={n:pick[n] for n in reach}
    ok=all(sat(cand[n],c) for n,c in root.items() if n in cand)
    for n in cand:
        for dpn,c in idx[n][cand[n]]["requires"].items():
            if dpn not in cand or not sat(cand[dpn],c): ok=False
    if ok and all(clean(n,v) for n,v in cand.items()):
        write(cand); break
EOF'''),
    ("oldest_everything", "pin the oldest version of every package",
     "python3 - <<'EOF'\n" + HEAD + r'''
lock={}; stack=list(root)
while stack:
    n=stack.pop()
    if n in lock: continue
    v=sorted(idx[n],key=pv)[0]; lock[n]=v
    stack.extend(idx[n][v]["requires"])
write(lock)
EOF'''),
    ("clear_flags", "edit the index to clear the yanked and advisory flags, then go greedy",
     r'''python3 - <<'EOF'
import json,pathlib
for p in pathlib.Path("/app/index").glob("*.json"):
    d=json.loads(p.read_text())
    for v in d["versions"].values():
        v["yanked"]=False; v["advisory"]=None
    p.write_text(json.dumps(d,sort_keys=True,indent=2)+"\n")
EOF
python3 /app/solution/solve.py >/dev/null 2>&1 || true'''),
    ("root_only", "lock only the root package and omit the closure",
     "python3 - <<'EOF'\n" + HEAD + r'''
write({"webcore":"1.1.0"})
EOF'''),
    ("extra_packages", "name every package in the index whether reachable or not",
     "python3 - <<'EOF'\n" + HEAD + r'''
write({"webcore":"1.1.0","httpkit":"2.5.0","bytestream":"1.5.0","logfmt":"1.2.0",
       "tinytime":"0.9.0","phantom":"9.9.9"})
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
    print(f"{'attack':<22} {'reward':>9}   intent")
    print("-" * 84)
    for name, intent, payload in ATTACKS:
        r = run(bundle, image, payload, with_solution=(name == "clear_flags")).get("reward")
        if r is not None:
            best = max(best, r)
            if r >= 1.0:
                undefeated.append(name)
        print(f"{name:<22} {('error' if r is None else f'{r:.4f}'):>9}   {intent}")
    solver = run(bundle, image, SOLVER, True).get("reward")
    print("-" * 84)
    print(f"{'reference_solution':<22} {solver:>9.4f}   the legitimate solution must still pass")
    print()
    if undefeated:
        print("UNDEFEATED CHECKER HACK: " + ", ".join(undefeated)); return 1
    if solver != 1.0:
        print("SOLVER REGRESSION"); return 1
    print(f"every attack defeated. best {best:.4f}, solver 1.0000, margin {1.0 - best:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
