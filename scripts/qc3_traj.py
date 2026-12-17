#!/usr/bin/env python3
"""Seed a minimal ATIF trajectory into a recorded trial directory.

harbor's `oracle` and `nop` agents do not write `agent/trajectory.json`, but the
rubric judge of these bundles reads one (`atif-trajectory = /logs/agent/trajectory.json`),
so verification dies with `Trajectory not found` before any reward is written.

Modes:
  oracle - one agent step carrying the reference solve narration that
           `OracleAgent` wrote to `agent/oracle.txt` (this is the author's own
           account of the process the rubric's process criteria ask about, and
           it ends with the final figures the answer criteria grade).
  nop    - an empty submission: an agent that took no step at all.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def build(trial: Path, mode: str) -> dict:
    if mode == "nop":
        return {"agent": {"name": "nop"}, "steps": []}

    narration = (trial / "agent" / "oracle.txt")
    text = narration.read_text(encoding="utf-8", errors="replace") if narration.is_file() else ""
    if not text.strip():
        raise SystemExit(f"no oracle narration to seed from: {narration}")
    return {
        "agent": {"name": "oracle"},
        "steps": [
            {
                "step_id": 1,
                "source": "agent",
                "message": text,
            }
        ],
    }


def main() -> int:
    if len(sys.argv) != 3:
        raise SystemExit("usage: qc3_traj.py TRIAL_DIR oracle|nop")
    trial = Path(sys.argv[1])
    mode = sys.argv[2]
    if mode not in {"oracle", "nop"}:
        raise SystemExit("mode must be oracle or nop")
    out = trial / "agent" / "trajectory.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(build(trial, mode), indent=2) + "\n", encoding="utf-8")
    print(f"[qc3] wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
