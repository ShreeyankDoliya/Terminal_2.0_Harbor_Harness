#!/bin/bash
# Harbor verifier entry point. Terminates by writing the bound reward contract
# path, and attributes a zero score to a machine-readable reason rather than
# leaving the reward file unwritten.
set -uo pipefail
mkdir -p /logs/verifier
python3 /app/tests/grade.py
