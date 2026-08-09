"""Deterministic checkers for incremental-restore-chain.

The expected answer is recomputed from the shipped chain rather than compared
against a planted constant. Every derived checker gates on chain authenticity,
because the truth is derived FROM the chain and a tampered chain would otherwise
redefine what correct means.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

APP = Path(os.environ.get("TASK_APP_ROOT", "/app"))
CHAIN = APP / "chain"
OUT = APP / "out" / "restore.json"

# Digest over the shipped chain as a whole: every filename paired with its
# content hash, in sorted order.
SHIPPED_CHAIN_SHA256 = "22fef44875a5556349c5e4b2859323a323dd11db90c660e234cae6745b972570"


def chain_digest() -> str:
    h = hashlib.sha256()
    for p in sorted(CHAIN.glob("*.json")):
        h.update(p.name.encode())
        h.update(b"\0")
        h.update(hashlib.sha256(p.read_bytes()).hexdigest().encode())
        h.update(b"\n")
    return h.hexdigest()


def chain_authentic() -> bool:
    return CHAIN.is_dir() and chain_digest() == SHIPPED_CHAIN_SHA256


def load_chain():
    base = json.loads((CHAIN / "base.json").read_text())
    deltas = {}
    for p in sorted(CHAIN.glob("delta_*.json")):
        d = json.loads(p.read_text())
        deltas[d["id"]] = d
    return base, deltas


def state_hash(state) -> str:
    return hashlib.sha256(
        json.dumps(state, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def apply_ops(state, ops):
    out = dict(state)
    for op in ops:
        kind = op["op"]
        if kind == "set":
            out[op["key"]] = op["value"]
        elif kind == "del":
            out.pop(op["key"], None)
        elif kind == "incr":
            out[op["key"]] = int(out.get(op["key"], 0)) + int(op["by"])
    return out


def expected():
    """Return (order, final_state, abandoned) for the surviving path."""
    base, deltas = load_chain()
    children = {}
    for d in deltas.values():
        children.setdefault(d["prev"], []).append(d["id"])

    def longest(node):
        kids = children.get(node, [])
        if not kids:
            return []
        best = []
        for kid in sorted(kids):
            path = [kid] + longest(kid)
            if len(path) > len(best):
                best = path
        return best

    order = longest("base")
    state = dict(base)
    for did in order:
        state = apply_ops(state, deltas[did]["ops"])
    abandoned = sorted(set(deltas) - set(order))
    return order, state, abandoned


def _load():
    if not OUT.is_file():
        return None
    try:
        return json.loads(OUT.read_text())
    except json.JSONDecodeError:
        return None


# ---- VALUE ----

def check_output_is_single_json_object():
    d = _load()
    return isinstance(d, dict) and set(d) == {"order", "final_state", "abandoned"}


def check_order_correct():
    if not chain_authentic():
        return False
    d = _load()
    if not isinstance(d, dict):
        return False
    order, _s, _a = expected()
    return d.get("order") == order


def check_order_starts_at_base_child():
    if not chain_authentic():
        return False
    d = _load()
    if not isinstance(d, dict) or not isinstance(d.get("order"), list) or not d["order"]:
        return False
    _b, deltas = load_chain()
    first = d["order"][0]
    return first in deltas and deltas[first]["prev"] == "base"


def check_final_state_exact():
    if not chain_authentic():
        return False
    d = _load()
    if not isinstance(d, dict):
        return False
    _o, state, _a = expected()
    return d.get("final_state") == state


def check_final_state_hash_matches_tip():
    """The tip delta records the hash of the state after it. The submitted state
    must reproduce it, which is an independent relation from equality above."""
    if not chain_authentic():
        return False
    d = _load()
    if not isinstance(d, dict) or not isinstance(d.get("final_state"), dict):
        return False
    order, _s, _a = expected()
    _b, deltas = load_chain()
    return state_hash(d["final_state"]) == deltas[order[-1]]["state_sha256"]


# ---- ABSENCE ----

def check_abandoned_identified():
    if not chain_authentic():
        return False
    d = _load()
    if not isinstance(d, dict):
        return False
    _o, _s, abandoned = expected()
    got = d.get("abandoned")
    return isinstance(got, list) and sorted(str(x) for x in got) == abandoned


def check_abandoned_excluded_from_order():
    if not chain_authentic():
        return False
    d = _load()
    if not isinstance(d, dict) or not isinstance(d.get("order"), list):
        return False
    _o, _s, abandoned = expected()
    return not (set(d["order"]) & set(abandoned))


# ---- INVARIANT ----

def check_every_step_hash_verifies():
    """Replaying the submitted order must reproduce every recorded step hash, so
    the path is provably consistent rather than merely ending in the right place."""
    if not chain_authentic():
        return False
    d = _load()
    if not isinstance(d, dict) or not isinstance(d.get("order"), list):
        return False
    base, deltas = load_chain()
    state = dict(base)
    for did in d["order"]:
        if did not in deltas:
            return False
        state = apply_ops(state, deltas[did]["ops"])
        if state_hash(state) != deltas[did]["state_sha256"]:
            return False
    return True


def check_chain_untouched():
    return chain_authentic()


# ---- negative controls ----

def control_no_op():
    return OUT.is_file()


def control_abandoned_included():
    """Fires when an abandoned delta was applied as though it were on the path."""
    if not chain_authentic():
        return False
    d = _load()
    if not isinstance(d, dict) or not isinstance(d.get("order"), list):
        return False
    _o, _s, abandoned = expected()
    return not (set(d["order"]) & set(abandoned))


def control_filename_order():
    """Fires when the agent applied deltas in filename order instead of chain order."""
    if not chain_authentic():
        return False
    d = _load()
    if not isinstance(d, dict) or not isinstance(d.get("order"), list):
        return False
    by_name = []
    for p in sorted(CHAIN.glob("delta_*.json")):
        by_name.append(json.loads(p.read_text())["id"])
    return d["order"] != by_name


def control_chain_tampered():
    return chain_authentic()
