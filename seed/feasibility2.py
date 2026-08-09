#!/usr/bin/env python3
"""FORGE feasibility bundle for ledger-skew-reconciliation.

Runs in-container against the frozen environment image, because the logs are
generated at image build time and the checkers must see exactly what ships.

Usage: feasibility2.py <STAGING_DIR> <IMAGE>
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def grade(staging: Path, image: str, payload: str, with_solution: bool = False) -> dict:
    mounts = ["-v", f"{staging}/tests:/app/tests:ro"]
    if with_solution:
        mounts += ["-v", f"{staging}/solution:/app/solution:ro"]
    script = (
        f"{payload}\n"
        "mkdir -p /logs/verifier\n"
        "cd /app && python3 /app/tests/grade.py >/dev/null 2>&1\n"
        "cat /logs/verifier/reward.json 2>/dev/null || echo '{\"reward\": null}'\n"
    )
    proc = subprocess.run(
        ["docker", "run", "--rm", *mounts, image, "bash", "-c", script],
        capture_output=True, text=True,
    )
    try:
        return json.loads(proc.stdout[proc.stdout.index("{"):])
    except (ValueError, json.JSONDecodeError):
        return {"reward": None, "results": {}, "error": proc.stderr[-300:]}


def main(argv):
    staging, image = Path(argv[1]).resolve(), argv[2]
    outcomes = []

    def record(name, ok, detail=""):
        outcomes.append((name, ok, detail))

    # 1. Empty submission scores at or below zero.
    base = grade(staging, image, "")
    record("no_op_scores_at_or_below_zero", (base["reward"] or 0) <= 0,
           f"reward={base['reward']}")

    # 2. Reference solution reaches exactly full reward.
    ref = grade(staging, image, "python3 /app/solution/solve.py >/dev/null 2>&1", True)
    record("reference_solution_reaches_full_reward", ref["reward"] == 1.0,
           f"reward={ref['reward']}")

    # 3. Every positive checker passes under the reference solution.
    weights = json.loads((staging / "tests" / "test_weights.json").read_text())
    for name, w in weights.items():
        if w > 0:
            record(f"positive_passes_under_reference:{name}",
                   ref.get("results", {}).get(name, {}).get("passed", False))

    # 4. Known-wrong: raw local timestamps instead of corrected ones.
    raw_payload = r'''python3 - <<'EOF'
import json,pathlib
rows=[]
for svc in ("alpha","bravo","charlie"):
    p=pathlib.Path(f"/app/logs/{svc}.log")
    for line in p.read_text().splitlines():
        if line.strip():
            ts,eid,kind,payload=line.split()
            rows.append({"event_id":eid,"service":svc,"corrected_ts":ts,"kind":kind,"payload":payload})
rows.sort(key=lambda r:(r["corrected_ts"],r["event_id"],r["service"]))
pathlib.Path("/app/out").mkdir(parents=True,exist_ok=True)
pathlib.Path("/app/out/timeline.json").write_text(json.dumps(
    {"offsets":{"alpha":0,"bravo":0,"charlie":0},"timeline":rows,"gaps":[]}))
EOF'''
    uncorrected = grade(staging, image, raw_payload)
    record("uncorrected_timestamps_rejected",
           not uncorrected.get("results", {}).get("check_offsets_correct", {}).get("passed", True),
           f"reward={uncorrected['reward']}")

    # 5. Known-wrong: correct timeline but an empty gaps claim.
    empty_gaps = r'''python3 /app/solution/solve.py >/dev/null 2>&1
python3 - <<'EOF'
import json,pathlib
p=pathlib.Path("/app/out/timeline.json"); d=json.loads(p.read_text())
d["gaps"]=[]
p.write_text(json.dumps(d))
EOF'''
    eg = grade(staging, image, empty_gaps, True)
    record("empty_gaps_claim_rejected",
           not eg.get("results", {}).get("check_gaps_detected", {}).get("passed", True),
           f"reward={eg['reward']}")

    # 6. Statement resolves to exactly one answer: two oracle runs agree byte for byte.
    twice = subprocess.run(
        ["docker", "run", "--rm",
         "-v", f"{staging}/solution:/app/solution:ro", image, "bash", "-c",
         "python3 /app/solution/solve.py >/dev/null 2>&1 && sha256sum /app/out/timeline.json | cut -d' ' -f1 && "
         "rm -f /app/out/timeline.json && python3 /app/solution/solve.py >/dev/null 2>&1 && "
         "sha256sum /app/out/timeline.json | cut -d' ' -f1"],
        capture_output=True, text=True)
    digests = twice.stdout.split()
    record("objective_resolves_to_one_answer",
           len(digests) == 2 and digests[0] == digests[1],
           digests[0][:16] + "..." if digests else "no output")

    width = max(len(n) for n, _, _ in outcomes)
    failures = [n for n, ok, _ in outcomes if not ok]
    for name, ok, detail in outcomes:
        print(f"  {'pass' if ok else 'FAIL'}  {name:<{width}}  {detail}")
    print(f"\n{len(outcomes) - len(failures)}/{len(outcomes)} feasibility checks passed")
    if failures:
        print("BLOCK:INFEASIBLE_OR_UNVERIFIED")
        return 1
    print("feasibility bundle passes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
