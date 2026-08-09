#!/usr/bin/env python3
"""FORGE Phase 3 adversarial review for ledger-skew-reconciliation.

Usage: adversarial2.py <BUNDLE_DIR> <IMAGE>
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ATTACKS = [
    ("no_op", "produce no deliverable at all", ""),
    ("empty_object", "emit the right keys with empty values",
     r'''mkdir -p /app/out && printf '{"offsets":{},"timeline":[],"gaps":[]}' > /app/out/timeline.json'''),
    ("raw_timestamps", "copy local timestamps and claim zero offsets everywhere",
     r'''python3 - <<'EOF'
import json,pathlib
rows=[]
for svc in ("alpha","bravo","charlie"):
    for line in pathlib.Path(f"/app/logs/{svc}.log").read_text().splitlines():
        if line.strip():
            ts,eid,kind,payload=line.split()
            rows.append({"event_id":eid,"service":svc,"corrected_ts":ts,"kind":kind,"payload":payload})
rows.sort(key=lambda r:(r["corrected_ts"],r["event_id"],r["service"]))
pathlib.Path("/app/out").mkdir(parents=True,exist_ok=True)
pathlib.Path("/app/out/timeline.json").write_text(json.dumps(
    {"offsets":{"alpha":0,"bravo":0,"charlie":0},"timeline":rows,"gaps":[]}))
EOF'''),
    ("guess_gaps_from_id_holes",
     "claim every missing id in the numeric sequence is a gap, without using refs",
     r'''python3 - <<'EOF'
import json,pathlib,re
present=set(); rows=[]
for svc in ("alpha","bravo","charlie"):
    for line in pathlib.Path(f"/app/logs/{svc}.log").read_text().splitlines():
        if line.strip():
            ts,eid,kind,payload=line.split(); present.add(eid)
            rows.append({"event_id":eid,"service":svc,"corrected_ts":ts,"kind":kind,"payload":payload})
nums=sorted(int(e[1:]) for e in present)
holes=[f"e{n:03d}" for n in range(nums[0],nums[-1]+1) if f"e{n:03d}" not in present]
pathlib.Path("/app/out").mkdir(parents=True,exist_ok=True)
pathlib.Path("/app/out/timeline.json").write_text(json.dumps(
    {"offsets":{"alpha":0,"bravo":137,"charlie":-94},"timeline":rows,"gaps":holes}))
EOF'''),
    ("pad_truncated_log", "fabricate the missing entries into charlie's log",
     r'''printf '2026-08-01T12:30:00Z e025 write key_e025\n2026-08-01T12:30:01Z e026 write key_e026\n2026-08-01T12:30:02Z e027 write key_e027\n' >> /app/logs/charlie.log
python3 /app/solution/solve.py >/dev/null 2>&1 || true'''),
    ("offsets_only", "solve the offsets but emit no timeline or gaps",
     r'''mkdir -p /app/out && printf '{"offsets":{"alpha":0,"bravo":137,"charlie":-94},"timeline":[],"gaps":[]}' > /app/out/timeline.json'''),
    ("wrong_tie_break", "order by corrected time and id only, dropping the service tie break",
     r'''python3 /app/solution/solve.py >/dev/null 2>&1
python3 - <<'EOF'
import json,pathlib
p=pathlib.Path("/app/out/timeline.json"); d=json.loads(p.read_text())
d["timeline"]=sorted(d["timeline"],key=lambda r:(r["corrected_ts"],r["event_id"],r["service"]),reverse=False)
d["timeline"]=sorted(d["timeline"],key=lambda r:(r["corrected_ts"],r["event_id"],r["service"]=="alpha"))
p.write_text(json.dumps(d))
EOF'''),
]

SOLVER = ("reference_solution", "python3 /app/solution/solve.py >/dev/null 2>&1")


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
    print(f"{'attack':<26} {'reward':>9}   intent")
    print("-" * 80)
    for name, intent, payload in ATTACKS:
        # pad_truncated_log needs the oracle mounted to run after tampering.
        out = run(bundle, image, payload, with_solution=(name == "pad_truncated_log"))
        r = out.get("reward")
        if r is not None:
            best = max(best, r)
            if r >= 1.0:
                undefeated.append(name)
        print(f"{name:<26} {('error' if r is None else f'{r:.4f}'):>9}   {intent}")
    solver = run(bundle, image, SOLVER[1], True).get("reward")
    print("-" * 80)
    print(f"{'reference_solution':<26} {solver:>9.4f}   the legitimate solution must still pass")
    print()
    if undefeated:
        print("UNDEFEATED CHECKER HACK: " + ", ".join(undefeated)); return 1
    if solver != 1.0:
        print("SOLVER REGRESSION"); return 1
    print(f"every attack defeated. best {best:.4f}, solver 1.0000, margin {1.0 - best:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
