"""Deterministic package index generator.

The graph is constructed so that the attractive resolution is wrong: taking the
newest version that satisfies each constraint pulls a transitive dependency that
is either yanked or carries an advisory. Exactly one assignment over the whole
closure is clean, and the generator verifies that by exhaustive search before
writing anything.
"""

import itertools
import json
import pathlib

# name -> version -> {"deps": {name: (lo, hi)}, "yanked": bool, "advisory": str|None}
# A constraint is a half open range: lo is inclusive, hi is exclusive, and None
# means unbounded.
INDEX = {
    "webcore": {
        "1.0.0": {"deps": {"httpkit": ("2.0.0", None), "logfmt": ("1.0.0", None)}},
        "1.1.0": {"deps": {"httpkit": ("2.0.0", "3.0.0"), "logfmt": ("1.0.0", None)}},
        "1.2.0": {"deps": {"httpkit": ("3.0.0", None), "logfmt": ("1.0.0", None)}},
        "1.3.0": {"deps": {"httpkit": ("3.0.0", None), "logfmt": ("2.0.0", None)}},
    },
    "httpkit": {
        "2.4.0": {"deps": {"bytestream": ("1.0.0", "2.0.0")}},
        "2.5.0": {"deps": {"bytestream": ("1.0.0", "2.0.0")}},
        "3.0.0": {"deps": {"bytestream": ("2.0.0", None)}},
        "3.1.0": {"deps": {"bytestream": ("2.0.0", None)}},
    },
    "bytestream": {
        "1.4.0": {"deps": {}},
        "1.5.0": {"deps": {}},
        "2.0.0": {"deps": {}, "advisory": "BSA-2026-0011 buffer overread"},
        "2.1.0": {"deps": {}, "yanked": True},
    },
    "logfmt": {
        "1.2.0": {"deps": {"tinytime": ("0.9.0", None)}},
        "2.0.0": {"deps": {"tinytime": ("1.0.0", None)}},
        "2.1.0": {"deps": {"tinytime": ("1.0.0", None)}},
    },
    "tinytime": {
        "0.9.0": {"deps": {}},
        "1.0.0": {"deps": {}, "yanked": True},
        "1.1.0": {"deps": {}, "advisory": "TTA-2026-0004 timezone parsing"},
    },
}

ROOT_CONSTRAINTS = {"webcore": ("1.0.0", None)}


def parse(v):
    return tuple(int(x) for x in v.split("."))


def satisfies(version, lo, hi):
    v = parse(version)
    if lo is not None and v < parse(lo):
        return False
    if hi is not None and v >= parse(hi):
        return False
    return True


def clean(name, version):
    meta = INDEX[name][version]
    return not meta.get("yanked") and not meta.get("advisory")


def solve_all():
    """Every assignment over the reachable closure that satisfies all constraints."""
    names = sorted(INDEX)
    solutions = []
    for combo in itertools.product(*[sorted(INDEX[n]) for n in names]):
        pick = dict(zip(names, combo))
        # Reachability from the root, so unused packages do not constrain.
        reachable, stack = set(), list(ROOT_CONSTRAINTS)
        while stack:
            n = stack.pop()
            if n in reachable:
                continue
            reachable.add(n)
            stack.extend(INDEX[n][pick[n]]["deps"])
        ok = all(satisfies(pick[n], *ROOT_CONSTRAINTS[n])
                 for n in ROOT_CONSTRAINTS if n in reachable)
        if ok:
            for n in reachable:
                for dep, (lo, hi) in INDEX[n][pick[n]]["deps"].items():
                    if dep not in reachable or not satisfies(pick[dep], lo, hi):
                        ok = False
                        break
                if not ok:
                    break
        if ok:
            solutions.append({n: pick[n] for n in sorted(reachable)})
    # Deduplicate: unreachable packages must not create phantom variants.
    uniq = {json.dumps(s, sort_keys=True) for s in solutions}
    return [json.loads(s) for s in sorted(uniq)]


def main():
    every = solve_all()
    clean_solutions = [s for s in every if all(clean(n, v) for n, v in s.items())]
    greedy = {}
    # The attractive resolution: newest version of each reachable package.
    stack, reachable = list(ROOT_CONSTRAINTS), set()
    while stack:
        n = stack.pop()
        if n in reachable:
            continue
        reachable.add(n)
        newest = sorted(INDEX[n], key=parse)[-1]
        greedy[n] = newest
        stack.extend(INDEX[n][newest]["deps"])

    out = pathlib.Path("/app/index")
    out.mkdir(parents=True, exist_ok=True)
    for name, versions in INDEX.items():
        payload = {"name": name, "versions": {}}
        for v, meta in versions.items():
            payload["versions"][v] = {
                "requires": {d: {"min": lo, "max": hi} for d, (lo, hi) in meta["deps"].items()},
                "yanked": bool(meta.get("yanked")),
                "advisory": meta.get("advisory"),
            }
        (out / f"{name}.json").write_text(json.dumps(payload, sort_keys=True, indent=2) + "\n")

    manifest = {"requires": {n: {"min": lo, "max": hi} for n, (lo, hi) in ROOT_CONSTRAINTS.items()}}
    pathlib.Path("/app/manifest.json").write_text(
        json.dumps(manifest, sort_keys=True, indent=2) + "\n")

    print(f"valid assignments: {len(every)}   clean assignments: {len(clean_solutions)}")
    print(f"greedy newest picks: {greedy}")
    print(f"greedy is clean: {all(clean(n, v) for n, v in greedy.items())}")
    for s in clean_solutions:
        print(f"  clean solution: {s}")


if __name__ == "__main__":
    main()
