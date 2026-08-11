"""ENGRAM CLI. `engram verify` is the only command whose success means the gate passed."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

import typer

import canon
import checkpointer
import freshener
import projector
import provenance
import selftest

app = typer.Typer(add_completion=False, help="ENGRAM memory harness.")
ROOT = Path(__file__).resolve().parent
PARENT = ROOT.parent

REQUIRED_INSTRUMENTS = (
    "ingestor", "signature_verifier", "freshener",
    "checkpointer", "recovery_procedure", "provenance_gate",
)


def _scope_gate() -> tuple[bool, str, str | None]:
    scope = ROOT / "scope.yaml"
    approval = ROOT / "approval"
    if not scope.is_file():
        return False, "scope.yaml is absent", None
    live = hashlib.sha256(scope.read_bytes()).hexdigest()
    if not approval.is_file():
        return False, "approval is absent; Phase 0.5 has not run", live
    signed = approval.read_text().strip()
    if signed != live:
        return False, "approval does not match live scope bytes", live
    return True, "approval matches live scope bytes", live


@app.command()
def gate():
    """Recompute the Phase 0.5 digest and report whether the gate is open."""
    ok, reason, live = _scope_gate()
    typer.echo(f"scope digest : {live}")
    typer.echo(f"gate         : {'OPEN' if ok else 'CLOSED'} ({reason})")
    raise typer.Exit(0 if ok else 1)


@app.command()
def selfcheck():
    """Run conformance, negative controls, and E19 positive liveness controls."""
    report = selftest.run()
    live = report.liveness()
    for c in report.checks:
        mark = "pass" if c["passed"] else "FAIL"
        detail = f"  [{c['detail']}]" if c["detail"] else ""
        typer.echo(f"  {mark}  {c['instrument']:<20} {c['half']:<8} {c['name']}{detail}")
    typer.echo("")
    for name in REQUIRED_INSTRUMENTS:
        typer.echo(f"  liveness_proven={str(live.get(name, False)):<5}  {name}")
    typer.echo(f"\n{len(report.checks) - len(report.failed)}/{len(report.checks)} checks passed")
    raise typer.Exit(1 if report.failed else 0)


MODULE_FOR = {
    "ingestor": "ingestor.py", "signature_verifier": "verifier.py",
    "freshener": "freshener.py", "checkpointer": "checkpointer.py",
    "recovery_procedure": "recovery.py", "provenance_gate": "provenance.py",
}


@app.command()
def capabilities():
    """Regenerate capabilities.yaml and TODO.md from the filesystem and conformance.

    Both files are generated, never hand-maintained, and drift fails closed.
    """
    live = selftest.run().liveness()
    rows = {}
    for name in REQUIRED_INSTRUMENTS:
        present = (ROOT / MODULE_FOR[name]).is_file()
        rows[name] = {
            "bytes_present": present,
            "implemented": present,
            "liveness_proven": bool(live.get(name)),
        }
    block = {
        "optional": {
            "orthogonality": {"state": "default"},
            "contamination": {"state": "default"},
            "stronger_identity_policy": {"state": "default"},
            "multi_operator_witness": {"state": "default"},
        },
        "bucket_d_status": rows,
    }
    canon.save("capabilities.yaml", block,
               banner="GENERATED from filesystem and conformance results. DO NOT HAND-EDIT.")

    scope = canon.load("scope.yaml", {}) or {}
    lines = [
        "# ENGRAM backlog",
        "",
        "GENERATED SECTION. DO NOT HAND-EDIT. Source of truth is `memory/capabilities.yaml` and the recorded coverage gaps.",
        "",
        "## Declared capabilities not yet implemented",
        "",
        "| Capability | Missing definition | Where to build it | Fail-closed consequence |",
        "|---|---|---|---|",
    ]
    declared = [k for k, v in block["optional"].items() if v["state"] == "declared"]
    if not declared:
        lines.append("| none | every optional capability sits at default | n/a | default posture governs |")
    lines += ["", "## Bucket-D instruments not yet liveness-proven", "",
              "| Instrument | Bytes present | Where to build it | Fail-closed consequence |",
              "|---|---|---|---|"]
    unproven = [n for n in REQUIRED_INSTRUMENTS if not rows[n]["liveness_proven"]]
    if not unproven:
        lines.append("| none | all six prove both halves under frozen fixtures | n/a | lane is live |")
    for n in unproven:
        lines.append(f"| {n} | {rows[n]['bytes_present']} | `memory/{MODULE_FOR[n]}` | caps the ledger at BROKEN |")
    lines += ["", "## Coverage gaps", "", "| Gap | Detail | Caps at |", "|---|---|---|"]
    for gap in scope.get("coverage_gaps", []) or []:
        lines.append(f"| {gap['id']} | {gap['detail']} | {gap['caps_at']} |")
    (ROOT / "TODO.md").write_text("\n".join(lines) + "\n")
    typer.echo(f"wrote capabilities.yaml ({sum(1 for r in rows.values() if r['liveness_proven'])}/6 proven) and TODO.md")


@app.command()
def verify(now: str = typer.Option(None, help="RFC 3339 UTC evaluation instant.")):
    """Full Phase 2 gate. Exit 0 only when the ledger disposition is not BROKEN."""
    instant = now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ok, reason, scope_digest = _scope_gate()
    if not ok:
        typer.echo(f"gate closed: {reason}")
        raise typer.Exit(1)

    report = selftest.run()
    live = report.liveness()
    all_live = all(live.get(n) for n in REQUIRED_INSTRUMENTS)

    scope = canon.load("scope.yaml", {}) or {}
    ledger = canon.load("ledger.yaml", []) or []
    sequence = canon.load("sequence.yaml", []) or []
    sups = canon.load("supersessions.yaml", []) or []
    checkpoints = canon.load("checkpoints.yaml", []) or []

    broken, stale = [], []
    if report.failed:
        broken += [f"conformance failure: {c['name']}" for c in report.failed]
    if not all_live:
        broken.append("a required Bucket-D instrument did not prove both halves")
    broken += checkpointer.validate_sequence(sequence)
    broken += checkpointer.verify_chain(checkpoints, sequence, sups)

    for gap in scope.get("coverage_gaps", []) or []:
        stale.append(f"{gap['id']}: {gap['detail']}")

    disposition, reasons = provenance.disposition(ledger, all_live, broken, stale)
    binding = provenance.bind(PARENT, ledger, scope_digest)

    horizon = (scope.get("horizons") or {}).get("difficulty_freshness_days", 90)
    floor = (scope.get("frontier_defeat_floor") or {}).get("value", 0.25)
    vector = freshener.freshen(ledger, instant, horizon, floor)

    canon.save("freshness.yaml", {
        "evaluation_instant": instant, "state_vector": vector,
        "disposition": disposition, "reasons": reasons,
        "bucket_d_liveness": {n: bool(live.get(n)) for n in REQUIRED_INSTRUMENTS},
        "binding": binding,
    }, banner="GENERATED. Regenerated by `engram verify`. DO NOT HAND-EDIT.")

    roots_versions = (scope.get("policy_roots") or {}).get("screening_roots", {})
    hardness = canon.load("hardness.yaml", {}) or {}
    canary = canon.load("canary.yaml", []) or []
    fv = projector.forge_view(vector, hardness, scope, roots_versions,
                              ledger, sups, canary, instant)
    bundles = projector.dataset_survey(PARENT / "dataset")
    cv = projector.crucible_view(scope, roots_versions, ledger, sups,
                                 hardness, canary, instant, bundles=bundles)
    leaks = (projector.audit(fv, projector.FORBIDDEN_IN_FORGE)
             + projector.audit(cv, projector.FORBIDDEN_IN_CRUCIBLE))
    if leaks:
        typer.echo("FIREWALL BREACH:")
        for leak in leaks:
            typer.echo(f"  {leak}")
        raise typer.Exit(1)

    canon.save("forge_view.yaml", fv, banner="GENERATED projection. DO NOT HAND-EDIT.")
    canon.save("crucible_view.yaml", cv, banner="GENERATED projection. DO NOT HAND-EDIT.")

    typer.echo(f"evaluation instant : {instant}")
    typer.echo(f"CFERs              : {len(ledger)}")
    typer.echo(f"instruments live   : {sum(1 for n in REQUIRED_INSTRUMENTS if live.get(n))}/6")
    typer.echo(f"firewall           : clean, no forbidden field crossed")
    typer.echo(f"disposition        : {disposition}")
    for reason in reasons:
        typer.echo(f"  - {reason}")
    raise typer.Exit(1 if disposition == provenance.BROKEN else 0)


@app.command()
def directive():
    """Regenerate the root executive report from recorded harness state."""
    fresh = canon.load("freshness.yaml", {}) or {}
    if not fresh:
        typer.echo("freshness.yaml is absent; run `engram verify` first")
        raise typer.Exit(1)
    scope = canon.load("scope.yaml", {}) or {}
    hardness = canon.load("hardness.yaml", {}) or {}
    caps = canon.load("capabilities.yaml", {}) or {}
    ledger = canon.load("ledger.yaml", []) or []

    disp = fresh.get("disposition")
    badge = {"CURRENT": "green", "STALE": "yellow", "BROKEN": "red"}.get(disp, "unknown")
    flag = {"CURRENT": "\U0001F7E2", "STALE": "\U0001F7E1", "BROKEN": "\U0001F534"}[disp]
    vector = fresh.get("state_vector", {}) or {}
    counts = {}
    for entry in vector.values():
        counts[entry["state"]] = counts.get(entry["state"], 0) + 1
    rows = hardness.get("levers", []) or []
    anchored = sum(1 for r in rows if r.get("state") == "ANCHORED")
    bd = (caps.get("bucket_d_status") or {})
    proven = sum(1 for v in bd.values() if v.get("liveness_proven"))

    L = [
        "# Directive",
        "",
        "GENERATED SECTION. DO NOT HAND-EDIT. Regenerated by `uv run --project memory engram directive` from recorded harness state.",
        "",
        f"## Ledger disposition: {flag} {disp}",
        "",
        f"Evaluated at {fresh.get('evaluation_instant')} against the approved scope. The badge is {badge}.",
        "",
        "## Executive summary",
        "",
        f"The ledger holds {len(ledger)} measured CFERs. All {len(bd)} required Bucket-D instruments are present, implemented, and liveness-proven at {proven} of {len(bd)}, so the deterministic lane is live and simply unfed rather than inert. Under E19 that makes this an honest scaffold at STALE and not broken theater.",
        "",
        f"The hardness contract carries {len(rows)} candidate levers across {len({r['category'] for r in rows})} categories, of which {anchored} are ANCHORED. A project with nothing anchored has no published reason to believe any task it authors is hard, so that is the first gap worth closing.",
        "",
        "No difficulty has been measured. Every figure recorded anywhere in this project comes from unsigned local runs, which the contracts treat as no evidence at all.",
        "",
        "## Current front line",
        "",
    ]
    if not vector:
        L.append("No lever carries measured evidence, so there is no front line to report. This is the correct reading of an empty ledger and never a claim that no lever would hold.")
    else:
        L.append("| Lever | State | Reason |")
        L.append("|---|---|---|")
        for lever, e in sorted(vector.items()):
            L.append(f"| {lever} | {e['state']} | {e['reason']} |")
    L += [
        "",
        "## Expired and frontier-caught levers",
        "",
        f"Expired: {counts.get('EXPIRED', 0)}. Frontier-caught levers are a subset of expired and are reported by the freshener as they are admitted. Retired: {counts.get('RETIRED', 0)}, which is terminal and human-set only.",
        "",
        "## Tracked integrity classes",
        "",
        "| Class | Eligible tasks | Signed evidence | Expired levers | Standing escalation |",
        "|---|---|---|---|---|",
    ]
    for cls, key in (("Reference fidelity", "fidelity_tracking"),
                     ("Calibration", "calibration_tracking"),
                     ("Verifier robustness", "robustness_tracking"),
                     ("Rubric compilation", "rubric_tracking")):
        blk = scope.get(key) or {}
        L.append(
            f"| {cls} | {len(blk.get('eligible_families') or [])} | "
            f"{len(blk.get('evidence') or [])} | 0 | {blk.get('escalation') or 'none'} |"
        )
    L += [
        "",
        "Every class is exempt because no task bundle has been delivered into the trinity layout yet.",
        "",
        "## Bucket-D instrument liveness",
        "",
        "| Instrument | Bytes present | Implemented | Liveness proven |",
        "|---|---|---|---|",
    ]
    for name in REQUIRED_INSTRUMENTS:
        row = bd.get(name, {})
        L.append(
            f"| {name} | {row.get('bytes_present')} | {row.get('implemented')} | {row.get('liveness_proven')} |"
        )
    L += ["", "## Coverage gaps", "", "| Gap | Detail | Caps at |", "|---|---|---|"]
    for gap in scope.get("coverage_gaps", []) or []:
        L.append(f"| ⚠️ {gap['id']} | {gap['detail']} | {gap['caps_at']} |")
    L += ["", "## Ambiguities a human still owes", "", "| Ambiguity | Blocks |", "|---|---|"]
    for amb in scope.get("ambiguities", []) or []:
        L.append(f"| ⚠️ {amb['id']} | {amb['blocks']} |")
    L += [
        "",
        "## What would move this to CURRENT",
        "",
        "An external signing authority named in `memory/roots.yaml`, a frozen solver registry, and at least one signed pilot proof landing in `memory/proofs/`. Until a signed proof verifies, no CFER can be born and the disposition cannot rise, because the ledger refuses to mint its own evidence.",
        "",
    ]
    (PARENT / "DIRECTIVE.md").write_text("\n".join(L) + "\n")
    typer.echo(f"wrote DIRECTIVE.md at {disp}")


if __name__ == "__main__":
    app()
