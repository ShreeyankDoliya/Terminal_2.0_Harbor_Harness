#!/usr/bin/env bash
# Post the read-only eval verdict to the PR and gate the check.
# Runs inside the fellow's own repo CI.
#
#   report.sh <verdict-file>
#
# Env (provided by the workflow):
#   GH_TOKEN     ${{ github.token }} (pull-requests: write)
#   REPO         owner/name (GITHUB_REPOSITORY)
#   PR_NUMBER    the pull request number
set -euo pipefail

VERDICT_FILE="${1:?usage: report.sh <verdict-file>}"
REPO="${REPO:-$GITHUB_REPOSITORY}"
MARKER="<!-- dynamo-eval -->"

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

# NOTE: PR status labels (in-progress / accepted / needs-revision) are managed
# CENTRALLY in review.yml — set to "in-progress" at pipeline start, and to
# "accepted"/"needs-revision" ONLY by the final gate once every stage has
# finished. This rubric stage just posts its verdict and gates via exit code; it
# must NOT set "accepted" (more stages run after it) so an external listener never
# sees "accepted" before the whole pipeline is green.

# --- Did the eval produce a verdict? --------------------------------------
if [ ! -s "$VERDICT_FILE" ] || ! grep -qiE 'Verdict:[[:space:]*_]*(PASS|FAIL)' "$VERDICT_FILE"; then
  post_comment "$MARKER
### Dynamo eval — could not complete

The automated review did not produce a verdict (usually a transient error or an
API budget issue). Push a new commit to re-run."
  echo "no verdict produced" >&2
  exit 1
fi

# Trim any model preamble: keep from the first "# Dynamo Eval" heading onward.
VERDICT_BODY="$(awk 'f || /^# Dynamo Eval/ {f=1; print}' "$VERDICT_FILE")"
[ -n "$VERDICT_BODY" ] || VERDICT_BODY="$(cat "$VERDICT_FILE")"

if grep -m1 -qiE 'Verdict:[[:space:]*_]*PASS' "$VERDICT_FILE"; then
  HEADER="### Dynamo eval — ✅ PASS"
  RESULT=pass
else
  HEADER="### Dynamo eval — 🔧 needs revision"
  RESULT=fail
fi

post_comment "$MARKER
$HEADER

$VERDICT_BODY

---
*Automated read-only review against \`.dynamo/dynamo-rubric.toml\`. Address the
failing criteria above, then \`git commit\` and \`git push\` to re-run. All
criteria must pass to be accepted.*"

[ "$RESULT" = pass ] || { echo "eval verdict: FAIL" >&2; exit 1; }
echo "eval verdict: PASS"
