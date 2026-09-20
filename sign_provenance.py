#!/usr/bin/env python3
"""Re-sign all provenance manifests with ed25519 private key."""

import base64
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.backends import default_backend

# Screening root digests (from prior audit)
SCREENING_ROOTS = {
    "freeze_date_table": {
        "identity": "anubis-memory-freeze-date-table-v1",
        "digest": "10e9bb2159f125e0df61892bde6886e228a38b4c2ad7898d77ac6c0a75b2702a",
    },
    "near_duplicate_index": {
        "identity": "anubis-memory-near-duplicate-index-v1",
        "digest": "cce9186a303cd01b997884f7f76776caa7fa718de9a87a0b905780725b407fa6",
    },
    "source_attestation": {
        "identity": "anubis-memory-source-attestation-v1",
        "digest": "2e60e46f4140a6dec8341765c027e6f9d9bc0171cecb0cea086d4ecef2d487c3",
    },
}

DATASET_BUNDLES = [
    "419acd4c-e551-5d52-8e3f-9864d2881300",
    "55c08684-d6af-5abb-94a5-0ab303c4ad17",
    "837213b5-efab-53b3-8a2b-f9c853a7a61f",
    "9438613f-38e5-5eaa-9943-6946532f2b6b",
    "ef54c4d2-c559-535b-bc3e-2aacc68c4eb0",
]

BASE_DIR = Path("/Users/apple/Desktop/trinityyyyy/anubis-harness")


def load_private_key(key_path: str) -> ed25519.Ed25519PrivateKey:
    """Load OpenSSH ed25519 private key."""
    with open(key_path, "rb") as f:
        key = serialization.load_ssh_private_key(
            f.read(),
            password=None,
            backend=default_backend()
        )
    return key


def compute_canonical_payload(manifest: dict) -> bytes:
    """Compute canonical payload by excluding binding_block."""
    # Remove binding_block (if present) to get canonical content
    canonical = {k: v for k, v in manifest.items() if k != "binding_block"}
    
    # Serialize to JSON with sorted keys for deterministic output
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return payload.encode("utf-8")


def compute_payload_hash(payload: bytes) -> str:
    """Compute SHA256 hash of canonical payload."""
    return hashlib.sha256(payload).hexdigest()


def sign_payload(private_key: ed25519.Ed25519PrivateKey, payload: bytes) -> str:
    """Sign payload with ed25519 and return base64-encoded signature."""
    signature = private_key.sign(payload)
    return base64.b64encode(signature).decode("ascii")


def update_and_sign_manifest(bundle_id: str, private_key: ed25519.Ed25519PrivateKey) -> bool:
    """Update and sign a single manifest."""
    provenance_path = BASE_DIR / f"dataset/{bundle_id}/solution/provenance.yaml"
    sig_path = BASE_DIR / f"dataset/{bundle_id}/solution/provenance.sig"
    
    if not provenance_path.exists():
        print(f"❌ {bundle_id}: provenance.yaml not found")
        return False
    
    # Load manifest
    with open(provenance_path) as f:
        manifest = yaml.safe_load(f)
    
    # Update screening_roots
    if "screening_roots" not in manifest:
        manifest["screening_roots"] = {}
    
    manifest["screening_roots"]["freeze_date_table"] = {
        "identity": SCREENING_ROOTS["freeze_date_table"]["identity"],
        "digest": SCREENING_ROOTS["freeze_date_table"]["digest"],
    }
    manifest["screening_roots"]["near_duplicate_index"] = {
        "identity": SCREENING_ROOTS["near_duplicate_index"]["identity"],
        "digest": SCREENING_ROOTS["near_duplicate_index"]["digest"],
    }
    manifest["screening_roots"]["source_attestation"] = {
        "identity": SCREENING_ROOTS["source_attestation"]["identity"],
        "digest": SCREENING_ROOTS["source_attestation"]["digest"],
    }
    
    # Update task_generating_event_timestamp (current time UTC)
    if "source" not in manifest:
        manifest["source"] = {}
    manifest["source"]["task_generating_event_timestamp"] = datetime.now(timezone.utc).isoformat()
    
    # Compute canonical payload and sign
    payload = compute_canonical_payload(manifest)
    payload_hash = compute_payload_hash(payload)
    signature = sign_payload(private_key, payload)
    
    # Update binding_block with new payload hash
    if "binding_block" not in manifest:
        manifest["binding_block"] = {}
    if "binding_envelope" not in manifest["binding_block"]:
        manifest["binding_block"]["binding_envelope"] = {}
    
    manifest["binding_block"]["binding_envelope"]["canonical_payload_hash"] = payload_hash
    manifest["binding_block"]["binding_envelope"]["algorithm"] = "ed25519"
    manifest["binding_block"]["binding_envelope"]["signer_identity"] = "anubis-provenance-2026"
    
    # Write updated manifest
    with open(provenance_path, "w") as f:
        yaml.dump(manifest, f, default_flow_style=False, sort_keys=False)
    
    # Write signature
    with open(sig_path, "w") as f:
        f.write(signature)
    
    print(f"✅ {bundle_id}")
    print(f"   Payload hash: {payload_hash}")
    print(f"   Signature: {signature[:32]}...")
    
    return True


def main():
    """Main entry point."""
    key_path = Path.home() / ".anubis/keys/anubis-provenance-2026"
    
    if not key_path.exists():
        print(f"❌ Private key not found at {key_path}")
        sys.exit(1)
    
    print("Loading private key...")
    private_key = load_private_key(str(key_path))
    
    print("\nRe-signing provenance manifests:")
    print("-" * 60)
    
    success_count = 0
    for bundle_id in DATASET_BUNDLES:
        if update_and_sign_manifest(bundle_id, private_key):
            success_count += 1
    
    print("-" * 60)
    print(f"\n✅ Signed {success_count}/{len(DATASET_BUNDLES)} manifests")
    
    if success_count == len(DATASET_BUNDLES):
        print("\n🎉 All provenance manifests re-signed successfully!")
        return 0
    else:
        print(f"\n⚠️  {len(DATASET_BUNDLES) - success_count} manifests failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
