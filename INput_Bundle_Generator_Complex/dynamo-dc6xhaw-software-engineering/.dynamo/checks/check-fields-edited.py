#!/usr/bin/env python3
"""Fail if any task.toml field that the author must fill in is still a placeholder.

Presence is checked separately (check-task-fields). This check verifies the values
were actually edited: no empty strings, empty lists, zero estimates, or scaffold
placeholders left behind.

Usage: check-fields-edited.py <task-dir>   (reads <task-dir>/task.toml)
"""
import sys
import tomllib

PLACEHOLDER_NAMES = {"", "dynamo/your-task-name", "your-task-name"}


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: check-fields-edited.py <task-dir>", file=sys.stderr)
        return 2
    path = f"{sys.argv[1].rstrip('/')}/task.toml"
    try:
        with open(path, "rb") as f:
            cfg = tomllib.load(f)
    except FileNotFoundError:
        print(f"FAIL {path}: file not found")
        return 1
    except Exception as e:
        print(f"FAIL {path}: not valid TOML ({e})")
        return 1

    task = cfg.get("task", {})
    meta = cfg.get("metadata", {})
    fails = []

    name = str(task.get("name", "")).strip()
    if name in PLACEHOLDER_NAMES:
        fails.append("[task].name is still the placeholder")
    if not str(task.get("description", "")).strip():
        fails.append("[task].description is empty")

    for field in ("category", "subcategory",
                  "difficulty_explanation", "solution_explanation",
                  "verification_explanation"):
        if not str(meta.get(field, "")).strip():
            fails.append(f"[metadata].{field} is empty")

    for field in ("task_objective", "artifact_type"):
        val = meta.get(field)
        if not isinstance(val, list) or len(val) == 0:
            fails.append(f"[metadata].{field} is empty")

    try:
        if float(meta.get("expert_time_estimate_hours", 0)) <= 0:
            fails.append("[metadata].expert_time_estimate_hours must be > 0")
    except (TypeError, ValueError):
        fails.append("[metadata].expert_time_estimate_hours must be a number > 0")

    if fails:
        for f in fails:
            print(f"FAIL {path}: {f}")
        return 1
    print(f"OK {path}: all author fields filled in")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
