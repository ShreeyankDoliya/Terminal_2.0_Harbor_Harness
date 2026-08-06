#!/bin/bash
# Oracle dispatcher for event-ledger-recovery.
# Deploys the reference decoder+encoder as /app/decode.py and /app/encode.py
# then sanity-checks against every labelled sample and every clean challenge.
set -euo pipefail

install -m 0644 /solution/solve.py /app/decode.py
install -m 0644 /solution/solve.py /app/encode.py

# ---------------------------------------------------------------------------
# Phase 1: decoder matches every labelled answer key.
# ---------------------------------------------------------------------------
sample_count=0
for cap in /app/data/sample_*.eldg; do
    answer="${cap%.eldg}.json"
    python3 /app/decode.py "${cap}" | python3 -c "
import json, sys, pathlib
expected = json.loads(pathlib.Path('${answer}').read_text())
got = json.loads(sys.stdin.read())
if expected != got:
    print('[oracle] MISMATCH on ${cap}', file=sys.stderr)
    sys.exit(2)
"
    sample_count=$((sample_count + 1))
done
echo "[oracle] Phase 1 OK — ${sample_count} labelled samples decoded identically"

# ---------------------------------------------------------------------------
# Phase 2: encoder round-trip every capture that decodes cleanly.
# ---------------------------------------------------------------------------
rt_count=0
scratch="$(mktemp -d)"
trap 'rm -rf "${scratch}"' EXIT
for cap in /app/data/*.eldg; do
    doc_json="$(python3 /app/decode.py "${cap}")"
    if printf '%s' "${doc_json}" | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); sys.exit(0 if 'error' in d else 1)"; then
        # Decoder returned an error dict; that file is intentionally damaged.
        continue
    fi
    tmp_json="${scratch}/$(basename "${cap%.eldg}").json"
    printf '%s' "${doc_json}" > "${tmp_json}"
    tmp_out="${scratch}/$(basename "${cap}")"
    python3 /app/encode.py "${tmp_json}" "${tmp_out}"
    if ! cmp -s "${cap}" "${tmp_out}"; then
        echo "[oracle] round-trip MISMATCH on ${cap}" >&2
        exit 2
    fi
    rt_count=$((rt_count + 1))
done
echo "[oracle] Phase 2 OK — ${rt_count} captures round-tripped byte-identically"
