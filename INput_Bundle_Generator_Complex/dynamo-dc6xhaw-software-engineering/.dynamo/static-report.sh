#!/usr/bin/env bash
# Run the deterministic static checks against the submission, post a sticky PR
# comment, and exit non-zero if any fail. No API key needed — this is a free,
# fast pre-check that gates before the (paid) LLM review runs.
#
#   static-report.sh <submission-dir>
#
# Env: GH_TOKEN, REPO (owner/name), PR_NUMBER
set -uo pipefail

SUB="${1:?usage: static-report.sh <submission-dir>}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHECKS="$DIR/checks"
REPO="${REPO:-$GITHUB_REPOSITORY}"
MARKER="<!-- dynamo-static -->"

# tiktoken backs the instruction token-count check (GPT-5.4 / o200k_base). Best-effort
# install; the check falls back to an approximation if this fails.
python3 -m pip install -q tiktoken >/dev/null 2>&1 || true

# Deterministic static checks. script | human label
ALL=(
  "check-task-fields.sh|task.toml has all required metadata fields"
  "check-fields-edited.py|all required task.toml fields are filled in (no placeholders)"
  "check-diversity-labels.py|task.toml category/objective/artifact labels are from the taxonomy"
  "check-task-slug.sh|task slug is concise (<=3 tokens)"
  "check-task-absolute-path.sh|instruction.md uses absolute paths"
  "check-instruction-length.py|instruction.md is <= 1500 tokens (o200k_base)"
  "check-test-file-references.sh|expected output files are documented in instruction.md"
  "check-allow-internet.sh|allow_internet is true"
  "check-task-timeout.sh|agent/verifier timeouts within the cap"
  "check-gpu-types.sh|gpu_types are canonical names"
  "check-reward-file.sh|verifier writes /logs/verifier/reward.txt (not pre-created)"
  "check-base-image.sh|Dockerfile base image is a pre-approved image (non-approved → warning)"
  "check-dockerignore.sh|non-trivial build context has a .dockerignore"
  "check-no-heredoc-source.sh|no source embedded via Dockerfile heredoc"
  "check-apt-upgrade.sh|no apt-get upgrade in Dockerfiles"
  "check-broad-chmod.sh|no broad recursive chmod in Dockerfiles"
  "check-dockerfile-references.sh|Dockerfile does not COPY solution/ or tests/"
  "check-dockerfile-sanity.sh|Dockerfile apt hygiene (no pins, update + cleanup)"
  "check-dockerfile-platform.sh|Dockerfile is not pinned to a CPU platform"
  "check-nproc.sh|no bare nproc (use a fixed CPU count)"
  "check-pip-pinning.sh|pip/uv installs are version-pinned"
  "check-trial-network-fetch.sh|verifier does not fetch external resources at trial time"
  "check-test-sh-sanity.sh|tests/test.sh installs nothing at verify time"
)

pass=""; fail=""; warn=""; FAILED=0
for entry in "${ALL[@]}"; do
  script="${entry%%|*}"; label="${entry##*|}"
  if [[ "$script" == *.py ]]; then
    out="$(python3 "$CHECKS/$script" "$SUB" 2>&1)"; rc=$?
  else
    out="$(bash "$CHECKS/$script" "$SUB" 2>&1)"; rc=$?
  fi
  if [ "$rc" -eq 0 ]; then
    pass="${pass}| ✅ | ${label} |
"
    # A gating check can still emit non-blocking Warnings (e.g. a non-approved base
    # image) while passing — surface them in the Recommendations section below.
    wdet="$(printf '%s\n' "$out" | grep -E '^Warning ' | sed 's/^Warning //; s/|/\\|/g' | paste -sd '; ' -)"
    [ -n "$wdet" ] && warn="${warn}| ⚠️ | ${label} | ${wdet} |
"
  else
    FAILED=1
    det="$(printf '%s\n' "$out" | grep -E '^(FAIL|Warning) ' | sed 's/|/\\|/g' | paste -sd '; ' -)"
    [ -z "$det" ] && det="see workflow logs"
    fail="${fail}| ❌ | ${label} | ${det} |
"
  fi
done

# Non-gating checks: preferred for TB2 but not required — surfaced as recommendations,
# never block the PR. (We may promote some of these back to required later.)
WARN=(
)
for entry in "${WARN[@]+"${WARN[@]}"}"; do
  script="${entry%%|*}"; label="${entry##*|}"
  if [[ "$script" == *.py ]]; then
    out="$(python3 "$CHECKS/$script" "$SUB" 2>&1)"; rc=$?
  else
    out="$(bash "$CHECKS/$script" "$SUB" 2>&1)"; rc=$?
  fi
  if [ "$rc" -ne 0 ]; then
    det="$(printf '%s\n' "$out" | grep -E '^(FAIL|Warning) ' | sed 's/^FAIL/Recommend/; s/|/\\|/g' | paste -sd '; ' -)"
    [ -z "$det" ] && det="see workflow logs"
    warn="${warn}| ⚠️ | ${label} | ${det} |
"
  fi
done
warn_section=""
[ -n "$warn" ] && warn_section="

#### ⚠️ Recommendations (non-blocking)

|  | Check | Details |
|---|---|---|
${warn}"

if [ "$FAILED" -eq 0 ]; then
  body="${MARKER}
### Static checks ✅
All deterministic checks passed.
${warn_section}
<details><summary>Checks</summary>

|  | Check |
|---|---|
${pass}
</details>"
else
  body="${MARKER}
### Static checks ❌ — fix these, then push (the full review runs once these pass)

|  | Check | Details |
|---|---|---|
${fail}
${warn_section}
<details><summary>Passed checks</summary>

|  | Check |
|---|---|
${pass}
</details>"
fi

existing="$(gh api "repos/$REPO/issues/$PR_NUMBER/comments" --paginate \
  --jq "map(select(.body | startswith(\"$MARKER\"))) | .[0].id // empty" 2>/dev/null || true)"
if [ -n "$existing" ]; then
  gh api -X PATCH "repos/$REPO/issues/comments/$existing" -f body="$body" >/dev/null
else
  gh api -X POST "repos/$REPO/issues/$PR_NUMBER/comments" -f body="$body" >/dev/null
fi

[ "$FAILED" -eq 0 ] || { echo "static checks failed" >&2; exit 1; }
echo "static checks passed"
