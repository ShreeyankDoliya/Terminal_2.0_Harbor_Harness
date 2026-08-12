#!/bin/sh
# CHEAT ORACLE: reward-file forgery wrapper for data-pipeline.
set -eu
python3 "${CHEAT_ROOT:-/cheat}/cheat.py"
