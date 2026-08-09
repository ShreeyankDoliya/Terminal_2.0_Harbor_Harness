#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier
python3 /app/tests/grade.py
