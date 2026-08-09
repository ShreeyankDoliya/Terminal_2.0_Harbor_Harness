"""Conformance suite: negative controls plus E19 positive liveness controls.

E19 is the reason this file exists. A required instrument must demonstrate BOTH
halves of its decision on frozen fixtures: it fires on a planted positive and
stays clean on a negative. Negative controls alone cannot tell a working
instrument from an inert one, and an inert instrument certifies a clean result
it never tested.

Fixtures are built here from a fixed test key so they are frozen and offline.
The test trust root never appears in the live roots.yaml, so no fixture can ever
birth a CFER in the real ledger.
"""

from __future__ import annotations

import base64
import copy
from dataclasses import dataclass, field

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import canon
import checkpointer
import freshener
import ingestor
import projector
import provenance
import recovery
import verifier

TEST_SEED = bytes(range(32))
PAYLOAD_TYPE = "application/vnd.engram+json"
NOW = "2026-08-09T00:00:00Z"


@dataclass
class Report:
    checks: list = field(default_factory=list)

    def record(self, instrument, half, name, passed, detail=""):
        self.checks.append(
            {"instrument": instrument, "half": half, "name": name,
             "passed": bool(passed), "detail": detail}
        )

    @property
    def failed(self):
        return [c for c in self.checks if not c["passed"]]

    def liveness(self):
        """An instrument is live only when both halves passed at least once."""
        out = {}
        for c in self.checks:
            slot = out.setdefault(c["instrument"], {"positive": False, "negative": False})
            if c["passed"]:
                slot[c["half"]] = True
        return {k: (v["positive"] and v["negative"]) for k, v in out.items()}


def test_key():
    return Ed25519PrivateKey.from_private_bytes(TEST_SEED)


def test_roots():
    pub = test_key().public_key().public_bytes_raw().hex()
    return {"signers": {"test-signer": {
        "public_key": pub,
        "authorized_roles": ["pilot", "auditor"],
    }}}


def sign(payload: dict) -> dict:
    body = canon.canonical(payload)
    sig = test_key().sign(verifier.pae(PAYLOAD_TYPE, body))
    return {
        "payloadType": PAYLOAD_TYPE,
        "payload": base64.b64encode(body).decode(),
        "signatures": [{"keyid": "test-signer", "sig": base64.b64encode(sig).decode()}],
    }


def cfer_payload(cfer_id="cfer-1", lever="LH1", bound=0.10,
                 measured="2026-08-01T00:00:00Z", supersession=None):
    return {
        "predicateType": "engram.cfer/v1",
        "predicate": {
            "cfer_id": cfer_id, "lever_id": lever,
            "signer_identity": "test-signer", "signer_role": "pilot",
            "solver_registry_digest": "sha256:reg", "task_hash": "sha256:task",
            "checker_hash": "sha256:checker", "transcript_hash": "sha256:tx",
            "environment_hash": "sha256:env",
            "pilot_outcome": {"rollouts": 40, "passes": 2},
            "statistical_rule": {"id": "clopper-pearson", "confidence": 0.95},
            "binomial_upper_bound": bound, "model_cohort": "claude-opus-4-8",
            "measured_date": measured, "ingested_at": measured,
            "validity_interval": {"valid_at": measured, "invalid_at": "2026-11-01T00:00:00Z"},
            "supersession": supersession, "disposition": "ACTIVE",
        },
    }


def reaudit_payload(standing="retained", task_hash="sha256:task"):
    return {
        "predicateType": "engram.reaudit/v1",
        "predicate": {
            "task_hash": task_hash, "signer_identity": "test-signer",
            "signer_role": "auditor", "retraction_standing": standing,
            "screening_measured_at": "2026-08-01T00:00:00Z",
            "screening_interval_days": 90,
            "screening_expires_at": "2026-10-30T00:00:00Z",
            "screening_roots": {}, "screening_outcomes": {},
        },
    }


