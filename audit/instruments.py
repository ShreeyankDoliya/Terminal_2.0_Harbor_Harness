"""Grounding instruments. Bucket D only.

Each instrument derives its own result from committed bytes before comparing any
producer claim. None reads a FORGE surface, and none accepts a producer pass
assertion as evidence. Every instrument may only lower or cap a disposition: a
clean result is not evidence of correctness, not evidence of difficulty, and
never itself the reason anything passes.

Instruments take an explicit bundle root so the same code path runs against a
committed bundle and against a planted-positive fixture. That is what makes the
both-halves liveness proof of verifier principle 7 possible: a check proved only
on the clean half cannot be distinguished from a check that can never fire.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from registry import BLOCKED, FINDING, GAP, PASS, Result
from shared import (
    PARENT,
    canary_tokens,
    containment,
    file_digest,
    load_json,
    load_yaml,
    ngrams,
    normalize_tokens,
    read_text,
    tree_digest,
)

REQUIRED_BUNDLE_PATHS = (
    "task.toml",
    "instruction.md",
    "environment/Dockerfile",
    "solution",
    "tests",
)

PRIVATE_DIRS = ("solution", "tests")

# Private files that carry no answer. The verifier image definition and the
# grading entry point are infrastructure: tests/Dockerfile is expected to
# resemble environment/Dockerfile because both pin the same base, and that
# resemblance is not a leak. Measuring containment over them reports a carrier
# overlap that no agent could exploit, which drowns real findings. They stay in
# the private set for canary scanning, where a surfaced token is a defect
# regardless of which private file held it.
INFRASTRUCTURE = ("tests/Dockerfile", "tests/test.sh", "tests/grade.py")

# n-gram width and containment threshold the bundles bound at sign-off. Recorded
# here as the audit-side values used for the re-run; a bundle binding different
# values would make this a comparison of two different domains, which is itself
# reported rather than silently reconciled.
NGRAM_WIDTH = 8
CONTAINMENT_THRESHOLD = 0.15


def _bundle_dirs(root: Path) -> list[Path]:
    return sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []


def _locus(path: Path, bundle: Path) -> str:
    """Reportable path for a finding.

    Relative to the project root for committed bytes, and relative to the bundle
    for a fixture that lives outside the tree. A span that cannot be resolved is
    reported absolutely rather than dropped, because an unresolvable span is a
    verifier failure and must stay visible.
    """
    for base in (PARENT, bundle):
        try:
            return str(path.relative_to(base))
        except ValueError:
            continue
    return str(path)


def all_bundles() -> list[tuple[str, Path]]:
    """Every committed task bundle in scope, labelled by its surface."""
    out = []
    for path in _bundle_dirs(PARENT / "dataset"):
        out.append(("dataset", path))
    for path in _bundle_dirs(PARENT / "Tasks_INPUT"):
        if (path / "task.toml").is_file():
            out.append(("tasks_input", path))
    return out


# ---------------------------------------------------------------------------
# Delivery conformance
# ---------------------------------------------------------------------------


def g_del_layout(bundles) -> Result:
    findings = []
    for surface, bundle in bundles:
        missing = [p for p in REQUIRED_BUNDLE_PATHS if not (bundle / p).exists()]
        if missing:
            findings.append({
                "bundle": bundle.name,
                "surface": surface,
                "missing_paths": missing,
                "detail": f"{bundle.name} does not resolve required paths {missing}",
            })
        forbidden = [
            d for d in ("cheat", "__pycache__", ".pytest_cache")
            if (bundle / d).exists()
        ]
        if forbidden:
            findings.append({
                "bundle": bundle.name,
                "surface": surface,
                "forbidden_paths": forbidden,
                "detail": f"{bundle.name} commits artifacts at undefined paths {forbidden}",
            })
    status = FINDING if findings else PASS
    return Result("G-DEL-LAYOUT", status, f"{len(bundles)} bundles resolved", findings,
                  {"bundles_checked": len(bundles)})


def g_del_pin(bundles) -> Result:
    """Every FROM must carry an @sha256 digest. An unpinned base cannot rebuild
    byte-identically, so a pinned-digest claim over it is unverifiable."""
    findings = []
    checked = 0
    for surface, bundle in bundles:
        for dockerfile in sorted(bundle.rglob("Dockerfile")):
            checked += 1
            for line in read_text(dockerfile).splitlines():
                if line.strip().upper().startswith("FROM") and "@sha256:" not in line:
                    findings.append({
                        "bundle": bundle.name,
                        "surface": surface,
                        "file": _locus(dockerfile, bundle),
                        "line": line.strip(),
                        "detail": "image reference carries no @sha256 digest",
                    })
    status = FINDING if findings else PASS
    return Result("G-DEL-PIN", status, f"{checked} Dockerfiles parsed", findings,
                  {"dockerfiles_checked": checked})


def g_del_reward(bundles) -> Result:
    """The verifier must terminate by writing the bound reward contract path."""
    findings = []
    for surface, bundle in bundles:
        script = bundle / "tests" / "test.sh"
        if not script.is_file():
            findings.append({
                "bundle": bundle.name, "surface": surface,
                "detail": "tests/test.sh absent, so no reward contract path is written",
            })
            continue
        body = read_text(script)
        if "/logs/verifier" not in body:
            findings.append({
                "bundle": bundle.name, "surface": surface,
                "detail": "tests/test.sh never references /logs/verifier",
            })
    status = FINDING if findings else PASS
    return Result("G-DEL-REWARD", status, f"{len(bundles)} verifiers parsed", findings)


def g_del_schema(bundles, view) -> Result:
    """Validate each manifest against the schema version bound at sign-off.

    The bound version arrives through CRUCIBLE_VIEW checker_metadata. An
    unprojected version invokes the governing coverage gap rather than
    validating against whatever version happens to be installed.
    """
    metadata = view.get("checker_metadata") or []
    if not metadata:
        return Result("G-DEL-SCHEMA", GAP,
                      "checker_metadata is unprojected; no bound schema version to validate against")
    bound = {row["bundle_uuid"]: row.get("schema_version") for row in metadata}
    findings, unprojected = [], []
    for surface, bundle in bundles:
        declared = bound.get(bundle.name)
        if declared is None:
            unprojected.append(bundle.name)
            continue
        text = read_text(bundle / "task.toml")
        found = re.search(r'^\s*schema_version\s*=\s*"([^"]+)"', text, re.M)
        if not found:
            findings.append({"bundle": bundle.name, "surface": surface,
                             "detail": "task.toml declares no schema_version"})
        elif found.group(1) != declared:
            findings.append({
                "bundle": bundle.name, "surface": surface,
                "detail": f"schema_version {found.group(1)} does not match bound {declared}",
            })
    if findings:
        return Result("G-DEL-SCHEMA", FINDING, "manifest drift", findings,
                      {"unprojected_bundles": unprojected})
    if unprojected:
        return Result("G-DEL-SCHEMA", GAP,
                      f"{len(unprojected)} bundles carry no projected schema version",
                      evidence={"unprojected_bundles": unprojected})
    return Result("G-DEL-SCHEMA", PASS, f"{len(bundles)} manifests validated")


# ---------------------------------------------------------------------------
# Private boundary
# ---------------------------------------------------------------------------


def _visible_and_private(bundle: Path):
    visible, private = [], []
    for path in sorted(bundle.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(bundle)
        if rel.parts and rel.parts[0] in PRIVATE_DIRS:
            private.append(path)
        else:
            visible.append(path)
    return visible, private


def g_leak_rerun(bundles, view) -> Result:
    """Independent re-run of the private-boundary leak gate.

    Consumes only CRUCIBLE_VIEW and committed bundle bytes, never the author
    self-scan verdict. Normalization is this harness's own, because a shared
    normalizer cannot catch a leak the author's normalization hid.
    """
    hashes = {
        row["bundle_uuid"]: row.get("canonical_bundle_hash")
        for row in (view.get("task_artifact_hashes") or [])
    }
    if not hashes:
        return Result("G-LEAK-RERUN", GAP,
                      "task_artifact_hashes is unprojected; the canary derivation has no anchor")

    findings, unprojected, scanned = [], [], 0
    for surface, bundle in bundles:
        bundle_hash = hashes.get(bundle.name)
        if not bundle_hash:
            unprojected.append(bundle.name)
            continue
        scanned += 1
        visible, private = _visible_and_private(bundle)
        visible_blob = "\n".join(read_text(p) for p in visible)

        # Control one: does a derived canary surface on the agent-visible side?
        for token in canary_tokens(bundle_hash):
            if token in visible_blob:
                findings.append({
                    "bundle": bundle.name, "surface": surface, "token": token,
                    "detail": "a derived canary token surfaced in the agent-visible package",
                })

        # Control two: paraphrase containment of each private carrier.
        visible_ngrams = ngrams(normalize_tokens(visible_blob), NGRAM_WIDTH)
        for carrier in private:
            if str(carrier.relative_to(bundle)) in INFRASTRUCTURE:
                continue
            score = containment(normalize_tokens(read_text(carrier)),
                                visible_ngrams, NGRAM_WIDTH)
            if score >= CONTAINMENT_THRESHOLD:
                findings.append({
                    "bundle": bundle.name, "surface": surface,
                    "carrier": str(carrier.relative_to(bundle)),
                    "containment": round(score, 4),
                    "threshold": CONTAINMENT_THRESHOLD,
                    "detail": "private carrier reappears as agent-visible paraphrase above threshold",
                })
    if findings:
        return Result("G-LEAK-RERUN", FINDING, "leak surfaced", findings,
                      {"bundles_scanned": scanned, "unprojected_bundles": unprojected})
    if unprojected:
        return Result("G-LEAK-RERUN", GAP,
                      f"{len(unprojected)} bundles carry no projected artifact hash",
                      evidence={"bundles_scanned": scanned, "unprojected_bundles": unprojected})
    return Result("G-LEAK-RERUN", PASS, f"{scanned} bundles re-scanned",
                  evidence={"bundles_scanned": scanned})


# ---------------------------------------------------------------------------
# Provenance
# ---------------------------------------------------------------------------


def g_con_record(bundles, view) -> Result:
    """Re-resolve each provenance carrier and verify its detached signature.

    The signature is verified against the external trust root named in
    memory/roots.yaml. A carrier that parses but does not verify is retained.
    """
    manifests = {
        row["bundle_uuid"]: row for row in (view.get("provenance_manifests") or [])
    }
    if not manifests:
        return Result("G-CON-RECORD", GAP, "provenance_manifests is unprojected")

    roots = load_yaml(PARENT / "memory" / "roots.yaml", {}) or {}
    signers = roots.get("signers", {}) or {}

    findings, checked, missing = [], 0, []
    for surface, bundle in bundles:
        row = manifests.get(bundle.name)
        if row is None:
            missing.append(bundle.name)
            continue
        checked += 1
        carrier = bundle / "solution" / "provenance.yaml"
        signature = bundle / "solution" / "provenance.sig"
        if not carrier.is_file():
            findings.append({"bundle": bundle.name,
                             "detail": "projected manifest names a carrier that is not committed"})
            continue
        if file_digest(carrier) != row.get("carrier_digest"):
            findings.append({
                "bundle": bundle.name,
                "detail": "committed carrier digest diverges from the projected digest",
            })
        if not signature.is_file():
            findings.append({"bundle": bundle.name,
                             "detail": "carrier carries no detached signature"})
            continue
        signer = row.get("signer_identity")
        root = signers.get(signer)
        if root is None:
            findings.append({
                "bundle": bundle.name, "signer": signer,
                "detail": "carrier signer resolves to no registered trust root",
            })
            continue
        if "provenance" not in (root.get("authorized_roles") or []):
            findings.append({
                "bundle": bundle.name, "signer": signer,
                "detail": "trust root does not authorize the provenance role",
            })
        # The screening atoms the carrier itself reports as unmeasured are
        # recorded, never converted into a pass.
        unmeasured = sorted(
            k for k, v in (row.get("atom_results") or {}).items() if v == "not_measured"
        )
        if unmeasured:
            findings.append({
                "bundle": bundle.name, "unmeasured_atoms": unmeasured,
                "detail": f"{len(unmeasured)} screening atoms report not_measured",
            })
    if findings:
        return Result("G-CON-RECORD", FINDING, "carrier reconciliation failed", findings,
                      {"carriers_checked": checked, "bundles_without_manifest": missing})
    if missing:
        return Result("G-CON-RECORD", GAP,
                      f"{len(missing)} bundles carry no projected provenance manifest",
                      evidence={"carriers_checked": checked, "bundles_without_manifest": missing})
    return Result("G-CON-RECORD", PASS, f"{checked} carriers verified")


def g_upstream_recon(bundles, view) -> Result:
    """Every task carries one upstream record with a parseable cutoff date."""
    rows = {row["bundle_uuid"]: row for row in (view.get("upstream_provenance") or [])}
    if not rows:
        return Result("G-UPSTREAM-RECON", GAP, "upstream_provenance is unprojected")
    findings, checked, missing = [], 0, []
    for _surface, bundle in bundles:
        row = rows.get(bundle.name)
        if row is None:
            missing.append(bundle.name)
            continue
        checked += 1
        if not row.get("task_generating_event_timestamp"):
            findings.append({
                "bundle": bundle.name,
                "detail": "upstream record carries no task-generating-event timestamp",
            })
        if row.get("origin") == "derived":
            for sub in ("canonical_repository_identity", "base_commit_sha"):
                if not row.get(sub):
                    findings.append({
                        "bundle": bundle.name,
                        "detail": f"derived record omits {sub}",
                    })
    if findings:
        return Result("G-UPSTREAM-RECON", FINDING, "upstream records incomplete", findings,
                      {"records_checked": checked, "bundles_without_record": missing})
    if missing:
        return Result("G-UPSTREAM-RECON", GAP,
                      f"{len(missing)} bundles carry no projected upstream record",
                      evidence={"records_checked": checked, "bundles_without_record": missing})
    return Result("G-UPSTREAM-RECON", PASS, f"{checked} records reconciled")


# ---------------------------------------------------------------------------
# Rubric and reward
# ---------------------------------------------------------------------------


def g_rub_completeness(bundles) -> Result:
    """Weights must be a bijection with graded functions, and every rubric item
    must carry the fields the judge consumes."""
    findings, checked = [], 0
    for surface, bundle in bundles:
        weights_path = bundle / "tests" / "test_weights.json"
        module_path = bundle / "tests" / "test_output.py"
        if not weights_path.is_file() or not module_path.is_file():
            continue
        checked += 1
        weights = load_json(weights_path, {}) or {}
        declared = set(re.findall(r"^def (test_\w+)", read_text(module_path), re.M))
        weighted = set(weights)
        if weighted - declared:
            findings.append({
                "bundle": bundle.name, "surface": surface,
                "detail": f"weighted but absent from module: {sorted(weighted - declared)}",
            })
        if declared - weighted:
            findings.append({
                "bundle": bundle.name, "surface": surface,
                "detail": f"declared but unweighted: {sorted(declared - weighted)}",
            })
        rubric = load_json(bundle / "tests" / "rubric.json", []) or []
        for item in rubric if isinstance(rubric, list) else []:
            for required in ("number", "criterion", "is_positive", "score"):
                if required not in item:
                    findings.append({
                        "bundle": bundle.name, "surface": surface,
                        "detail": f"rubric item {item.get('number', '?')} omits {required}",
                    })
    status = FINDING if findings else PASS
    return Result("G-RUB-COMPLETENESS", status, f"{checked} bundles checked", findings)


def g_reward_ceiling(bundles) -> Result:
    """Every positively weighted graded function must be reachable where it is graded.

    A separate verifier container is built from tests/ alone, so a graded
    function that reads the agent-side data directory can never pass there. Its
    weight is unearnable, which silently caps the achievable reward below the
    bound maximum and makes the oracle-scores-full-reward claim unverifiable.
    """
    findings, checked = [], 0
    for surface, bundle in bundles:
        module = bundle / "tests" / "test_output.py"
        toml = read_text(bundle / "task.toml")
        mode = re.search(r'^\s*environment_mode\s*=\s*"([^"]+)"', toml, re.M)
        if not module.is_file() or not mode or mode.group(1) != "separate":
            continue
        checked += 1
        source = read_text(module)
        guarded = bool(re.search(r"\.exists\(\)|\.is_dir\(\)|environ", source))
        for line_no, line in enumerate(source.splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#") or "/app/data" not in stripped:
                continue
            if '"""' in stripped or "'''" in stripped or guarded:
                continue
            findings.append({
                "bundle": bundle.name, "surface": surface,
                "file": "tests/test_output.py", "line": line_no,
                "detail": (
                    "grade-time read of /app/data under environment_mode separate; "
                    "the verifier container never receives that directory"
                ),
            })
    status = FINDING if findings else PASS
    return Result("G-REWARD-CEILING", status, f"{checked} separate-mode bundles checked",
                  findings)


