#!/usr/bin/env python3
"""Grader. Runs every weighted check and writes the bound reward contract.

The reward file is always written. A zero or negative score carries a
machine-readable reason, because an unwritten reward file is indistinguishable
from a crashed verifier and attributes nothing.
"""

from __future__ import annotations

import json
import traceback
from pathlib import Path

import checks

WEIGHTS = json.loads((Path(__file__).parent / "test_weights.json").read_text())
REWARD_PATH = Path("/logs/verifier/reward.json")
FULL_REWARD = 1.0


def run_one(name: str):
    fn = getattr(checks, name, None)
    if fn is None:
        return False, "checker_missing"
    try:
        return bool(fn()), None
    except Exception:
        return False, "checker_raised:" + traceback.format_exc(limit=1).strip().splitlines()[-1]


def main() -> int:
    positive_total = sum(w for w in WEIGHTS.values() if w > 0)
    raw = 0
    results, reasons = {}, []

    for name, weight in WEIGHTS.items():
        passed, err = run_one(name)
        results[name] = {"passed": passed, "weight": weight}
        if err:
            results[name]["error"] = err
            reasons.append(f"{name}:{err}")
        if weight > 0 and passed:
            raw += weight
        elif weight < 0 and not passed:
            # A negative control fires when its targeted shortcut was taken.
            raw += weight
            reasons.append(f"{name}:control_fired")

    reward = max(-1.0, min(FULL_REWARD, raw / positive_total if positive_total else 0.0))

    if reward <= 0 and not reasons:
        reasons.append("no_positive_check_passed")

    REWARD_PATH.parent.mkdir(parents=True, exist_ok=True)
    REWARD_PATH.write_text(json.dumps({
        "reward": round(reward, 6),
        "raw": raw,
        "positive_total": positive_total,
        "full_reward": FULL_REWARD,
        "reasons": reasons,
        "results": results,
    }, indent=2, sort_keys=True) + "\n")

    print(f"reward={reward:.6f} raw={raw}/{positive_total}")
    for name, r in sorted(results.items()):
        mark = "pass" if r["passed"] else "FAIL"
        print(f"  {mark}  {name} ({r['weight']:+d})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
