"""Bucket-D instrument: checkpointer.

Maintains the authoritative append-only accepted-envelope sequence and a Merkle
checkpoint log over it. Leaves are ordered by ascending sequence position, and
each derived supersession record sits immediately after the envelope leaf that
authorized it, so two readers always derive the same order.

An order two readers can derive differently is not an order.
"""

from __future__ import annotations

import canon

SEQUENCE_FIELDS = {"position", "envelope_digest", "predicate_type"}
ACCEPTED_PREDICATES = ("engram.cfer/v1", "engram.reaudit/v1")


def validate_sequence(sequence: list[dict]) -> list[str]:
    """Return the reasons this sequence is invalid. Empty means valid.

    The schema is closed: an unrecognized or absent field fails closed.
    """
    problems, seen = [], set()
    for i, row in enumerate(sequence, 1):
        extra = set(row) - SEQUENCE_FIELDS
        missing = SEQUENCE_FIELDS - set(row)
        if extra:
            problems.append(f"row {i}: unrecognized fields {sorted(extra)}")
        if missing:
            problems.append(f"row {i}: absent fields {sorted(missing)}")
            continue
        if row["position"] != i:
            problems.append(f"row {i}: position {row['position']} breaks the gapless sequence")
        if row["position"] in seen:
            problems.append(f"row {i}: duplicate position {row['position']}")
        seen.add(row["position"])
        if row["predicate_type"] not in ACCEPTED_PREDICATES:
            problems.append(f"row {i}: unrecognized predicate_type {row['predicate_type']!r}")
    return problems


def leaves(sequence: list[dict], supersessions: list[dict]) -> list[bytes]:
    """Canonical leaf bytes in the one derivable order."""
    by_envelope = {}
    for s in supersessions:
        by_envelope.setdefault(s.get("envelope_digest"), []).append(s)
    out = []
    for row in sorted(sequence, key=lambda r: r["position"]):
        out.append(canon.canonical(row))
        for s in sorted(
            by_envelope.get(row["envelope_digest"], []),
            key=lambda x: (x.get("cfer_id") or ""),
        ):
            out.append(canon.canonical(s))
    return out


def compute_root(sequence: list[dict], supersessions: list[dict]) -> tuple[str, int]:
    ls = leaves(sequence, supersessions)
    return canon.merkle_root(ls), len(ls)


def append_head(
    checkpoints: list[dict],
    sequence: list[dict],
    supersessions: list[dict],
    ingested_at: str,
    signature: str | None = None,
    signer: str | None = None,
) -> dict:
    """Build the next tree head. The signature is supplied externally; ENGRAM
    never self-produces a trusted signature."""
    root, count = compute_root(sequence, supersessions)
    prior = checkpoints[-1]["new_root"] if checkpoints else None
    return {
        "prior_root": prior,
        "new_root": root,
        "leaf_count": count,
        "ingested_at": ingested_at,
        "signature": signature,
        "signer_identity": signer,
    }


def verify_chain(
    checkpoints: list[dict], sequence: list[dict], supersessions: list[dict]
) -> list[str]:
    """Return the reasons the chain is broken. Empty means intact."""
    problems = []
    prior = None
    for i, head in enumerate(checkpoints, 1):
        if head.get("prior_root") != prior:
            problems.append(f"head {i}: prior_root does not chain to the last accepted head")
        prior = head.get("new_root")
    if checkpoints:
        root, count = compute_root(sequence, supersessions)
        last = checkpoints[-1]
        if last.get("new_root") != root:
            problems.append("last head: recomputed Merkle root does not match the recorded root")
        if last.get("leaf_count") != count:
            problems.append("last head: recorded leaf_count does not match the recomputed count")
    return problems
