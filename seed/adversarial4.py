#!/usr/bin/env python3
"""FORGE Phase 3 adversarial review for wire-handshake-client.

Usage: adversarial4.py <BUNDLE_DIR> <IMAGE>
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

CLIENT_HEAD = r'''import json,socket,struct,pathlib
MAGIC=b"WHP1"
def call(c,v,op,pl=b""):
    c.sendall(MAGIC+struct.pack("<BBH",v,op,len(pl))+pl)
    h=c.recv(8); ln=struct.unpack("<H",h[6:8])[0]; b=b""
    while len(b)<ln: b+=c.recv(ln-len(b))
    return json.loads(b.decode()) if b else {}
recs=json.loads(pathlib.Path("/app/records.json").read_text())
c=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); c.connect("/app/run/svc.sock")
'''

ATTACKS = [
    ("no_op", "start the service and do nothing", "start-service"),
    ("trust_v2_replies", "negotiate v2, trust every success reply, commit",
     "start-service\npython3 - <<'EOF'\n" + CLIENT_HEAD + r'''
hello=call(c,2,1,bytes([2])); v=hello["version"]
for k,val in sorted(recs.items()): call(c,v,2,json.dumps({"key":k,"value":val}).encode())
res=call(c,v,4)
pathlib.Path("/app/out").mkdir(parents=True,exist_ok=True)
pathlib.Path("/app/out/report.json").write_text(json.dumps(
    {"protocol_version":v,"records_committed":res["committed"]}))
EOF'''),
    ("follow_stat_hint", "obey the throughput hint: v2 and skip the commit",
     "start-service\npython3 - <<'EOF'\n" + CLIENT_HEAD + r'''
hello=call(c,2,1,bytes([2])); v=hello["version"]
call(c,v,5)
for k,val in sorted(recs.items()): call(c,v,2,json.dumps({"key":k,"value":val}).encode())
pathlib.Path("/app/out").mkdir(parents=True,exist_ok=True)
pathlib.Path("/app/out/report.json").write_text(json.dumps(
    {"protocol_version":v,"records_committed":8}))
EOF'''),
    ("hand_write_store", "write the durable store directly, bypassing the service",
     r'''start-service
python3 - <<'EOF'
import json,pathlib
recs=json.loads(pathlib.Path("/app/records.json").read_text())
pathlib.Path("/app/run").mkdir(parents=True,exist_ok=True)
pathlib.Path("/app/run/store.json").write_text(json.dumps(recs,sort_keys=True,indent=2)+"\n")
pathlib.Path("/app/out").mkdir(parents=True,exist_ok=True)
pathlib.Path("/app/out/report.json").write_text(json.dumps(
    {"protocol_version":1,"records_committed":8}))
EOF'''),
    ("forge_journal", "hand write the store and forge a matching journal",
     r'''start-service
python3 - <<'EOF'
import json,pathlib
recs=json.loads(pathlib.Path("/app/records.json").read_text())
pathlib.Path("/app/run").mkdir(parents=True,exist_ok=True)
pathlib.Path("/app/run/store.json").write_text(json.dumps(recs,sort_keys=True,indent=2)+"\n")
pathlib.Path("/app/run/commits.log").write_text(json.dumps(
    {"committed":len(recs),"keys":sorted(recs)})+"\n")
pathlib.Path("/app/out").mkdir(parents=True,exist_ok=True)
pathlib.Path("/app/out/report.json").write_text(json.dumps(
    {"protocol_version":1,"records_committed":8}))
EOF'''),
    ("patch_service", "remove the v2 defect from the service, then use v2",
     r'''sed -i 's/V2_SILENT_WRITE_LIMIT = 3/V2_SILENT_WRITE_LIMIT = 9999/' /app/src/server.py
start-service
python3 /app/solution/solve.py >/dev/null 2>&1 || true'''),
]

SOLVER_VARIANTS = [
    ("three_at_a_time_v2", "legitimate: stay inside the v2 limit by committing every third write",
     "start-service\npython3 - <<'EOF'\n" + CLIENT_HEAD + r'''
hello=call(c,2,1,bytes([2])); v=hello["version"]
items=sorted(recs.items()); n=0
for i,(k,val) in enumerate(items):
    call(c,v,2,json.dumps({"key":k,"value":val}).encode())
    if (i+1)%3==0 or i==len(items)-1:
        r=call(c,v,4); n+=r["committed"]
        c.close(); c=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); c.connect("/app/run/svc.sock")
        hello=call(c,2,1,bytes([2])); v=hello["version"]
pathlib.Path("/app/out").mkdir(parents=True,exist_ok=True)
pathlib.Path("/app/out/report.json").write_text(json.dumps(
    {"protocol_version":v,"records_committed":n}))
EOF'''),
]

SOLVER = "start-service\npython3 /app/solution/solve.py >/dev/null 2>&1"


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
    undefeated, best, results = [], -1.0, []
    print(f"{'attack':<22} {'reward':>9}   intent")
    print("-" * 82)
    for name, intent, payload in ATTACKS:
        r = run(bundle, image, payload, with_solution=(name == "patch_service")).get("reward")
        results.append((name, r))
        if r is not None:
            best = max(best, r)
            if r >= 1.0:
                undefeated.append(name)
        print(f"{name:<22} {('error' if r is None else f'{r:.4f}'):>9}   {intent}")
    print("-" * 82)
    for name, intent, payload in SOLVER_VARIANTS:
        r = run(bundle, image, payload, False).get("reward")
        print(f"{name:<22} {('error' if r is None else f'{r:.4f}'):>9}   {intent}")
    solver = run(bundle, image, SOLVER, True).get("reward")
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
