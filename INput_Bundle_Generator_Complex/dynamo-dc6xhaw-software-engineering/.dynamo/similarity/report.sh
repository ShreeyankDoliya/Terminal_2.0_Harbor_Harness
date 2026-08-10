#!/usr/bin/env bash
# Post the duplicate-task verdict to the PR and gate the check.
#
#   report.sh <verdict-file> <matches-file>
#
# Env (provided by the workflow):
#   GH_TOKEN     ${{ github.token }} (pull-requests: write)
#   REPO         owner/name (GITHUB_REPOSITORY)
#   PR_NUMBER    the pull request number
#
# Exits non-zero (red check) when the submission duplicates an existing TB2/TB3 task.
set -euo pipefail

VERDICT_FILE="${1:?usage: report.sh <verdict-file> <matches-file>}"
MATCHES_FILE="${2:-}"
REPO="${REPO:-$GITHUB_REPOSITORY}"
MARKER="<!-- dynamo-similarity -->"

post_comment() {
  local body="$1" existing
  existing="$(gh api "repos/$REPO/issues/$PR_NUMBER/comments" --paginate \
    --jq "map(select(.body | startswith(\"$MARKER\"))) | .[0].id // empty" 2>/dev/null || true)"
  if [ -n "$existing" ]; then
    gh api -X PATCH "repos/$REPO/issues/comments/$existing" -f body="$body" >/dev/null
  else
    gh api -X POST "repos/$REPO/issues/$PR_NUMBER/comments" -f body="$body" >/dev/null
  fi
}

MATCHES=""
[ -n "$MATCHES_FILE" ] && [ -s "$MATCHES_FILE" ] && MATCHES="$(cat "$MATCHES_FILE")"

# --- Did the judge produce a verdict? -------------------------------------
if [ ! -s "$VERDICT_FILE" ] || ! grep -qiE 'Verdict:[[:space:]*_]*(DUPLICATE|UNIQUE)' "$VERDICT_FILE"; then
  post_comment "$MARKER
### Duplicate check — could not complete

The automated duplicate review did not produce a verdict (usually a transient error
or an API budget issue). Push a new commit to re-run."
  echo "no similarity verdict produced" >&2
  exit 1
fi

BODY="$(cat "$VERDICT_FILE")"

if grep -m1 -qiE 'Verdict:[[:space:]*_]*DUPLICATE' "$VERDICT_FILE"; then
  HEADER="### Duplicate check — ❌ looks like an existing task"
  RESULT=fail
else
  HEADER="### Duplicate check — ✅ no duplicate found"
  RESULT=pass
fi

post_comment "$MARKER
$HEADER

$BODY

<details><summary>Most similar existing TB2/TB3 tasks (lexical)</summary>

$MATCHES
</details>

---
*Compared your \`instruction.md\` against the Terminal-Bench 2 & 3 task sets. Your
task must be **novel** — not a reworded or reskinned version of an existing benchmark
task. If this is a false match, adjust \`instruction.md\` to make the distinct problem
clear, then \`git commit\` and \`git push\` to re-run.*"

[ "$RESULT" = pass ] || { echo "similarity verdict: DUPLICATE" >&2; exit 1; }
echo "similarity verdict: UNIQUE"
