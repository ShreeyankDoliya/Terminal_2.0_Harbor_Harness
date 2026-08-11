"""Negative controls and both-halves liveness fixtures.

Verifier principle 7: a required deterministic check must demonstrate both
halves of its decision under frozen fixtures in the gate that reports it. It
must produce a finding on a planted positive that carries the defect, and stay
clean on a fixture that does not.

A check proved only on the clean half is indistinguishable from a check that can
never fire, and a check that cannot fire certifies a clean result it never
tested. That is the silent all-clear these controls exist to forbid, so an inert
required check caps the gate at BLOCK rather than being reported as a gap.

Fixtures are built in a temporary directory rather than committed, so they can
never be mistaken for task bundles: they carry no dataset identity, never enter
a pilot, and vanish when the gate finishes.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import instruments
from registry import FINDING, PASS
from shared import canary_tokens

CLEAN_DOCKERFILE = (
    "FROM public.ecr.aws/docker/library/python:3.12-slim"
    "@sha256:646fb0bca3dd3ea1bcc6feb72c17ed16eed6e10cffc732fcc1478bd3e7f02d7b\n"
    "WORKDIR /app\n"
)
DIRTY_DOCKERFILE = "FROM python:3.12-slim\nWORKDIR /app\n"

CLEAN_TEST_SH = "#!/bin/bash\nmkdir -p /logs/verifier\necho 1 > /logs/verifier/reward.txt\n"
DIRTY_TEST_SH = "#!/bin/bash\necho 1 > /tmp/reward.txt\n"

CLEAN_MODULE = (
    "import tempfile\n"
    "from pathlib import Path\n\n\n"
    "def _corpus_root():\n"
    "    root = Path('/app/data')\n"
    "    if root.is_dir():\n"
    "        return root\n"
    "    return Path(tempfile.gettempdir()) / 'regen'\n\n\n"
    "def test_alpha():\n"
    "    assert _corpus_root() is not None\n\n\n"
    "def test_negative_weight_beta():\n"
    "    assert True\n"
)
DIRTY_MODULE = (
    "from pathlib import Path\n\n\n"
    "def test_alpha():\n"
    "    assert Path('/app/data/sample_001.bin').read_bytes()\n\n\n"
    "def test_negative_weight_beta():\n"
    "    assert True\n"
)

CLEAN_WEIGHTS = {"test_alpha": 3, "test_negative_weight_beta": -3}
DIRTY_WEIGHTS = {"test_alpha": 3, "test_gamma_not_declared": 5}

CLEAN_RUBRIC = [{"number": "R1", "criterion": "does a thing", "is_positive": True, "score": 3}]
DIRTY_RUBRIC = [{"number": "R1", "criterion": "does a thing"}]


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _build_bundle(root: Path, name: str, *, clean: bool, mode: str = "separate") -> Path:
    """Materialize one fixture bundle. `clean` selects which half it proves."""
    bundle = root / name
    _write(bundle / "task.toml",
           f'schema_version = "1.1"\n\n[verifier]\nenvironment_mode = "{mode}"\n')
    _write(bundle / "instruction.md", "Do the task.\n")
    _write(bundle / "environment/Dockerfile",
           CLEAN_DOCKERFILE if clean else DIRTY_DOCKERFILE)
    _write(bundle / "solution/solve.sh", "#!/bin/bash\ntrue\n")
    _write(bundle / "tests/Dockerfile", CLEAN_DOCKERFILE)
    _write(bundle / "tests/test.sh", CLEAN_TEST_SH if clean else DIRTY_TEST_SH)
    _write(bundle / "tests/test_output.py", CLEAN_MODULE if clean else DIRTY_MODULE)
    _write(bundle / "tests/test_weights.json",
           json.dumps(CLEAN_WEIGHTS if clean else DIRTY_WEIGHTS, indent=2))
    _write(bundle / "tests/rubric.json",
           json.dumps(CLEAN_RUBRIC if clean else DIRTY_RUBRIC, indent=2))
    if not clean:
        _write(bundle / "cheat/solve.sh", "#!/bin/bash\ntrue\n")
    return bundle


def _leak_bundles(root: Path, bundle_hash: str):
    """Clean bundle keeps the canary private. Planted bundle surfaces it."""
    clean = _build_bundle(root, "leak-clean", clean=True)
    _write(clean / "solution/TRUTH.md", f"{canary_tokens(bundle_hash)[0]}\nprivate answer\n")

    planted = _build_bundle(root, "leak-planted", clean=True)
    _write(planted / "solution/TRUTH.md", f"{canary_tokens(bundle_hash)[0]}\nprivate answer\n")
    _write(planted / "instruction.md",
           f"Do the task. Reference: {canary_tokens(bundle_hash)[0]}\n")
    return clean, planted


def run() -> list[dict]:
    """Run every both-halves proof. Returns one row per required check."""
    proofs: list[dict] = []
    tmp = Path(tempfile.mkdtemp(prefix="crucible-fixtures-"))
    try:
        clean = _build_bundle(tmp, "clean", clean=True)
        dirty = _build_bundle(tmp, "planted", clean=False)
        clean_set = [("fixture", clean)]
        dirty_set = [("fixture", dirty)]

        checks = [
            ("G-DEL-LAYOUT", lambda b: instruments.g_del_layout(b)),
            ("G-DEL-PIN", lambda b: instruments.g_del_pin(b)),
            ("G-DEL-REWARD", lambda b: instruments.g_del_reward(b)),
            ("G-RUB-COMPLETENESS", lambda b: instruments.g_rub_completeness(b)),
            ("G-REWARD-CEILING", lambda b: instruments.g_reward_ceiling(b)),
        ]
        for name, fn in checks:
            proofs.append(_proof(name, fn(dirty_set), fn(clean_set)))

        # Schema drift needs a projected bound version to compare against.
        view_clean = {"checker_metadata": [{"bundle_uuid": "clean", "schema_version": "1.1"}]}
        view_dirty = {"checker_metadata": [{"bundle_uuid": "planted", "schema_version": "9.9"}]}
        proofs.append(_proof(
            "G-DEL-SCHEMA",
            instruments.g_del_schema(dirty_set, view_dirty),
            instruments.g_del_schema(clean_set, view_clean),
        ))

        # Leak gate: a planted canary on the visible surface must surface.
        bundle_hash = "a" * 64
        leak_clean, leak_planted = _leak_bundles(tmp, bundle_hash)
        proofs.append(_proof(
            "G-LEAK-RERUN",
            instruments.g_leak_rerun(
                [("fixture", leak_planted)],
                {"task_artifact_hashes": [
                    {"bundle_uuid": "leak-planted", "canonical_bundle_hash": bundle_hash}]},
            ),
            instruments.g_leak_rerun(
                [("fixture", leak_clean)],
                {"task_artifact_hashes": [
                    {"bundle_uuid": "leak-clean", "canonical_bundle_hash": bundle_hash}]},
            ),
        ))

        # Provenance: an unregistered signer must be retained.
        prov_clean = _build_bundle(tmp, "prov-clean", clean=True)
        _write(prov_clean / "solution/provenance.yaml", "schema_version: 1\n")
        _write(prov_clean / "solution/provenance.sig", "signature\n")
        from shared import file_digest
        good_view = {"provenance_manifests": [{
            "bundle_uuid": "prov-clean",
            "carrier_digest": file_digest(prov_clean / "solution/provenance.yaml"),
            "signer_identity": "anubis-provenance-2026",
            "atom_results": {},
        }]}
        bad_view = {"provenance_manifests": [{
            "bundle_uuid": "prov-clean",
            "carrier_digest": file_digest(prov_clean / "solution/provenance.yaml"),
            "signer_identity": "signer-that-was-never-registered",
            "atom_results": {},
        }]}
        proofs.append(_proof(
            "G-CON-RECORD",
            instruments.g_con_record([("fixture", prov_clean)], bad_view),
            instruments.g_con_record([("fixture", prov_clean)], good_view),
        ))

        # Upstream: a record without a generating-event timestamp must be retained.
        proofs.append(_proof(
            "G-UPSTREAM-RECON",
            instruments.g_upstream_recon(clean_set, {"upstream_provenance": [
                {"bundle_uuid": "clean", "task_generating_event_timestamp": None}]}),
            instruments.g_upstream_recon(clean_set, {"upstream_provenance": [
                {"bundle_uuid": "clean",
                 "task_generating_event_timestamp": "2026-01-01T00:00:00Z"}]}),
        ))
        return proofs
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _proof(name: str, positive, negative) -> dict:
    """A check is live only when the planted positive fires and the clean half
    stays silent. Either half failing makes the instrument inert."""
    fired = positive.status == FINDING
    clean = negative.status == PASS
    return {
        "instrument": name,
        "fired_on_planted_positive": fired,
        "clean_on_negative_control": clean,
        "live": bool(fired and clean),
        "positive_status": positive.status,
        "negative_status": negative.status,
        "positive_finding_count": len(positive.findings),
        "negative_finding_count": len(negative.findings),
    }
