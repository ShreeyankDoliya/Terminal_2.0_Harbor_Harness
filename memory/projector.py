"""The Firewall: the two computed projections.

FORGE and CRUCIBLE never talk. That separation is a function, not a promise.
Each projection is a pure function of the canonical input closure plus one
declared evaluation instant, and the closure is recorded alongside the output so
any reader can recompute the same view.

Forbidden fields are named, greppable, and absolute. The projector strips them
by name and conformance fails closed if any survives into the wrong view.
"""

from __future__ import annotations

import canon

# Named forbidden fields. These lists are the contract surface: a field named
# here must never appear in that view, and the audit below proves it.
FORBIDDEN_IN_FORGE = (
    "auditor_pass_criteria", "gate_thresholds", "finding_text", "exploit_reasoning",
    "severity_rationale", "scanner_soundness", "canary_bytes", "cohort_pass_rates",
    "tier_inversion_detail", "reproducibility_detail", "parser_identity",
    "perturbation_outcome", "replay_reconciliation", "rubric_residue",
    "compiled_weight_share", "invalid_at_reason", "superseding_anchor",
    "trajectories", "audit_research", "screening_outcome", "neighbour_identity",
    "similarity_score", "matched_span", "strip_hit_path", "empty_submission_log",
    "fixture_outcome", "auditor_reasoning",
)

FORBIDDEN_IN_CRUCIBLE = (
    "difficulty_claim", "intended_solution", "golden_trajectory", "ground_truth_bytes",
    "oracle_solution_bytes", "rubric_criterion_prose", "rubric_judgment_text",
    "rubric_item_weights", "drift_schedule", "checker_fixtures", "pilot_keys",
    "canary_bytes", "self_attested_probability", "hardness_contract", "hardness_rows",
    "frontier_defeat_target", "archetype_eligibility", "tier_thresholds",
    "seed_research", "trajectories", "forge_self_scan", "candidate_repositories",
    "source_selection_ranking", "authoring_rationale",
)

COARSENED = ("lever:saturated", "checker:broken", "task:blocked")


def closure(
    ledger, supersessions, hardness, canary, roots_versions, evaluation_instant
) -> dict:
    """The canonical input closure, recorded so a reader can recompute the view."""
    return {
        "ledger_digest": canon.digest(ledger),
        "supersessions_digest": canon.digest(supersessions),
        "hardness_digest": canon.digest(hardness),
        "canary_digest": canon.digest(canary),
        "roots_versions": roots_versions,
        "evaluation_instant": evaluation_instant,
    }


def forge_view(state_vector, hardness, scope, roots_versions, ledger,
               supersessions, canary, evaluation_instant) -> dict:
    """The only ledger surface FORGE may consume."""
    levers = []
    for lever_id, entry in sorted(state_vector.items()):
        row = _hardness_row(hardness, lever_id)
        levers.append({
            "lever_id": lever_id,
            "category": (row or {}).get("category"),
            "state": entry["state"],
        })

    rows = []
    for r in (hardness or {}).get("levers", []):
        if r.get("state") == "SUPERSEDED":
            # A superseded row crosses as identifier and state alone, never with
            # the superseding evidence behind it.
            rows.append({"id": r["id"], "state": "SUPERSEDED"})
            continue
        rows.append({
            "id": r["id"], "category": r["category"], "axis": r["axis"],
            "mechanism": r["mechanism"], "grading_mode": r["grading_mode"],
            "orthogonality_group": r["orthogonality_group"],
            "confidence": r["confidence"], "anchor_arxiv": r.get("anchor_arxiv"),
            "state": r["state"],
        })

    return {
        "view": "FORGE_VIEW",
        "closure": closure(ledger, supersessions, hardness, canary,
                           roots_versions, evaluation_instant),
        "levers": levers,
        "frontier_defeat_floor": (scope.get("frontier_defeat_floor") or {}).get("value"),
        "difficulty_freshness_horizon_days": (scope.get("horizons") or {}).get(
            "difficulty_freshness_days"),
        "signed_pilot_failure_aggregates": {"count": 0, "bounds": []},
        "escalations": [],
        "screening_roots": (scope.get("policy_roots") or {}).get("screening_roots", {}),
        "hardness_contract": {
            "rows": rows,
            "tier_thresholds": scope.get("bands"),
            # FORGE classifies exactly one archetype and may never invent an
            # unprojected one, so the eligibility map crosses in full.
            "archetype_eligibility": (hardness or {}).get("archetypes", []),
            "frontier_defeat_targets": (hardness or {}).get("frontier_defeat_targets", {}),
            "composition": (hardness or {}).get("composition", {}),
        },
        "public_lineage_ids": [],
    }


def crucible_view(scope, roots_versions, ledger, supersessions,
                  hardness, canary, evaluation_instant) -> dict:
    """The only ledger surface CRUCIBLE may consume.

    The projected hardness contract is forbidden here in full, because an
    auditor holding the author's playbook grades the intent instead of the bytes.
    """
    return {
        "view": "CRUCIBLE_VIEW",
        "closure": closure(ledger, supersessions, hardness, canary,
                           roots_versions, evaluation_instant),
        "task_artifact_hashes": [],
        "upstream_provenance": [],
        "provenance_manifests": [],
        "proof_digests": [c.get("envelope_digest") for c in ledger],
        "screening_roots": (scope.get("policy_roots") or {}).get("screening_roots", {}),
        "checker_metadata": [],
        "integrity_priorities": [],
    }


def _hardness_row(hardness, lever_id):
    for r in (hardness or {}).get("levers", []):
        if r["id"] == lever_id:
            return r
    return None


def audit(view: dict, forbidden: tuple[str, ...]) -> list[str]:
    """Prove no forbidden field survives. Returns violations; empty means clean."""
    found, blob = [], canon.canonical(view).decode()
    for name in forbidden:
        if f'"{name}"' in blob:
            found.append(f"forbidden field {name!r} survived into {view.get('view')}")
    return found
