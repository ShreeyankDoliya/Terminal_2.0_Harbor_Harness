"""Bucket-D instrument: recovery procedure.

Rebuilds the ledger, the supersession relation, and screening standing from the
signed envelopes alone, then compares the rebuild against what is on disk. State
that recovery cannot reconstruct is not held in memory.

Recovery verifies existing signed tree heads rather than regenerating them,
because it cannot reproduce an external signature without the signer's key and
demanding that reproduction would guarantee failure of the check it is meant to
perform.
"""

from __future__ import annotations

import canon
import checkpointer
import ingestor


def rebuild(envelopes: list[dict], roots: dict, sequence: list[dict]) -> dict:
    """Replay the signed input closure into ledger, supersessions, standing."""
    order = {row["envelope_digest"]: row["position"] for row in sequence}
    ordered = sorted(envelopes, key=lambda e: order.get(canon.digest(e), 1 << 30))
    result = ingestor.ingest_all(ordered, roots)
    return {
        "ledger": result.born,
        "supersessions": ingestor.supersessions_from(result.born),
        "standing": result.standing,
        "rejected": result.rejected,
        "broken": result.broken,
    }


def round_trip(
    envelopes: list[dict],
    roots: dict,
    sequence: list[dict],
    ledger: list[dict],
    supersessions: list[dict],
    standing: list[dict],
    checkpoints: list[dict] | None = None,
) -> list[str]:
    """Return the reasons recovery is not byte-identical. Empty means it is."""
    problems = []
    rebuilt = rebuild(envelopes, roots, sequence)

    if rebuilt["broken"]:
        problems.append("replay refused an envelope the ledger claims to hold")

    for name, got, want in (
        ("ledger", rebuilt["ledger"], ledger),
        ("supersessions", rebuilt["supersessions"], supersessions),
        ("standing", rebuilt["standing"], standing),
    ):
        if canon.digest(got) != canon.digest(want):
            problems.append(f"{name} does not rebuild byte-identically from signed envelopes")

    if checkpoints:
        problems.extend(checkpointer.verify_chain(checkpoints, sequence, supersessions))

    return problems
