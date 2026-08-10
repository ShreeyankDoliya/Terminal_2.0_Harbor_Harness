#!/usr/bin/env python3
"""Validate task.toml diversity labels against the controlled vocabulary.

Checks [metadata]:
  * category        — must be one of the taxonomy categories (FAIL otherwise)
  * subcategory     — should belong to that category (Warning if not; the spec allows
                      additional subcategories, so it is non-blocking)
  * task_objective  — closed set: every value must be a valid objective (FAIL otherwise)
  * artifact_type   — closed set: every value must be a valid artifact type (FAIL otherwise)

Vocabulary: .dynamo/diversity-taxonomy.toml (sibling of the checks/ dir).
Usage: check-diversity-labels.py <task-dir>   (reads <task-dir>/task.toml)
"""
import os
import sys
import tomllib


def norm(s: str) -> str:
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: check-diversity-labels.py <task-dir>", file=sys.stderr)
        return 2
    here = os.path.dirname(os.path.abspath(__file__))
    tax_path = os.path.join(here, "..", "diversity-taxonomy.toml")
    task_path = f"{sys.argv[1].rstrip('/')}/task.toml"
    try:
        tax = tomllib.load(open(tax_path, "rb"))
    except Exception as e:
        print(f"FAIL {tax_path}: cannot load taxonomy ({e})")
        return 1
    try:
        cfg = tomllib.load(open(task_path, "rb"))
    except Exception as e:
        print(f"FAIL {task_path}: not valid TOML ({e})")
        return 1

    meta = cfg.get("metadata", {})
    cats = tax.get("categories", {})
    cat_by_norm = {norm(k): k for k in cats}
    obj_ok = {norm(x) for x in tax.get("task_objective", [])}
    art_ok = {norm(x) for x in tax.get("artifact_type", [])}

    fails, warns = [], []

    # category
    cat = meta.get("category", "")
    canon_cat = cat_by_norm.get(norm(cat))
    if not canon_cat:
        fails.append(f"[metadata].category '{cat}' is not a taxonomy category "
                     f"(see .dynamo/diversity-taxonomy.toml)")
    else:
        # subcategory (non-blocking — additional subcategories are allowed)
        sub = meta.get("subcategory", "")
        sub_norms = {norm(s) for s in cats[canon_cat]}
        if sub and norm(sub) not in sub_norms:
            warns.append(f"[metadata].subcategory '{sub}' is not a listed subcategory of "
                         f"'{canon_cat}' (allowed as a custom addition, but double-check the fit)")

    # task_objective (closed set, list)
    objs = meta.get("task_objective", [])
    if not isinstance(objs, list) or not objs:
        fails.append("[metadata].task_objective must be a non-empty list")
    else:
        bad = [o for o in objs if norm(o) not in obj_ok]
        if bad:
            fails.append(f"[metadata].task_objective has invalid value(s): {bad}")

    # artifact_type (closed set, list)
    arts = meta.get("artifact_type", [])
    if not isinstance(arts, list) or not arts:
        fails.append("[metadata].artifact_type must be a non-empty list")
    else:
        bad = [a for a in arts if norm(a) not in art_ok]
        if bad:
            fails.append(f"[metadata].artifact_type has invalid value(s): {bad}")

    for w in warns:
        print(f"Warning {task_path}: {w}")
    for f in fails:
        print(f"FAIL {task_path}: {f}")
    if fails:
        return 1
    print(f"OK {task_path}: diversity labels valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
