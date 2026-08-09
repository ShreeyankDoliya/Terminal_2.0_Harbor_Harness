"""Bucket-D instrument: ingestor.

Births exactly one CFER per isolated lever from a verified signed envelope, and
appends it to the ledger. Reconciliation never mutates a CFER; a superseding
measurement arrives as a new envelope carrying a supersession pointer.

An engram.reaudit/v1 envelope updates screening standing only and never births a
CFER, because a re-audit measures contamination rather than difficulty.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import canon
import verifier

REQUIRED_CFER_FIELDS = (
    "cfer_id",
    "signer_identity",
    "signer_role",
    "solver_registry_digest",
    "task_hash",
    "checker_hash",
    "transcript_hash",
    "environment_hash",
    "pilot_outcome",
    "statistical_rule",
    "binomial_upper_bound",
    "model_cohort",
    "measured_date",
    "validity_interval",
    "disposition",
)

RETRACTION_STANDING = ("retained", "withdrawn", "retracted")


@dataclass
class Ingest:
    born: list = field(default_factory=list)
    standing: list = field(default_factory=list)
    rejected: list = field(default_factory=list)
    broken: bool = False


def _reject(out: Ingest, reason: str, breaks: bool = False):
    out.rejected.append(reason)
    if breaks:
        out.broken = True
    return out


def ingest(envelope: dict, roots: dict | None = None, out: Ingest | None = None) -> Ingest:
    """Admit one envelope. Never raises; fails closed into the result."""
    out = out or Ingest()
    res = verifier.verify(envelope, roots)
    if not res.verified:
        # An envelope the verifier cannot name is not merely unadmitted; the
        # ingestor cannot fail closed on what it cannot read.
        return _reject(out, f"signature refused: {res.reason}", breaks=True)

    pred = (res.payload or {}).get("predicate") or {}

    if res.predicate_type == "engram.reaudit/v1":
        standing = pred.get("retraction_standing")
        if standing not in RETRACTION_STANDING:
            return _reject(out, f"unrecognized retraction_standing {standing!r}", breaks=True)
        out.standing.append(
            {
                "task_hash": pred.get("task_hash"),
                "retraction_standing": standing,
                "screening_measured_at": pred.get("screening_measured_at"),
                "screening_expires_at": pred.get("screening_expires_at"),
                "envelope_digest": res.envelope_digest,
            }
        )
        return out

    missing = [f for f in REQUIRED_CFER_FIELDS if f not in pred]
    if missing:
        return _reject(out, f"cfer predicate missing fields: {','.join(missing)}", breaks=True)

    cfer = {k: pred[k] for k in REQUIRED_CFER_FIELDS}
    cfer["lever_id"] = pred.get("lever_id")
    cfer["supersession"] = pred.get("supersession")
    cfer["envelope_digest"] = res.envelope_digest
    cfer["ingested_at"] = pred.get("ingested_at")
    out.born.append(cfer)
    return out


def ingest_all(envelopes: list[dict], roots: dict | None = None) -> Ingest:
    out = Ingest()
    for env in envelopes:
        ingest(env, roots, out)
    return out


def supersessions_from(born: list[dict]) -> list[dict]:
    """Derive the append-only supersession relation from signed envelopes alone.

    A relation row that cannot be rebuilt from the envelopes is a second source
    of truth, and a second source of truth is a split brain.
    """
    rows = []
    for cfer in born:
        sup = cfer.get("supersession")
        if not sup:
            continue
        rows.append(
            {
                "cfer_id": sup.get("cfer_id"),
                "superseding_cfer_id": cfer["cfer_id"],
                "invalid_at": sup.get("invalid_at"),
                "envelope_digest": cfer["envelope_digest"],
            }
        )
    return rows