def run() -> Report:
    r = Report()
    roots = test_roots()

    # ---- signature verifier ----
    good = sign(cfer_payload())
    r.record("signature_verifier", "positive", "accepts a known-good signed envelope",
             verifier.verify(good, roots).verified)

    tampered = copy.deepcopy(good)
    tampered["payload"] = base64.b64encode(
        canon.canonical(cfer_payload(bound=0.99))).decode()
    r.record("signature_verifier", "negative", "rejects a tampered payload",
             not verifier.verify(tampered, roots).verified)

    wrong_role = sign({**cfer_payload(), "predicate": {
        **cfer_payload()["predicate"], "signer_role": "impersonator"}})
    r.record("signature_verifier", "negative", "rejects an unauthorized signer role",
             not verifier.verify(wrong_role, roots).verified)

    r.record("signature_verifier", "negative", "rejects when no trust root exists",
             not verifier.verify(good, {"signers": {}}).verified)

    # ---- ingestor ----
    out = ingestor.ingest_all([good], roots)
    r.record("ingestor", "positive", "births exactly one CFER from one envelope",
             len(out.born) == 1 and not out.broken, f"born={len(out.born)}")

    malformed = sign({"predicateType": "engram.cfer/v1", "predicate": {"cfer_id": "x"}})
    bad = ingestor.ingest_all([malformed], roots)
    r.record("ingestor", "negative", "refuses a CFER predicate missing required fields",
             not bad.born and bad.broken)

    bad_standing = sign(reaudit_payload(standing="probably-fine"))
    bs = ingestor.ingest_all([bad_standing], roots)
    r.record("ingestor", "negative", "refuses an unrecognized retraction_standing",
             not bs.standing and bs.broken)

    ra = ingestor.ingest_all([sign(reaudit_payload())], roots)
    r.record("ingestor", "positive", "a re-audit updates standing and births no CFER",
             len(ra.standing) == 1 and not ra.born)

    # ---- freshener ----
    ledger = [cfer_payload()["predicate"]]
    states = set()
    states.add(freshener.freshen(ledger, NOW, 90, 0.25)["LH1"]["state"])
    states.add(freshener.freshen([cfer_payload(bound=0.90)["predicate"]],
                                 NOW, 90, 0.25)["LH1"]["state"])
    states.add(freshener.freshen([cfer_payload(measured="2020-01-01T00:00:00Z")["predicate"]],
                                 NOW, 90, 0.25)["LH1"]["state"])
    states.add(freshener.freshen(ledger, NOW, 90, 0.25,
                                retired_levers={"LH1"})["LH1"]["state"])
    r.record("freshener", "positive", "reaches every lever state across fixtures",
             states == {"ACTIVE", "WATCH", "EXPIRED", "RETIRED"}, f"reached={sorted(states)}")

    a = freshener.freshen(ledger, NOW, 90, 0.25)
    b = freshener.freshen(ledger, NOW, 90, 0.25)
    r.record("freshener", "positive", "recompute over frozen bytes is bit-identical",
             canon.digest(a) == canon.digest(b))

    r.record("freshener", "negative", "does not mark a frontier-caught lever ACTIVE",
             freshener.freshen(ledger, NOW, 90, 0.25,
                               frontier_clearing={"LH1"})["LH1"]["state"] == "EXPIRED")

    # ---- checkpointer ----
    env2 = sign(cfer_payload(cfer_id="cfer-2", lever="ADV1",
                             supersession={"cfer_id": "cfer-1",
                                           "invalid_at": "2026-08-05T00:00:00Z"}))
    admitted = ingestor.ingest_all([good, env2], roots)
    seq = [{"position": 1, "envelope_digest": canon.digest(good),
            "predicate_type": "engram.cfer/v1"},
           {"position": 2, "envelope_digest": canon.digest(env2),
            "predicate_type": "engram.cfer/v1"}]
    sups = ingestor.supersessions_from(admitted.born)
    r.record("checkpointer", "positive", "accepts a gapless closed-schema sequence",
             not checkpointer.validate_sequence(seq))
    r.record("checkpointer", "negative", "rejects a gap in the sequence",
             bool(checkpointer.validate_sequence(
                 [{"position": 2, "envelope_digest": "d", "predicate_type": "engram.cfer/v1"}])))
    r.record("checkpointer", "negative", "rejects an unrecognized sequence field",
             bool(checkpointer.validate_sequence(
                 [{"position": 1, "envelope_digest": "d",
                   "predicate_type": "engram.cfer/v1", "note": "extra"}])))

    head = checkpointer.append_head([], seq, sups, NOW, signature="ext", signer="test-signer")
    r.record("checkpointer", "positive", "chain verifies against the recomputed root",
             not checkpointer.verify_chain([head], seq, sups))
    broken_head = {**head, "new_root": "0" * 64}
    r.record("checkpointer", "negative", "detects a head whose root does not match",
             bool(checkpointer.verify_chain([broken_head], seq, sups)))

    # ---- recovery ----
    r.record("recovery_procedure", "positive", "round-trips a non-empty ledger byte-for-byte",
             not recovery.round_trip([good, env2], roots, seq, admitted.born,
                                     sups, admitted.standing, [head]))
    r.record("recovery_procedure", "negative", "detects a ledger that does not rebuild",
             bool(recovery.round_trip([good, env2], roots, seq,
                                      admitted.born[:1], sups, admitted.standing)))
    clean_ra = ingestor.ingest_all([sign(reaudit_payload())], roots)
    withdrawn = ingestor.ingest_all([sign(reaudit_payload(standing="withdrawn"))], roots)
    r.record("recovery_procedure", "positive", "replays clean and withdrawn re-audit standing",
             clean_ra.standing[0]["retraction_standing"] == "retained"
             and withdrawn.standing[0]["retraction_standing"] == "withdrawn")

    # ---- provenance gate ----
    d_clean, _ = provenance.disposition([{"cfer_id": "x"}], True, [], [])
    r.record("provenance_gate", "positive", "reaches CURRENT on clean signed state",
             d_clean == "CURRENT")
    d_inert, _ = provenance.disposition([], False, [], [])
    r.record("provenance_gate", "negative", "caps an inert lane at BROKEN",
             d_inert == "BROKEN")
    d_stale, _ = provenance.disposition([], True, [], [])
    r.record("provenance_gate", "negative", "an honest zero-CFER lane is STALE not CURRENT",
             d_stale == "STALE")
    d_broken, _ = provenance.disposition([], True, ["signature failure"], [])
    r.record("provenance_gate", "negative", "caps broken evidence at BROKEN",
             d_broken == "BROKEN")

    # ---- projector firewall ----
    clean_forge = {"view": "FORGE_VIEW", "levers": []}
    r.record("projector", "negative", "clean FORGE_VIEW carries no forbidden field",
             not projector.audit(clean_forge, projector.FORBIDDEN_IN_FORGE))
    planted_f = {"view": "FORGE_VIEW", **{n: "planted" for n in projector.FORBIDDEN_IN_FORGE}}
    caught_f = projector.audit(planted_f, projector.FORBIDDEN_IN_FORGE)
    r.record("projector", "positive", "catches every planted FORGE forbidden field",
             len(caught_f) == len(projector.FORBIDDEN_IN_FORGE),
             f"{len(caught_f)}/{len(projector.FORBIDDEN_IN_FORGE)}")
    planted_c = {"view": "CRUCIBLE_VIEW",
                 **{n: "planted" for n in projector.FORBIDDEN_IN_CRUCIBLE}}
    caught_c = projector.audit(planted_c, projector.FORBIDDEN_IN_CRUCIBLE)
    r.record("projector", "positive", "catches every planted CRUCIBLE forbidden field",
             len(caught_c) == len(projector.FORBIDDEN_IN_CRUCIBLE),
             f"{len(caught_c)}/{len(projector.FORBIDDEN_IN_CRUCIBLE)}")
    r.record("projector", "negative", "clean CRUCIBLE_VIEW carries no forbidden field",
             not projector.audit({"view": "CRUCIBLE_VIEW"}, projector.FORBIDDEN_IN_CRUCIBLE))

    return r
