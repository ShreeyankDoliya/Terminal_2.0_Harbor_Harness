"""The Firewall: the two computed projections.

FORGE and CRUCIBLE never talk. That separation is a function, not a promise.
Each projection is a pure function of the canonical input closure plus one
declared evaluation instant, and the closure is recorded alongside the output so
any reader can recompute the same view.

Forbidden fields are named, greppable, and absolute. The projector strips them
by name and conformance fails closed if any survives into the wrong view.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import yaml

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
    ledger, supersessions, hardness, canary, roots_versions, evaluation_instant,
    bundles_digest=None
) -> dict:
    """The canonical input closure, recorded so a reader can recompute the view.

    ``bundles_digest`` is present only on CRUCIBLE_VIEW. The dataset survey is a
    projection input, so a reader who cannot recompute its digest cannot
    recompute the view, and the closure would be incomplete without it.
    """
    out = {
        "ledger_digest": canon.digest(ledger),
        "supersessions_digest": canon.digest(supersessions),
        "hardness_digest": canon.digest(hardness),
        "canary_digest": canon.digest(canary),
        "roots_versions": roots_versions,
        "evaluation_instant": evaluation_instant,
    }
    if bundles_digest is not None:
        out["bundles_digest"] = bundles_digest
    return out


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
                  hardness, canary, evaluation_instant, bundles=None) -> dict:
    """The only ledger surface CRUCIBLE may consume.

    The projected hardness contract is forbidden here in full, because an
    auditor holding the author's playbook grades the intent instead of the bytes.

    ``bundles`` is the read-only dataset survey from ``dataset_survey``. The four
    per-bundle fields below are derived from it rather than emitted empty. An
    empty projection is not the same claim as an absent record: CRUCIBLE refuses
    to run a check whose declared input is unprojected, so emitting ``[]`` where
    a carrier exists silently disables the very instruments that would have read
    it. Where a carrier field is genuinely null the null is projected verbatim,
    because the auditor's job includes finding that null.
    """
    bundles = bundles or []
    return {
        "view": "CRUCIBLE_VIEW",
        "closure": closure(ledger, supersessions, hardness, canary,
                           roots_versions, evaluation_instant,
                           bundles_digest=canon.digest(bundles)),
        "task_artifact_hashes": [
            {"bundle_uuid": b["bundle_uuid"],
             "canonical_bundle_hash": b["canonical_bundle_hash"],
             "pinned_image_digest": b["pinned_image_digest"]}
            for b in bundles
        ],
        "upstream_provenance": [
            {"bundle_uuid": b["bundle_uuid"],
             **{k: b["source"].get(k) for k in PROJECTED_SOURCE_FIELDS}}
            for b in bundles
        ],
        "provenance_manifests": [
            {"bundle_uuid": b["bundle_uuid"],
             "carrier_path": b["carrier_path"],
             "carrier_digest": b["carrier_digest"],
             "signature_path": b["signature_path"],
             "signature_present": b["signature_present"],
             "signer_identity": b["signer_identity"],
             "canonical_payload_hash": b["canonical_payload_hash"],
             "schema_version": b["schema_version"],
             "instrument_version": b["instrument_version"],
             "atom_applicability": b["atom_applicability"],
             "atom_results": b["atom_results"],
             "screening_measured_at": b["screening_measured_at"],
             "screening_interval_days": b["screening_interval_days"],
             "screening_expires_at": b["screening_expires_at"],
             "shipped_under_roots": b["shipped_under_roots"]}
            for b in bundles
        ],
        "proof_digests": [c.get("envelope_digest") for c in ledger],
        "screening_roots": (scope.get("policy_roots") or {}).get("screening_roots", {}),
        "checker_metadata": [
            {"bundle_uuid": b["bundle_uuid"],
             "schema_version": b["task_schema_version"],
             "verifier_environment_mode": b["verifier_environment_mode"],
             "declared_artifacts": b["declared_artifacts"],
             "tests_tree_digest": b["tests_tree_digest"],
             "checker_entrypoint": b["checker_entrypoint"],
             "graded_function_count": b["graded_function_count"],
             "negative_weight_function_count": b["negative_weight_function_count"],
             "rubric_item_count": b["rubric_item_count"]}
            for b in bundles
        ],
        "integrity_priorities": list(
            (scope.get("policy_roots") or {}).get("integrity_priorities", []) or []
        ),
    }


# The exact source fields that may cross into CRUCIBLE_VIEW, named rather than
# spread. A carrier that later gains a field does not silently reach the auditor:
# an unlisted field simply does not cross, and adding one is a deliberate edit
# here. Spreading the carrier's own keys would make the firewall depend on what
# FORGE happens to write, which inverts who controls the boundary.
PROJECTED_SOURCE_FIELDS = (
    "source_kind",
    "origin",
    "generator_identity",
    "canonical_repository_identity",
    "fork_ancestry_snapshot",
    "base_commit_sha",
    "task_generating_event_timestamp",
)


def _tree_digest(root) -> str | None:
    """SHA-256 over canonical JSON of sorted [relative path, file digest] pairs."""
    if not root.is_dir():
        return None
    rows = [
        [str(p.relative_to(root)), hashlib.sha256(p.read_bytes()).hexdigest()]
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.name != ".DS_Store"
    ]
    return canon.digest(rows)


def _count_graded(tests_dir):
    """Graded function counts, taken from the weights file rather than the test
    module, because the weights file is the bijection the checker enforces."""
    weights_path = tests_dir / "test_weights.json"
    if not weights_path.is_file():
        return None, None
    try:
        weights = json.loads(weights_path.read_text())
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None, None
    return len(weights), sum(1 for v in weights.values() if float(v) < 0)


def _rubric_item_count(tests_dir):
    """Item count only. Criterion prose and per item weights are forbidden in
    CRUCIBLE_VIEW by name, so nothing but the cardinality crosses."""
    path = tests_dir / "rubric.json"
    if not path.is_file():
        return None
    try:
        items = json.loads(path.read_text())
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return len(items) if isinstance(items, list) else None


def _task_manifest_facts(bundle):
    """Schema version, verifier mode and declared artifacts, read with a minimal
    scanner so the projection does not depend on a TOML parser being installed."""
    path = bundle / "task.toml"
    facts = {"task_schema_version": None, "verifier_environment_mode": None,
             "declared_artifacts": []}
    if not path.is_file():
        return facts
    text = path.read_text(errors="replace")
    version = re.search(r'^\s*schema_version\s*=\s*"([^"]+)"', text, re.M)
    if version:
        facts["task_schema_version"] = version.group(1)
    mode = re.search(r'^\s*environment_mode\s*=\s*"([^"]+)"', text, re.M)
    if mode:
        facts["verifier_environment_mode"] = mode.group(1)
    block = re.search(r"^\s*artifacts\s*=\s*\[(.*?)\]", text, re.M | re.S)
    if block:
        facts["declared_artifacts"] = re.findall(r'"([^"]+)"', block.group(1))
    return facts


def dataset_survey(dataset_dir) -> list[dict]:
    """Read-only survey of every committed bundle under ``dataset/``.

    ENGRAM owns this projection input. Nothing here is judged, repaired or
    defaulted: a field the carrier leaves null is surveyed as null, because
    CRUCIBLE's own reconciliation is what decides whether that null is a defect.
    Returns rows sorted by bundle uuid so the survey digest is stable.
    """
    root = Path(dataset_dir)
    if not root.is_dir():
        return []
    rows = []
    for bundle in sorted(p for p in root.iterdir() if p.is_dir()):
        carrier = bundle / "solution" / "provenance.yaml"
        signature = bundle / "solution" / "provenance.sig"
        record = yaml.safe_load(carrier.read_text()) if carrier.is_file() else None
        record = record if isinstance(record, dict) else {}
        binding = record.get("binding_block") or {}
        envelope = binding.get("binding_envelope") or {}
        tests_dir = bundle / "tests"
        graded, negative = _count_graded(tests_dir)
        rows.append({
            "bundle_uuid": bundle.name,
            "bundle_tree_digest": _tree_digest(bundle),
            "carrier_path": str(carrier.relative_to(root.parent)),
            "carrier_present": carrier.is_file(),
            "carrier_digest": (
                hashlib.sha256(carrier.read_bytes()).hexdigest()
                if carrier.is_file() else None
            ),
            "signature_path": str(signature.relative_to(root.parent)),
            "signature_present": signature.is_file(),
            "signer_identity": envelope.get("signer_identity"),
            "canonical_payload_hash": envelope.get("canonical_payload_hash"),
            "canonical_bundle_hash": binding.get("canonical_bundle_hash"),
            "pinned_image_digest": binding.get("pinned_image_digest"),
            "schema_version": record.get("schema_version"),
            "instrument_version": record.get("instrument_version"),
            "atom_applicability": record.get("atom_applicability") or {},
            "atom_results": record.get("atom_results") or {},
            "screening_measured_at": record.get("screening_measured_at"),
            "screening_interval_days": record.get("screening_interval_days"),
            "screening_expires_at": record.get("screening_expires_at"),
            "shipped_under_roots": record.get("screening_roots") or {},
            "source": record.get("source") or {},
            "tests_tree_digest": _tree_digest(tests_dir),
            "checker_entrypoint": (
                "tests/test.sh" if (tests_dir / "test.sh").is_file() else None
            ),
            "graded_function_count": graded,
            "negative_weight_function_count": negative,
            "rubric_item_count": _rubric_item_count(tests_dir),
            **_task_manifest_facts(bundle),
        })
    return rows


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
