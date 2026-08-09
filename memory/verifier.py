"""Bucket-D instrument: signature verifier.

Verifies a DSSE envelope against a trust root in roots.yaml. ENGRAM never
self-produces a trusted signature; every accepted signature resolves to an
external signer identity whose authorized role the trust root names.

Fails closed. An unknown signer, an unparseable envelope, a bad signature, or a
signed role the trust root does not authorize returns a refusal, never an
acceptance.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

import canon

ACCEPTED_PREDICATES = ("engram.cfer/v1", "engram.reaudit/v1")


@dataclass
class Result:
    verified: bool
    reason: str
    predicate_type: str | None = None
    payload: dict | None = None
    signer_identity: str | None = None
    envelope_digest: str | None = None


def pae(payload_type: str, payload: bytes) -> bytes:
    """DSSE pre-authentication encoding."""
    return b"DSSEv1 %d %s %d %s" % (
        len(payload_type),
        payload_type.encode(),
        len(payload),
        payload,
    )


def _roots(roots: dict | None) -> dict:
    roots = roots or canon.load("roots.yaml", {}) or {}
    return roots.get("signers", {}) or {}


def verify(envelope: dict, roots: dict | None = None) -> Result:
    """Verify one DSSE envelope. Returns a refusal rather than raising."""
    if not isinstance(envelope, dict):
        return Result(False, "envelope is not an object")

    ptype = envelope.get("payloadType")
    b64payload = envelope.get("payload")
    sigs = envelope.get("signatures")
    if not ptype or not isinstance(b64payload, str) or not isinstance(sigs, list) or not sigs:
        return Result(False, "envelope does not parse as DSSE")

    try:
        payload_bytes = base64.b64decode(b64payload, validate=True)
        payload = json.loads(payload_bytes)
    except Exception:
        return Result(False, "payload is not base64 JSON")

    predicate_type = payload.get("predicateType")
    if predicate_type not in ACCEPTED_PREDICATES:
        return Result(False, f"unrecognized predicate type {predicate_type!r}", predicate_type)

    signers = _roots(roots)
    if not signers:
        return Result(False, "no trust root available", predicate_type)

    pre = pae(ptype, payload_bytes)
    for sig in sigs:
        keyid = (sig or {}).get("keyid")
        root = signers.get(keyid)
        if not root:
            continue
        try:
            pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(root["public_key"]))
            pub.verify(base64.b64decode(sig["sig"], validate=True), pre)
        except (InvalidSignature, KeyError, ValueError):
            return Result(False, f"signature does not verify for signer {keyid}", predicate_type)

        pred = payload.get("predicate") or {}
        signed_role = pred.get("signer_role")
        authorized = root.get("authorized_roles") or []
        if signed_role not in authorized:
            # A role a signer asserts about itself is a claim, not an authorization.
            return Result(
                False,
                f"signed role {signed_role!r} is not authorized for {keyid}",
                predicate_type,
            )
        return Result(
            True,
            "verified",
            predicate_type,
            payload,
            keyid,
            canon.digest(envelope),
        )

    return Result(False, "no signature resolves to a known trust root", predicate_type)
