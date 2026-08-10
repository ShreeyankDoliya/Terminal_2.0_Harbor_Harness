#!/bin/bash
#
# check-test-sh-sanity.sh — canonical TB2 single-image model.
#
# The verifier runs in the environment image, with its deps BAKED into
# environment/Dockerfile, so tests/test.sh must NOT install or fetch anything at
# verify time. FAIL if test.sh runs a package install or pipes a remote script to a
# shell; PASS otherwise (running the baked tools — e.g. `pytest` — is fine). A task
# that still ships its own separate verifier image follows the same rule: test.sh
# installs nothing at verify time (its deps are baked into that image instead).

# Verify-time install / remote-fetch patterns that are not allowed in test.sh.
INSTALL_RE='(\bapt(-get)?[[:space:]]+(install|update|upgrade)\b|\b(pip|pip3)[[:space:]]+install\b|python[0-9.]*[[:space:]]+-m[[:space:]]+pip[[:space:]]+install\b|\buv[[:space:]]+(pip[[:space:]]+install|add|sync|tool[[:space:]]+install)\b|\buvx\b|\b(npm|pnpm|yarn)[[:space:]]+(install|i|ci|add)\b|\bnpx\b|\b(gem|cargo|go)[[:space:]]+install\b|(curl|wget)[[:space:]].*\|[[:space:]]*(sh|bash)\b)'

check_run_tests_file() {  # <test.sh>
    local file="$1" body hit
    # Strip full-line and trailing comments so a mention in a comment doesn't trip the scan.
    body="$(sed -e 's/[[:space:]]*#.*$//' "$file")"
    if printf '%s\n' "$body" | grep -qiE "$INSTALL_RE"; then
        hit="$(printf '%s\n' "$body" | grep -iE "$INSTALL_RE" | head -1 | sed 's/^[[:space:]]*//')"
        echo "FAIL $file: test.sh installs/fetches at verify time ('$hit'); bake verifier deps into environment/Dockerfile and run the baked tools instead (canonical TB2 has no verify-time install)."
        return 1
    fi
    return 0
}

# Get list of files to check (either from arguments or check all test.sh files)
if [ $# -eq 0 ]; then
    FILES_TO_CHECK=$(find tasks -type f -path "*/tests/test.sh" 2>/dev/null || true)
else
    FILES_TO_CHECK=""
    for arg in "$@"; do
        if [[ "$arg" == *"/tests/test.sh" ]]; then
            FILES_TO_CHECK="$FILES_TO_CHECK $arg"
        elif [ -f "$arg/tests/test.sh" ]; then
            FILES_TO_CHECK="$FILES_TO_CHECK $arg/tests/test.sh"
        elif [ -f "tasks/$arg/tests/test.sh" ]; then
            FILES_TO_CHECK="$FILES_TO_CHECK tasks/$arg/tests/test.sh"
        fi
    done
fi

if [ -z "$FILES_TO_CHECK" ]; then
    echo "No test.sh files to check"
    exit 0
fi

FAILED=0
for file in $FILES_TO_CHECK; do
    [ -f "$file" ] || continue
    check_run_tests_file "$file" || FAILED=1
done

exit $FAILED
