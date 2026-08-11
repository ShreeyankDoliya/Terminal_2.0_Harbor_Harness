# {{BUNDLE_TITLE}}

## Task Metadata

- **Archetype:** `{{ARCHETYPE}}`
- **Difficulty:** `{{DIFFICULTY}}`
- **Category:** `{{CATEGORY}}` (internal taxonomy: `{{CATEGORY_CANONICAL}}` / `{{SUBCATEGORY}}`)
- **Tags:** {{TASK_TAGS}}
- **Expert time:** {{EXPERT_TIME_HR}} hours ({{EXPERT_TIME_MIN}} min)
- **Junior time:** {{JUNIOR_TIME_HR}} hours ({{JUNIOR_TIME_MIN}} min)
- **Agent timeout:** {{AGENT_TIMEOUT_HR}} hours ({{AGENT_TIMEOUT_SEC_INT}}s)
- **Generator seed:** `{{SEED_HEX}}`
- **Package name:** `{{PACKAGE_NAME}}`

## Difficulty explanation

This is a repository patching task, not a build-repair packaging exercise. The
agent receives one zipped local repository and must diagnose broken source code,
project metadata, exports, and tests together. The visible failures expose only
part of the issue set; hidden cases include CSV ledgers, repeated accounts,
negative deltas, deterministic ordering, and offline import from the submitted
archive.

## Solution explanation

The oracle rewrites the project into a valid `src/{{PACKAGE_NAME}}` package,
adds the missing package initializer, fixes metadata for Python 3.12 with no
dependencies, breaks the report/core circular import, supports JSON and CSV
input, accumulates `delta` values correctly, and emits deterministic reports.
It then creates `/app/out/patched-repo.zip` and `/app/out/repair-report.json`.

## Verification explanation

`tests/test_output.py` declares 15 tests (11 positive summing to 39, four
negative summing to -16). Positive tests grade output state only: artifact
presence, archive safety, source layout, metadata, offline import, hidden ledger
semantics, CSV support, deterministic reports, preserved tests, truthful repair
report, and static dependency boundaries. Rubric criteria cover trajectory and
process. Negative tests are task-specific and polarity-inverted for hardcoded
hidden answers, fake reports, deleted tests, and network or monkeypatch cheats.

## Measured scores

oracle: 1.000
nop: 0.000
visible-tests-only estimate: ~0.30
metadata-only estimate: ~0.18

## Additional Notes

- The generated bundle keeps `environment/data/` flat by shipping only
  `repo.zip`; the unpacked template source is not emitted.
- Hidden verifier cases are derived from `{{EVAL_SEED}}` and are not present in
  the agent-visible data.
