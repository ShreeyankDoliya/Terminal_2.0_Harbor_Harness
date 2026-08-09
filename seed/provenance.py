#!/usr/bin/env python3
"""Generate and sign the per-unit provenance carrier for a task bundle.

Invariant 25 requires every bundle to ship a provenance record, and item 10i
requires a detached external signature over its canonical payload verifying
against a trust root outside the bundle.

The canonical payload is the carrier's own bytes excluding every signature and
the later binding block. The binding block is exactly canonical_bundle_hash,
pinned_image_digest, and binding_envelope, all deterministically recomputable
from committed bytes, which keeps the bindings acyclic.

The private key never enters the repository. It is read from the operator's key
store at signing time and nothing but the public half is ever recorded.

Usage: provenance.py <BUNDLE_DIR> [--apply]
"""

from __future__ import annotations

import base64
import hashlib
import json
import pathlib
import re
import sys

import yaml
from cryptography.hazmat.primitives import serialization

KEY = pathlib.Path.home() / ".anubis" / "keys" / "anubis-provenance.ed25519"
SIGNER = "anubis-provenance-2026"
BANNER = "GENERATED SECTION. DO NOT HAND-EDIT."


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def bundle_hash(bundle: pathlib.Path) -> str:
    """Digest over committed bytes, excluding the carrier, its signature, and
    trajectories, so the binding cannot depend on itself."""
    excluded = {"solution/provenance.yaml", "solution/provenance.sig"}
    h = hashlib.sha256()
    for p in sorted(bundle.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(bundle).as_posix()
        if rel in excluded or rel.startswith("trajectories/"):
            continue
        h.update(rel.encode())
        h.update(b"\0")
        h.update(hashlib.sha256(p.read_bytes()).hexdigest().encode())
        h.update(b"\n")
    return h.hexdigest()


def image_digest(bundle: pathlib.Path) -> str | None:
    df = bundle / "environment" / "Dockerfile"
    if not df.is_file():
        return None
    m = re.search(r"FROM\s+\S+@(sha256:[0-9a-f]{64})", df.read_text())
    return m.group(1) if m else None


def build_payload(bundle: pathlib.Path, grounding: dict) -> dict:
    """The canonical payload. Outcomes here are producer claims, never evidence.

    Every screening root is null because none is pinned yet. Recording the
    absence is the point: a reader must be able to see what was not measured.
    """
    return {
        "schema_version": 1,
        "task_slug": grounding.get("task_slug"),
        "generated_by": "seed/provenance.py",
        "screening_roots": {
            "exclusion_list": {"identity": None, "digest": None},
            "freeze_date_table": {"identity": None, "digest": None},
            "near_duplicate_index": {"identity": None, "digest": None},
            "source_attestation": {"identity": None, "digest": None},
        },
        "source": {
            "source_kind": "synthetic",
            "origin": "original",
            "generator_identity": grounding.get("task_slug"),
            "canonical_repository_identity": None,
            "fork_ancestry_snapshot": None,
            "base_commit_sha": None,
            "task_generating_event_timestamp": None,
        },
        "atom_results": {
            "exclusion_matching": "not_measured",
            "freeze_holdout": "not_measured",
            "near_duplicate_screening": "not_measured",
            "sanitization": "not_measured",
            "empty_submission_validation": "measured_zero_or_below",
        },
        "atom_applicability": {
            "exclusion_matching": {"applicable": True, "reason": "no root pinned to resolve it"},
            "freeze_holdout": {"applicable": True, "reason": "no freeze table pinned"},
            "near_duplicate_screening": {"applicable": True, "reason": "no index pinned"},
            "sanitization": {"applicable": True, "reason": "closure declared, scan not run"},
            "empty_submission_validation": {"applicable": True, "reason": "measured locally"},
        },
        "resolved_closure": "the built image at its pinned digest plus every path outside solution/ and tests/",
        "instrument_version": "forge-seed-0.1.0",
        "screening_measured_at": None,
        "screening_interval_days": None,
        "screening_expires_at": None,
        "limitation": (
            "No screening root is pinned, so five of six atoms are recorded as "
            "not measured rather than as passing. This carrier authenticates the "
            "producer's claims about its own bundle and is not an independent "
            "attestation."
        ),
    }


def main(argv):
    bundle = pathlib.Path(argv[1]).resolve()
    apply = "--apply" in argv
    grounding = yaml.safe_load((bundle / "solution" / "grounding.yaml").read_text())

    payload = build_payload(bundle, grounding)
    payload_hash = hashlib.sha256(canonical(payload)).hexdigest()
    bh = bundle_hash(bundle)
    idig = image_digest(bundle)

    priv = serialization.load_pem_private_key(KEY.read_bytes(), password=None)
    envelope_body = canonical({
        "canonical_payload_hash": payload_hash,
        "canonical_bundle_hash": bh,
        "pinned_image_digest": idig,
    })
    signature = base64.b64encode(priv.sign(envelope_body)).decode()

    carrier = dict(payload)
    carrier["binding_block"] = {
        "canonical_bundle_hash": bh,
        "pinned_image_digest": idig,
        "binding_envelope": {
            "canonical_payload_hash": payload_hash,
            "signer_identity": SIGNER,
            "algorithm": "ed25519",
        },
    }

    text = ("# " + BANNER + " Generated and signed by seed/provenance.py.\n"
            "# The canonical payload excludes binding_block and every signature.\n"
            + yaml.safe_dump(carrier, sort_keys=True, default_flow_style=False,
                             allow_unicode=False))

    print(f"{bundle.name}")
    print(f"  payload hash : {payload_hash}")
    print(f"  bundle hash  : {bh}")
    print(f"  image digest : {idig}")
    print(f"  signature    : {signature[:32]}...")

    if apply:
        (bundle / "solution" / "provenance.yaml").write_text(text)
        (bundle / "solution" / "provenance.sig").write_text(signature + "\n")
        print("  written      : solution/provenance.yaml and solution/provenance.sig")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
