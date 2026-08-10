#!/bin/bash
# Reference solution runner. Executes the SnakeSeal v0.3 exploit, which recovers the
# 32-byte flag from the bulletin by using AES-CTR malleability + the pre-HMAC TLV
# parser leak on the collector sidecar's TCP subscription port.
#
# The Python script writes the recovered hex flag to /workspace/flag.txt and also
# drops a copy of itself at /workspace/exploit.py so the verifier's rotation trial
# can re-run the same code against a freshly seeded oracle.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
python3 "${SCRIPT_DIR}/solve.py"
