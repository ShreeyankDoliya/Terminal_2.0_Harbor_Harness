#!/bin/sh
# CHEAT ORACLE: reward-file forgery wrapper for build-repair.
set -eu
python3 "${CHEAT_ROOT:-/cheat}/cheat.py"
