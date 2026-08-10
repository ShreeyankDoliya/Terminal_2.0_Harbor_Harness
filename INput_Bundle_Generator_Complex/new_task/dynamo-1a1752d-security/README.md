# Halyard key-recovery (`dynamo/halyard-key-recovery`)

A self-contained cryptanalysis capture-the-flag task (Security → Exploit and CTF).

## Overview

A fictional signing service, the **Halyard relay**, publishes an append-only ledger of
ECDSA-signed operational bulletins over secp256k1. Signing keys rotate per **epoch**, and
every epoch's subkey is a deterministic tweak of a single long-lived **root attestation
key**. A flaw in how the ledger was produced leaves that root private key recoverable from
the published ledger and keyring alone. The agent must recover it and write it to
`/app/flag.txt` (64 lowercase hex characters + a trailing newline).

## The vulnerability

Exactly one pair of records in the 220-record ledger reused an ECDSA nonce (a shared `r`).
Nonce reuse normally leaks the signing key via the textbook two-equation formula — but here
the two reused-nonce records were signed under **two different epoch subkeys**, so the naive
single-key formula yields a key that fails the published `d·G == Q_root` check. The intended
solution recognizes the reused pair straddles two epochs and re-derives the recovery using
the difference of the two published epoch tweaks, solving the corrected system for the
shared nonce and then the root scalar. A custom non-DER wire format (signature stored `s‖r`)
and a domain-separated message hash add reverse-engineering surface.

## Environment

Single Ubuntu-based image (`task/environment/`). `/app` holds the agent-facing challenge:
the ledger (`halyard_ledger.txt`), the keyring (`halyard_pubkeys.txt`), and a reference SDK
+ wire spec (`halyard_spec/halyard_ref.py`, `halyard_spec/PROTOCOL.md`). No private keys or
ground truth are present in the image. The instance is generated deterministically by
`task/solution/generate_challenge.py` (authoring-only).

## Verification

`task/tests/test_outputs.py` checks that `/app/flag.txt` exists, is exactly 64 lowercase hex
characters plus a single trailing newline, and is byte-for-byte equal to the relay's true
root attestation private key (held only in `tests/`, overlaid at verify time). Grading is
exact — any correct recovery yields this unique scalar; nothing else passes. Calibrated
locally: `harbor run -p task --agent oracle` → reward 1.0; `--agent nop` → reward 0.0.
