#!/bin/bash
set -euo pipefail
# Harbor mounts the private solution tree at /solution, not under /app.
python3 /solution/solve.py
