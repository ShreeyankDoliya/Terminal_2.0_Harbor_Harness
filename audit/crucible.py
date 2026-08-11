"""CRUCIBLE audit harness CLI.

`crucible verify` is the only command whose success means the gate passed.

Fail closed. The scope-approval gate refuses every mutation until the live
SHA-256 of audit/scope.yaml matches audit/scope.approved. Missing instruments,
blocked tools, unparsable output, coverage gaps, unverified provenance, or an
unacknowledged critical-capable finding cap at HOLD or BLOCK, never SHIP.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import typer
import yaml

import controls
import instruments
import recon
from registry import (
    BLOCK,
    BLOCKED,
    GAP,
    HOLD,
    INERT,
    REGISTRY,
    SHIP,
    Result,
    by_id,
    worst_cap,
)
from shared import PARENT, ROOT, crucible_view, load_yaml

app = typer.Typer(help="CRUCIBLE audit harness.", no_args_is_help=True)

SCOPE = ROOT / "scope.yaml"
APPROVED = ROOT / "scope.approved"
EVIDENCE = ROOT / "evidence.yaml"
RESULTS = ROOT / "results"

# Instruments implemented in this harness. Everything else in REGISTRY is
# declared but not live, and is reported as a coverage gap rather than omitted.
IMPLEMENTED = {
    "G-DEL-LAYOUT", "G-DEL-SCHEMA", "G-DEL-PIN", "G-DEL-REWARD",
    "G-LEAK-RERUN", "G-CON-RECORD", "G-UPSTREAM-RECON",
    "G-RUB-COMPLETENESS", "G-DATASET-SAMPLES", "G-REWARD-CEILING",
    "G-SECRET-HISTORY",
}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def scope_gate() -> tuple[bool, str, str | None]:
    """Recompute the live digest and compare with the recorded approval."""
    if not SCOPE.is_file():
        return False, "audit/scope.yaml is absent", None
    live = hashlib.sha256(SCOPE.read_bytes()).hexdigest()
    if not APPROVED.is_file():
        return False, f"audit/scope.approved is absent; expected digest {live}", live
    recorded = APPROVED.read_text().strip()
    if recorded != live:
        return False, (
            f"approval digest mismatch: approved {recorded[:16]}... "
            f"but scope now hashes to {live[:16]}..."
        ), live
    return True, "approved", live


@app.command()
def gate() -> None:
    """Report whether the Phase 0.5 scope approval gate is open."""
    ok, reason, live = scope_gate()
    typer.echo(f"live digest : {live}")
    typer.echo(f"gate        : {'OPEN' if ok else 'CLOSED'} ({reason})")
    raise typer.Exit(0 if ok else 1)


@app.command()
def provision() -> None:
    """Record recon state without running instruments."""
    ok, reason, _ = scope_gate()
    if not ok:
        typer.echo(f"gate closed: {reason}")
        raise typer.Exit(1)
    state = recon.run()
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "recon.json").write_text(json.dumps(state, indent=2, sort_keys=True))
    typer.echo(f"git sha  : {state['git_sha']}")
    typer.echo(f"dirty    : {state['git_dirty']} ({state['git_dirty_entries']} entries)")
    available = [k for k, v in state["scanners"].items() if v["available"]]
    typer.echo(f"scanners : {len(available)}/{len(state['scanners'])} available {available}")
    typer.echo(f"sandbox  : docker {'available' if state['sandbox_docker_available'] else 'absent'}")


def _run_instruments(state: dict, view: dict) -> list[Result]:
    bundles = instruments.all_bundles()
    results: list[Result] = [
        instruments.g_del_layout(bundles),
        instruments.g_del_pin(bundles),
        instruments.g_del_reward(bundles),
        instruments.g_del_schema(bundles, view),
        instruments.g_leak_rerun(bundles, view),
        instruments.g_con_record(bundles, view),
        instruments.g_upstream_recon(bundles, view),
        instruments.g_rub_completeness(bundles),
        instruments.g_dataset_samples(bundles),
        instruments.g_reward_ceiling(bundles),
        instruments.g_secret_history(state["scanners"]),
    ]
    # Every registry entry with no live implementation refuses explicitly. An
    # instrument the scope requires is never omitted from the evidence bundle.
    for entry in REGISTRY:
        if entry.id in IMPLEMENTED:
            continue
        results.append(Result(
            entry.id, GAP,
            f"required input unavailable: {', '.join(entry.requires) or 'not implemented'}",
        ))
    return results


@app.command()
def run() -> None:
    """Run every instrument and emit audit/evidence.yaml."""
    ok, reason, live = scope_gate()
    if not ok:
        typer.echo(f"gate closed: {reason}")
        raise typer.Exit(1)

    state = recon.run()
    view = crucible_view()
    RESULTS.mkdir(exist_ok=True)

    proofs = controls.run()
    live_by_id = {p["instrument"]: p["live"] for p in proofs}

    results = _run_instruments(state, view)
    rows = []
    for result in results:
        entry = by_id(result.instrument)
        status = result.status
        # An implemented check that failed its both-halves proof is inert, not
        # clean: it certifies a result it never tested.
        if (entry and entry.both_halves_required and result.instrument in live_by_id
                and not live_by_id[result.instrument]):
            status = INERT
        rows.append({
            "instrument": result.instrument,
            "category": entry.category if entry else "unknown",
            "status": status,
            "cap": Result(result.instrument, status).cap,
            "detail": result.detail,
            "finding_count": len(result.findings),
            "findings": result.findings,
            "evidence": result.evidence,
            "critical_capable": bool(entry and entry.critical_capable),
            "both_halves_proven": live_by_id.get(result.instrument),
        })

    caps = [r["cap"] for r in rows]
    # A required check that could not prove both halves is a BLOCK condition.
    inert = [p["instrument"] for p in proofs if not p["live"]]
    if inert:
        caps.append(BLOCK)

    evidence = {
        "schema_version": 1,
        "view": "CRUCIBLE_EVIDENCE",
        "generated_at": _now(),
        "scope_digest": live,
        "recon": state,
        "crucible_view_closure": view.get("closure", {}),
        "liveness_proofs": proofs,
        "inert_instruments": inert,
        "instruments": rows,
        "instrument_counts": {
            "total_declared": len(REGISTRY),
            "implemented": len(IMPLEMENTED),
            "pass": sum(1 for r in rows if r["status"] == "pass"),
            "finding": sum(1 for r in rows if r["status"] == "finding"),
            "gap": sum(1 for r in rows if r["status"] == GAP),
            "blocked": sum(1 for r in rows if r["status"] == BLOCKED),
            "inert": sum(1 for r in rows if r["status"] == INERT),
        },
        "deterministic_cap": worst_cap(caps),
    }
    EVIDENCE.write_text(yaml.safe_dump(evidence, sort_keys=True, default_flow_style=False))

    counts = evidence["instrument_counts"]
    typer.echo(f"instruments : {counts['total_declared']} declared, {counts['implemented']} live")
    typer.echo(f"pass        : {counts['pass']}")
    typer.echo(f"findings    : {counts['finding']}")
    typer.echo(f"gaps        : {counts['gap']}")
    typer.echo(f"blocked     : {counts['blocked']}")
    typer.echo(f"inert       : {counts['inert']}")
    typer.echo(f"liveness    : {sum(1 for p in proofs if p['live'])}/{len(proofs)} both-halves proven")
    typer.echo(f"cap         : {evidence['deterministic_cap']}")


@app.command()
def verify(
    findings: Path = typer.Option(None, help="Path to audit/findings.yaml"),
    context: Path = typer.Option(None, help="Path to audit/evidence.yaml"),
) -> None:
    """The only command whose success means the gate passed."""
    ok, reason, _ = scope_gate()
    if not ok:
        typer.echo(f"FAIL scope approval: {reason}")
        raise typer.Exit(1)

    context = context or EVIDENCE
    findings = findings or (ROOT / "findings.yaml")
    evidence = load_yaml(context, {}) or {}
    if not evidence:
        typer.echo("FAIL evidence: audit/evidence.yaml is absent or unparsable")
        raise typer.Exit(1)

    problems: list[str] = []

    recon_state = evidence.get("recon", {})
    if recon_state.get("git_dirty"):
        problems.append(
            f"tree is dirty ({recon_state.get('git_dirty_entries')} entries); "
            "SHIP requires a clean recorded tree"
        )
    if not recon_state.get("git_sha"):
        problems.append("git sha is null")

    # Only a scanner whose result is cited as evidence can be a BLOCK condition.
    # A scanner that is merely installed but never invoked did not produce a
    # figure anyone relies on, so its database pinning is irrelevant here.
    ran = {
        row["instrument"]: row for row in evidence.get("instruments", [])
        if row.get("status") in ("pass", "finding")
    }
    for entry in REGISTRY:
        if entry.binary and entry.id in ran:
            scanner = (recon_state.get("scanners") or {}).get(entry.binary, {})
            if not scanner.get("database_pinned"):
                problems.append(
                    f"scanner {entry.binary} produced cited evidence with an unpinned database"
                )

    if evidence.get("inert_instruments"):
        problems.append(
            f"inert required instruments: {evidence['inert_instruments']}"
        )

    model = load_yaml(findings, None)
    if model is None:
        problems.append("audit/findings.yaml is absent; Bucket N did not run")
    else:
        cited = {f.get("instrument") for f in (model.get("findings") or [])}
        # "recon" is citable: the recon block is part of the evidence bundle, so
        # a scope-integrity finding grounded in it is not citing outside.
        known = {r["instrument"] for r in evidence.get("instruments", [])} | {"recon"}
        outside = sorted(c for c in cited if c and c not in known)
        if outside:
            problems.append(f"findings cite instruments absent from evidence: {outside}")
        if not (model.get("judge_reliability") or {}).get("discipline_applied"):
            problems.append(
                "judge-reliability discipline not applied; verifier principle 5a caps at HOLD"
            )

    deterministic = evidence.get("deterministic_cap", HOLD)
    disposition = BLOCK if BLOCK in (deterministic,) else deterministic
    if problems and disposition == SHIP:
        disposition = HOLD
    for problem in problems:
        if "inert" in problem or "unpinned database" in problem or "dirty" in problem:
            disposition = BLOCK if "inert" in problem or "unpinned" in problem else disposition

    typer.echo(f"scope approval : OK")
    typer.echo(f"evidence       : {len(evidence.get('instruments', []))} instrument rows")
    typer.echo(f"liveness       : {len(evidence.get('inert_instruments') or [])} inert")
    for problem in problems:
        typer.echo(f"  - {problem}")
    typer.echo(f"disposition    : {disposition}")
    raise typer.Exit(0 if disposition == SHIP else 1)


@app.command(name="all")
def run_all() -> None:
    """provision, run, then verify."""
    provision()
    run()
    verify()


if __name__ == "__main__":
    app()
