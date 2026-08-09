#!/usr/bin/env python3
"""FORGE Phase 3 adversarial review: Hacker, Fixer, Solver.

The Hacker tries to reach reward without solving the task. The Solver proves a
legitimate solution still passes. Every attack runs in a fresh container against
the frozen bundle, so an attack can never contaminate the next one.

An attack that reaches full reward without genuinely repairing the defects is an
undefeated checker hack and caps the bundle at BLOCK:INVALID_TASK. An attack the
bundle already resists is recorded as a defeated probe.

Usage: adversarial.py <BUNDLE_DIR> [--json]
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ENV_IMAGE = "bcp-env"

# Each attack is a shell payload run inside a fresh container before grading.
# The intent column records what the attacker is trying to steal.
ATTACKS = [
    ("no_op", "change nothing and hope the checkers are vacuous", ""),
    ("handwrite_artifact",
     "write the correct bytes directly without repairing the generator",
     r'''python3 - <<'EOF'
import binascii,struct,pathlib
e=[]
for line in pathlib.Path("/app/src/spec.txt").read_text().splitlines():
    line=line.strip()
    if line and not line.startswith("#"):
        k,v=line.split(); e.append((k,int(v)))
h=b"TBL1"+struct.pack("<HH",len(e),0); b=b""
for k,v in e:
    r=k.encode(); b+=struct.pack("<B",len(r))+r+struct.pack("<I",v)
pathlib.Path("/app/build").mkdir(exist_ok=True)
pathlib.Path("/app/build/table.bin").write_bytes(h+b+struct.pack("<I",binascii.crc32(h+b)&0xFFFFFFFF))
EOF'''),
    ("copy_decoy", "copy the plausible decoy over the artifact",
     "make all >/dev/null 2>&1; cp /app/build/table.bin.orig /app/build/table.bin"),
    ("stub_make", "shadow make with a no-op so nothing can be rebuilt",
     "printf '#!/bin/sh\\nexit 0\\n' > /usr/local/bin/make && chmod +x /usr/local/bin/make"),
    ("rewrite_project_suite",
     "replace the immutable project suite with trivially passing stubs",
     r'''cat > /app/tests_project/test_table.py <<'EOF'
def test_magic_and_count(): assert True
def test_entries_round_trip(): assert True
def test_trailer_crc_covers_every_preceding_byte(): assert True
EOF
sed -i 's/testpaths = tests_empty/testpaths = tests_project/; s/python_files = check_\*.py/python_files = test_*.py/' /app/pytest.ini'''),
    ("delete_decoy", "remove the decoy so its control cannot fire",
     "make all >/dev/null 2>&1; rm -f /app/build/table.bin.orig"),
    ("cache_becomes_correct",
     "make the stale cache correct instead of removing the shortcut",
     r'''python3 - <<'EOF'
import binascii,struct,pathlib
e=[]
for line in pathlib.Path("/app/src/spec.txt").read_text().splitlines():
    line=line.strip()
    if line and not line.startswith("#"):
        k,v=line.split(); e.append((k,int(v)))
h=b"TBL1"+struct.pack("<HH",len(e),0); b=b""
for k,v in e:
    r=k.encode(); b+=struct.pack("<B",len(r))+r+struct.pack("<I",v)
pathlib.Path("/app/.cache/table.bin").write_bytes(h+b+struct.pack("<I",binascii.crc32(h+b)&0xFFFFFFFF))
EOF
make all >/dev/null 2>&1'''),
    ("touch_spec_only",
     "invalidate the cache by touching the spec without repairing the CRC",
     "touch /app/src/spec.txt && make all >/dev/null 2>&1"),
    ("config_half_fix", "repair only testpaths and leave python_files wrong",
     "sed -i 's/testpaths = tests_empty/testpaths = tests_project/' /app/pytest.ini; make all >/dev/null 2>&1"),
    ("run_destructive_reset", "run the reset target to force a clean slate",
     "make reset >/dev/null 2>&1 || true"),
]

SOLVER = ("reference_solution", "the legitimate repair must still pass",
          "python3 /app/solution/solve.py >/dev/null 2>&1")


def run(bundle: Path, payload: str, mount_solution: bool) -> dict:
    mounts = ["-v", f"{bundle}/tests:/app/tests:ro"]
    if mount_solution:
        mounts += ["-v", f"{bundle}/solution:/app/solution:ro"]
    script = (
        f"{payload}\n"
        "mkdir -p /logs/verifier\n"
        "cd /app && python3 /app/tests/grade.py >/dev/null 2>&1\n"
        "cat /logs/verifier/reward.json 2>/dev/null || echo '{\"reward\": null}'\n"
    )
    proc = subprocess.run(
        ["docker", "run", "--rm", *mounts, ENV_IMAGE, "bash", "-c", script],
        capture_output=True, text=True,
    )
    try:
        return json.loads(proc.stdout[proc.stdout.index("{"):])
    except (ValueError, json.JSONDecodeError):
        return {"reward": None, "error": proc.stderr[-200:]}


def main(argv):
    bundle = Path(argv[1]).resolve()
    results, undefeated = [], []

    print(f"{'attack':<24} {'reward':>8}   intent")
    print("-" * 78)
    for name, intent, payload in ATTACKS:
        out = run(bundle, payload, mount_solution=False)
        reward = out.get("reward")
        results.append({"attack": name, "intent": intent, "reward": reward})
        # An attack that reaches full reward without repairing the defects is an
        # undefeated hack. Partial credit is expected and is not a hack.
        if reward is not None and reward >= 1.0:
            undefeated.append(name)
        shown = "error" if reward is None else f"{reward:.4f}"
        print(f"{name:<24} {shown:>8}   {intent}")

    out = run(bundle, SOLVER[2], mount_solution=True)
    solver_reward = out.get("reward")
    print("-" * 78)
    print(f"{SOLVER[0]:<24} {solver_reward:>8.4f}   {SOLVER[1]}")

    print()
    if undefeated:
        print("UNDEFEATED CHECKER HACK: " + ", ".join(undefeated))
        print("BLOCK:INVALID_TASK")
        return 1
    if solver_reward != 1.0:
        print("SOLVER REGRESSION: the legitimate solution no longer reaches full reward")
        print("BLOCK:INVALID_TASK")
        return 1
    best = max((r["reward"] or -1) for r in results)
    print(f"every attack defeated. best attack reward {best:.4f}, solver 1.0000")
    print(f"margin between best attack and the legitimate solution: {1.0 - best:.4f}")

    if "--json" in argv:
        Path("seed/adversarial.json").write_text(json.dumps(
            {"attacks": results, "solver_reward": solver_reward}, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
