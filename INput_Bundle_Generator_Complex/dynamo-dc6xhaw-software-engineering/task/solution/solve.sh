#!/bin/bash
#
# Oracle entry point. Harbor mounts solution/ at /solution/ and runs this script.
# Install the reference limiter at the artifact path the verifier reads.
set -euo pipefail

cp /solution/limiter.py /app/limiter.py
