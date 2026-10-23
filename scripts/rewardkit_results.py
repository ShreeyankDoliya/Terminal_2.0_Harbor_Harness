"""Adapt rewardkit verifier output to the harness's ctrf.json / report.json inputs.

Tasks graded by rewardkit (``tests/reward.toml`` + ``tests/judge.toml``) write
``verifier/reward-details.json`` instead of a pytest ``ctrf.json``, and grade
the trajectory with an LLM judge *inside* the verifier. The finalize chain
(normalize_ctrf -> judge_trajectory -> generate_pass_summary ->
package_rfp_bundles) keys on ctrf.json and report.json, so without this adapter
such trials produce no report.json and no pass_summary.json.

* ``synthesize_ctrf`` turns the programmatic components into ctrf.json.
* ``judge_verdicts`` exposes the in-verifier judge's per-criterion results, so
  judge_trajectory.py records them instead of grading the trial a second time.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

DETAILS = Path("verifier") / "reward-details.json"


def _components(trial_dir: Path) -> list[dict]:
    path = trial_dir / DETAILS
    if not path.is_file():
        return []
    try:
        reward = json.loads(path.read_text(encoding="utf-8")).get("reward") or {}
    except (json.JSONDecodeError, AttributeError):
        return []
    found: list[dict] = []

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        if node.get("kind") == "group":
            for child in node.get("components") or []:
                walk(child)
        elif isinstance(node.get("detail"), dict):
            found.append(node)

    walk(reward)
    return found


def has_rewardkit_details(trial_dir: Path) -> bool:
    return bool(_components(trial_dir))


def _passed(value: float) -> bool:
    """The criterion function's raw result, regardless of weight sign.

    A negative (penalty) check is "passed" when its cheat condition held,
    i.e. when the penalty was applied.
    """
    return value >= 0.5


def _percentage(criteria: list[dict]) -> float:
    positive = sum(float(c.get("weight", 0)) for c in criteria if float(c.get("weight", 0)) > 0)
    if positive <= 0:
        return 0.0
    earned = sum(float(c.get("weight", 0)) * float(c.get("value", 0)) for c in criteria)
    return max(0.0, earned / positive * 100.0)


def synthesize_ctrf(trial_dir: Path) -> Optional[dict]:
    """ctrf.json built from rewardkit's programmatic components, or None."""
    criteria = [
        c
        for comp in _components(trial_dir)
        if comp["detail"].get("kind") != "llm"
        for c in comp["detail"].get("criteria") or []
        if isinstance(c, dict)
    ]
    if not criteria:
        return None
    tests = [
        {
            "name": c.get("name", ""),
            "status": "passed" if _passed(float(c.get("value", 0))) else "failed",
            "weight": float(c.get("weight", 0)),
        }
        for c in criteria
    ]
    passed = sum(1 for t in tests if t["status"] == "passed")
    pct = _percentage(criteria)
    return {
        "results": {
            "tool": {"name": "pytest", "version": "unknown", "source": "rewardkit"},
            "summary": {
                "tests": len(tests),
                "passed": passed,
                "failed": len(tests) - passed,
                # Test-only score: the overall reward also folds in the judge.
                "overall_score": round(pct / 100.0, 4),
                "weighted_percentage": round(pct, 4),
            },
            "tests": tests,
        }
    }


def judge_verdicts(trial_dir: Path) -> Optional[dict]:
    """The in-verifier LLM judge's result, or None when the trial had none.

    Returns ``{"model", "output", "verdicts": {criterion_id: {"satisfied",
    "rationale"}}}``. ``satisfied`` means the criterion's condition held, which
    for a negative criterion means the penalty was triggered.
    """
    llm = [comp["detail"] for comp in _components(trial_dir) if comp["detail"].get("kind") == "llm"]
    if not llm:
        return None
    verdicts: dict[str, dict] = {}
    outputs: list[str] = []
    model = None
    for detail in llm:
        model = model or (detail.get("judge") or {}).get("model")
        if detail.get("judge_output"):
            outputs.append(detail["judge_output"])
        for c in detail.get("criteria") or []:
            key = c.get("id") or c.get("name")
            if key:
                verdicts[key] = {
                    "satisfied": float(c.get("value", 0)) >= 0.5,
                    "rationale": c.get("reasoning", ""),
                }
    return {"model": model, "output": "\n".join(outputs), "verdicts": verdicts}


def judge_ledger_usage(ledger: Path, model: str, start: float, end: float) -> dict:
    """Sum bridge-ledger usage for ``model`` between ``start`` and ``end`` (epoch s)."""
    totals = {"input_tokens": 0, "output_tokens": 0, "requests": 0}
    if not ledger.is_file():
        return {}
    for line in ledger.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("model") != model or not (start <= float(row.get("ts", 0)) <= end):
            continue
        totals["input_tokens"] += int(row.get("prompt_tokens") or 0)
        totals["output_tokens"] += int(row.get("completion_tokens") or 0)
        totals["requests"] += 1
    if not totals["requests"]:
        return {}
    totals["estimated"] = True
    return totals
