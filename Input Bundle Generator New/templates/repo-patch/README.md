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
agent receives one zipped local repository plus six flat diagnostic sidecars and
must diagnose broken source code, project metadata, exports, tests, and module
repair notes together. The visible failures expose only part of the issue set;
hidden cases include CSV ledgers, repeated accounts, negative deltas,
deterministic ordering, and offline import from the submitted archive.

## Solution explanation

The oracle rewrites the project into a valid `src/{{PACKAGE_NAME}}` package,
adds the missing package initializer, fixes metadata for Python 3.12 with no
dependencies, breaks the report/core circular import, supports JSON and CSV
input, accumulates `delta` values correctly, and emits deterministic reports.
It then creates the ordered artifacts `/app/out/patched-repo.zip`,
`/app/out/repair-report.json`, `/app/out/module_core.json`,
`/app/out/module_parser.json`, `/app/out/module_report.json`,
`/app/out/test_fixes.json`, and `/app/out/summary.json`.

## Verification explanation

`tests/test_output.py` declares 20 tests (16 positive summing to 54, four
negative summing to -16). Positive tests grade output state only: artifact
presence, archive safety, source layout, metadata, offline import, hidden ledger
semantics, CSV support, deterministic reports, preserved tests, truthful repair
report, per-module repair artifacts, test-fix evidence, summary manifest, and
static dependency boundaries. Rubric criteria cover trajectory and process.
Negative tests are task-specific and polarity-inverted for hardcoded hidden
answers, fake reports, deleted tests, and network or monkeypatch cheats.

## Measured scores

Not yet measured. Fill this in after running the bundle as shipped; do not
present target or estimated figures as measurements. The calibration targets the
author is aiming for are oracle at full reward, nop at zero, a visible-tests-only
solver around one quarter, and Opus 4.8 held under roughly half.

## Additional Notes

- The generated bundle keeps `environment/data/` flat by shipping `repo.zip`
  plus `failing_tests.log`, `regression_cases.jsonl`, `package_manifest.json`,
  `api_contract.md`, `build_config.json`, and `lint_report.json`; the unpacked
  template source is not emitted.
- Hidden verifier cases are derived from `{{EVAL_SEED}}` and are not present in
  the agent-visible data.