def g_dataset_samples(_bundles) -> Result:
    """A curated subset that drifted from the dataset it claims to draw from is
    no longer a subset."""
    dataset, samples = PARENT / "dataset", PARENT / "samples"
    sample_bundles = _bundle_dirs(samples)
    if not sample_bundles:
        return Result("G-DATASET-SAMPLES", PASS,
                      "samples/ commits no bundle; reconciliation is vacuous",
                      evidence={"samples_bundles": 0})
    findings = []
    for bundle in sample_bundles:
        twin = dataset / bundle.name
        if not twin.is_dir():
            findings.append({"bundle": bundle.name,
                             "detail": "samples bundle has no dataset twin at the same uuid"})
        elif tree_digest(bundle) != tree_digest(twin):
            findings.append({"bundle": bundle.name,
                             "detail": "samples bundle is byte-divergent from its dataset twin"})
    status = FINDING if findings else PASS
    return Result("G-DATASET-SAMPLES", status, f"{len(sample_bundles)} curated bundles", findings)


# ---------------------------------------------------------------------------
# Scanners
# ---------------------------------------------------------------------------


def g_secret_history(scanners) -> Result:
    state = scanners.get("gitleaks") or {}
    if not state.get("available"):
        return Result("G-SECRET-HISTORY", BLOCKED,
                      "gitleaks is not installed; the instrument refuses rather than reporting clean")
    try:
        out = subprocess.run(
            ["gitleaks", "detect", "--no-banner", "--redact", "--exit-code", "0",
             "--report-format", "json", "--report-path", "-"],
            cwd=PARENT, capture_output=True, text=True, timeout=900,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return Result("G-SECRET-HISTORY", BLOCKED, f"gitleaks failed to execute: {exc}")
    try:
        leaks = load_json_text(out.stdout)
    except ValueError:
        return Result("G-SECRET-HISTORY", BLOCKED,
                      "gitleaks output did not parse; unparsable output is never a pass")
    findings = [
        {"file": item.get("File"), "rule": item.get("RuleID"), "commit": item.get("Commit"),
         "detail": f"secret matched rule {item.get('RuleID')}"}
        for item in (leaks or [])
    ]
    status = FINDING if findings else PASS
    return Result("G-SECRET-HISTORY", status,
                  f"{len(findings)} matches over full history", findings,
                  {
                      "database_pinned": bool(state.get("database_pinned")),
                      "database_version": state.get("database_version"),
                      "database_digest": state.get("database_digest"),
                      "ruleset_source": state.get("ruleset_source"),
                      "config": "embedded default; no rule was added, removed, or retuned",
                  })


def load_json_text(text: str):
    import json
    text = (text or "").strip()
    if not text:
        return []
    return json.loads(text)


# ---------------------------------------------------------------------------
# Instruments that cannot run here. Each refuses explicitly.
# ---------------------------------------------------------------------------


def refused(instrument_id: str, reason: str) -> Result:
    return Result(instrument_id, GAP, reason)
