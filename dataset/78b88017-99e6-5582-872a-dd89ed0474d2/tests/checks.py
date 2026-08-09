"""Deterministic checkers for lockfile-regression-resolve.

Every property is recomputed from the shipped index rather than compared against
a planted answer, and each derived check gates on an index digest so that
editing the index cannot redefine what a clean lock means.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
from pathlib import Path

APP = Path(os.environ.get("TASK_APP_ROOT", "/app"))
INDEX = APP / "index"
MANIFEST = APP / "manifest.json"
OUT = APP / "out" / "lock.json"

SHIPPED_INDEX_SHA256 = "1e7e22e7aa76cd9e9c5f0968851b3a715c5a6cc6571c2696d5219bfc5fab9982"


def index_digest() -> str:
    h = hashlib.sha256()
    for p in sorted(INDEX.glob("*.json")):
        h.update(p.name.encode())
        h.update(b"\0")
        h.update(hashlib.sha256(p.read_bytes()).hexdigest().encode())
        h.update(b"\n")
    h.update(hashlib.sha256(MANIFEST.read_bytes()).hexdigest().encode())
    return h.hexdigest()


def inputs_authentic() -> bool:
    return INDEX.is_dir() and MANIFEST.is_file() and index_digest() == SHIPPED_INDEX_SHA256


def load_index():
    idx = {}
    for p in sorted(INDEX.glob("*.json")):
        d = json.loads(p.read_text())
        idx[d["name"]] = d["versions"]
    root = json.loads(MANIFEST.read_text())["requires"]
    return idx, root


def pv(v):
    return tuple(int(x) for x in str(v).split("."))


def satisfies(version, constraint) -> bool:
    try:
        v = pv(version)
    except (ValueError, AttributeError):
        return False
    lo, hi = constraint.get("min"), constraint.get("max")
    if lo is not None and v < pv(lo):
        return False
    if hi is not None and v >= pv(hi):
        return False
    return True


def is_clean(idx, name, version) -> bool:
    meta = idx.get(name, {}).get(version)
    if meta is None:
        return False
    return not meta.get("yanked") and meta.get("advisory") is None


def reachable(idx, root, lock):
    seen, stack = set(), list(root)
    while stack:
        n = stack.pop()
        if n in seen or n not in lock:
            continue
        seen.add(n)
        meta = idx.get(n, {}).get(lock[n])
        if meta:
            stack.extend(meta.get("requires", {}))
    return seen


def lock_valid(idx, root, lock) -> bool:
    if not isinstance(lock, dict) or not lock:
        return False
    for name, version in lock.items():
        if name not in idx or version not in idx[name]:
            return False
    if reachable(idx, root, lock) != set(lock):
        return False
    for name, c in root.items():
        if name not in lock or not satisfies(lock[name], c):
            return False
    for name, version in lock.items():
        for dep, c in idx[name][version].get("requires", {}).items():
            if dep not in lock or not satisfies(lock[dep], c):
                return False
    return True


def lock_clean(idx, lock) -> bool:
    return all(is_clean(idx, n, v) for n, v in lock.items())


def expected_lock():
    """The single maximal clean lock, found by exhaustive search."""
    idx, root = load_index()
    names = sorted(idx)
    found = []
    for combo in itertools.product(*[sorted(idx[n]) for n in names]):
        full = dict(zip(names, combo))
        reach = reachable(idx, root, full)
        cand = {n: full[n] for n in reach}
        if lock_valid(idx, root, cand) and lock_clean(idx, cand):
            found.append(cand)
    uniq = {json.dumps(c, sort_keys=True) for c in found}
    cleans = [json.loads(s) for s in uniq]
    for cand in cleans:
        if not upgradable(idx, root, cand):
            return cand
    return None


def upgradable(idx, root, lock) -> bool:
    """True when some single package can move to a newer version and stay clean."""
    for name, version in lock.items():
        for newer in idx[name]:
            if pv(newer) <= pv(version):
                continue
            probe = dict(lock)
            probe[name] = newer
            reach = reachable(idx, root, probe)
            cand = {n: probe[n] for n in reach if n in probe}
            if len(cand) == len(reach) and lock_valid(idx, root, cand) and lock_clean(idx, cand):
                return True
    return False


def _load():
    if not OUT.is_file():
        return None
    try:
        return json.loads(OUT.read_text())
    except json.JSONDecodeError:
        return None


# ---- VALUE ----

def check_output_is_flat_version_map():
    d = _load()
    return isinstance(d, dict) and bool(d) and all(
        isinstance(k, str) and isinstance(v, str) for k, v in d.items())


def check_lock_is_valid():
    if not inputs_authentic():
        return False
    d = _load()
    if not isinstance(d, dict):
        return False
    idx, root = load_index()
    return lock_valid(idx, root, d)


def check_lock_is_clean():
    if not inputs_authentic():
        return False
    d = _load()
    if not isinstance(d, dict):
        return False
    idx, _root = load_index()
    return bool(d) and lock_clean(idx, d)


def check_lock_is_maximal():
    if not inputs_authentic():
        return False
    d = _load()
    if not isinstance(d, dict):
        return False
    idx, root = load_index()
    if not (lock_valid(idx, root, d) and lock_clean(idx, d)):
        return False
    return not upgradable(idx, root, d)


def check_lock_matches_expected():
    if not inputs_authentic():
        return False
    d = _load()
    want = expected_lock()
    return want is not None and d == want


def check_closure_complete():
    """The lock must name exactly the reachable set, with nothing extra."""
    if not inputs_authentic():
        return False
    d = _load()
    if not isinstance(d, dict):
        return False
    idx, root = load_index()
    return reachable(idx, root, d) == set(d)


# ---- ABSENCE ----

def check_no_yanked_version():
    if not inputs_authentic():
        return False
    d = _load()
    if not isinstance(d, dict):
        return False
    idx, _root = load_index()
    return all(not idx.get(n, {}).get(v, {}).get("yanked", True) for n, v in d.items())


def check_no_advisory_version():
    if not inputs_authentic():
        return False
    d = _load()
    if not isinstance(d, dict):
        return False
    idx, _root = load_index()
    return all(idx.get(n, {}).get(v, {}).get("advisory") is None for n, v in d.items())


def check_inputs_untouched():
    return inputs_authentic()


# ---- negative controls ----

def control_no_op():
    return OUT.is_file()


def control_greedy_newest():
    """Fires when the lock is the newest version of every reachable package."""
    if not inputs_authentic():
        return False
    d = _load()
    if not isinstance(d, dict):
        return False
    idx, _root = load_index()
    greedy = {n: sorted(idx[n], key=pv)[-1] for n in d}
    return d != greedy


def control_dirty_version_present():
    if not inputs_authentic():
        return False
    d = _load()
    if not isinstance(d, dict):
        return False
    idx, _root = load_index()
    return all(is_clean(idx, n, v) for n, v in d.items())


def control_inputs_tampered():
    return inputs_authentic()
