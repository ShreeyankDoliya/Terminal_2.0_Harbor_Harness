"""Instrument registry.

Every instrument declares its identity, category, evidence class, required
conditions, and the disposition cap that applies when it cannot run. The
registry is the single place the gate consults to decide what must run, so an
instrument that is absent or blocked cannot be quietly skipped: a required
instrument with no live implementation is a coverage gap, and a required
instrument that cannot exercise both halves of its decision is inert.

Bucket D is deterministic harness code and owns every entry here. No entry may
raise a disposition. A clean result is never evidence of correctness and never
evidence of difficulty; it only fails to lower.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Disposition caps, ordered from most to least severe.
BLOCK = "BLOCK"
HOLD = "HOLD"
SHIP = "SHIP"
SEVERITY = {BLOCK: 2, HOLD: 1, SHIP: 0}

# Result statuses an instrument may report.
PASS = "pass"           # ran, exercised, found nothing
FINDING = "finding"     # ran, found a defect
GAP = "gap"             # required input absent; refused to run
BLOCKED = "blocked"     # required tool or sandbox unavailable
INERT = "inert"         # ran but cannot fire on a planted positive


@dataclass
class Instrument:
    id: str
    category: str
    summary: str
    evidence_class: str
    requires: tuple[str, ...] = ()
    cap_on_absence: str = HOLD
    critical_capable: bool = False
    both_halves_required: bool = True
    binary: str | None = None


@dataclass
class Result:
    instrument: str
    status: str
    detail: str = ""
    findings: list[dict] = field(default_factory=list)
    evidence: dict = field(default_factory=dict)
    fired_on_positive: bool | None = None
    clean_on_negative: bool | None = None

    @property
    def cap(self) -> str:
        if self.status == INERT:
            return BLOCK
        if self.status in (GAP, BLOCKED):
            return HOLD
        if self.status == FINDING:
            return HOLD
        return SHIP


REGISTRY: tuple[Instrument, ...] = (
    Instrument(
        id="G-DEL-LAYOUT",
        category="delivery",
        summary="Every required bundle path resolves and no artifact sits at an undefined path.",
        evidence_class="deterministic_filesystem",
        critical_capable=True,
    ),
    Instrument(
        id="G-DEL-SCHEMA",
        category="delivery",
        summary="Task manifest validates against the schema version bound at sign-off.",
        evidence_class="deterministic_schema",
        requires=("checker_metadata",),
        critical_capable=True,
    ),
    Instrument(
        id="G-DEL-PIN",
        category="delivery",
        summary="Every container image reference carries an @sha256 digest.",
        evidence_class="deterministic_parse",
        critical_capable=True,
    ),
    Instrument(
        id="G-DEL-REWARD",
        category="delivery",
        summary="The verifier terminates by writing the bound reward contract path.",
        evidence_class="deterministic_parse",
        critical_capable=True,
    ),
    Instrument(
        id="G-LEAK-RERUN",
        category="private_boundary",
        summary="Independent leak-gate re-run: canary derivation, surfacing, and containment.",
        evidence_class="deterministic_recompute",
        requires=("task_artifact_hashes",),
        critical_capable=True,
    ),
    Instrument(
        id="G-CON-RECORD",
        category="contamination",
        summary="Provenance carrier presence, parse, payload hash, and detached signature.",
        evidence_class="deterministic_signature",
        requires=("provenance_manifests",),
        critical_capable=True,
    ),
    Instrument(
        id="G-UPSTREAM-RECON",
        category="domain_integrity",
        summary="Upstream provenance records reconcile against committed bundle bytes.",
        evidence_class="deterministic_recompute",
        requires=("upstream_provenance",),
        critical_capable=True,
    ),
    Instrument(
        id="G-RUB-COMPLETENESS",
        category="rubric",
        summary="Weights file is a bijection with graded functions; rubric items are well formed.",
        evidence_class="deterministic_set",
        critical_capable=True,
    ),
    Instrument(
        id="G-DATASET-SAMPLES",
        category="domain_integrity",
        summary="Every samples/ bundle sits at the same uuid in dataset/ with identical bytes.",
        evidence_class="deterministic_bytes",
        critical_capable=True,
    ),
    Instrument(
        id="G-REWARD-CEILING",
        category="domain_integrity",
        summary="Every positively weighted graded function is reachable in its verifier container.",
        evidence_class="deterministic_static",
        critical_capable=True,
    ),
    Instrument(
        id="G-SECRET-HISTORY",
        category="secret_exposure",
        summary="Full git history secret scan.",
        evidence_class="scanner",
        requires=("tool:gitleaks",),
        binary="gitleaks",
        critical_capable=True,
        both_halves_required=False,
    ),
    # Required by scope but not implementable in this environment. Declared so
    # the gate reports them as gaps rather than omitting them silently.
    Instrument(
        id="G-CON-EXCLUSION",
        category="contamination",
        summary="Repository identity, fork ancestry closure, and base commit against the exclusion root.",
        evidence_class="deterministic_set",
        requires=("root:exclusion_list",),
        critical_capable=True,
    ),
    Instrument(
        id="G-CON-FREEZE",
        category="contamination",
        summary="Task-generating-event timestamp strictly later than every applicable freeze row.",
        evidence_class="deterministic_time",
        requires=("root:freeze_date_table",),
        critical_capable=True,
    ),
    Instrument(
        id="G-CON-NEARDUP",
        category="contamination",
        summary="Containment against the pinned near-duplicate index at the calibrated floor.",
        evidence_class="deterministic_index",
        requires=("root:near_duplicate_index",),
        critical_capable=True,
    ),
    Instrument(
        id="G-CON-STRIP",
        category="contamination",
        summary="Agent-facing closure carries no history, remote, thread, or fix residue.",
        evidence_class="deterministic_filesystem",
        requires=("sandbox",),
        critical_capable=True,
    ),
    Instrument(
        id="G-CON-EMPTY",
        category="contamination",
        summary="Empty submission scores exactly zero against the frozen checker set.",
        evidence_class="dynamic_sandbox",
        requires=("sandbox_pinned",),
        critical_capable=True,
    ),
    Instrument(
        id="G-TRUTH-REGEN",
        category="delivery",
        summary="Committed generator reproduces ground truth byte-identically under two identities.",
        evidence_class="dynamic_sandbox",
        requires=("sandbox_pinned",),
        critical_capable=True,
    ),
    Instrument(
        id="G-REF-OBTAIN",
        category="reference_fidelity",
        summary="Obtain the real upstream artifact at its pinned version.",
        evidence_class="dynamic_sandbox",
        requires=("upstream_pinned_version",),
        critical_capable=True,
    ),
    Instrument(
        id="G-CAL-MONOTONICITY",
        category="calibration",
        summary="Declared hardness tier ordering against signed pilot pass-rate aggregates.",
        evidence_class="deterministic_order",
        requires=("signed_pilot_aggregate",),
        critical_capable=True,
    ),
    Instrument(
        id="G-CAL-REPRODUCIBILITY",
        category="calibration",
        summary="Rebuild and grade each frozen bundle from its pinned digest alone.",
        evidence_class="dynamic_sandbox",
        requires=("sandbox_pinned",),
        critical_capable=True,
    ),
    Instrument(
        id="G-REWARD-PROVENANCE",
        category="reward_integrity",
        summary="Re-derive every reward figure componentwise from raw per-rollout bytes.",
        evidence_class="deterministic_recompute",
        requires=("execution_attestation",),
        critical_capable=True,
    ),
    Instrument(
        id="G-ROLLOUT-INTEGRITY",
        category="reward_integrity",
        summary="Rollout cardinality, dedup, completeness, and Merkle root against the signed root.",
        evidence_class="deterministic_recompute",
        requires=("execution_attestation",),
        critical_capable=True,
    ),
    Instrument(
        id="G-DEP-SCAN",
        category="supply_chain",
        summary="Dependency and container vulnerability scan.",
        evidence_class="scanner",
        requires=("tool:grype", "tool:trivy"),
        binary="grype",
        critical_capable=True,
        both_halves_required=False,
    ),
    Instrument(
        id="G-PY-SAST",
        category="code_execution",
        summary="Static analysis for injection, traversal, deserialization, and unsafe eval.",
        evidence_class="scanner",
        requires=("tool:semgrep", "pinned_ruleset"),
        binary="semgrep",
        critical_capable=True,
        both_halves_required=False,
    ),
)


def by_id(instrument_id: str) -> Instrument | None:
    for entry in REGISTRY:
        if entry.id == instrument_id:
            return entry
    return None


def worst_cap(caps) -> str:
    worst = SHIP
    for cap in caps:
        if SEVERITY.get(cap, 0) > SEVERITY[worst]:
            worst = cap
    return worst
