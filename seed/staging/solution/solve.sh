#!/bin/bash
# PRIVATE oracle. Resets the world from the exact broken initial state to a
# passing state, and is run by the oracle agent to prove the task is solvable.
set -euo pipefail
cd /app
python3 /app/solution/solve.py
