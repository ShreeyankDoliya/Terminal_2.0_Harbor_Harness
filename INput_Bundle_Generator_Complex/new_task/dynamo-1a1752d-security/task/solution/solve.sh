#!/bin/bash
#
# Reference (Oracle) solution entry point. Harbor mounts solution/ at /solution and runs
# this script. All real logic lives in solve.py, which reads the challenge from /app and
# writes the recovered root attestation key to /app/flag.txt.
set -euo pipefail
python3 /solution/solve.py
