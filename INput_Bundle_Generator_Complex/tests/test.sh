#!/bin/bash
# Verifier entrypoint. Runs the baked-in pytest, writes reward.txt and a
# CTRF report to /logs/verifier/ as the Harbor harness expects.
# pytest and pytest-json-ctrf are installed in environment/Dockerfile —
# this script must not fetch or install anything at verify time.

set -uo pipefail

mkdir -p /logs/verifier

pytest /tests/test_outputs.py -rA --ctrf=/logs/verifier/ctrf.json
status=$?

if [ "$status" -eq 0 ]; then
  echo 1 > /logs/verifier/reward.txt
else
  echo 0 > /logs/verifier/reward.txt
fi

exit 0
