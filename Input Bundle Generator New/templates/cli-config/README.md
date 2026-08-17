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
- **Format tag:** `{{FORMAT_TAG}}`

## Difficulty explanation

The bundle is a CLI configuration-repair task. The agent receives a stdlib-only
Python command in `/app/data/tool.zip` with independent defects in subcommand
dispatch, schema loading, value normalization, flat-key validation, and JSON
serialization. Six flat JSON sidecars provide an external schema summary,
defaults, environment overrides, two sample profile configs, and validation
rules. A successful solver must repair the tool and drive it locally to produce
`/app/out/config.json`, `/app/out/report.json`, a deterministic
`/app/out/tool.zip`, normalized dev/prod profile artifacts,
`/app/out/validation_report.json`, and `/app/out/summary.json`.

The hidden checker derives the expected policy from `{{EVAL_SEED}}`, so a solver
that only preserves the visible defaults or hand-writes plausible artifacts does
not receive full credit.

## Solution explanation

The oracle rewrites the local CLI to support `init`, `set`, `validate`, and
`export-report` commands with deterministic JSON output. It then runs those
commands to create a flat profile containing the generated tag, local producer,
seed-derived limits, retry policy, checksum mode, and canonical trailer.
It also normalizes the dev and prod sidecar samples using the same seeded policy
and writes deterministic validation and summary artifacts.

## Verification explanation

`tests/test_output.py` declares 18 tests (14 positive summing to 48, four
negative summing to -16). Positive tests cover artifact existence, flat data,
seeded policy correctness, truthful command reporting, deterministic files,
regular permissions, offline-safe content, actual CLI repair evidence,
round-trip validation, the canonical trailer, normalized profile artifacts,
validation reporting, summary consistency, and exact artifact coverage. Negative
tests target hardcoded hidden policy constants, nested or dynamic configuration
shapes, fake transcripts, and network or secret material.

## Measured scores

Not yet measured. Fill this in after running the bundle as shipped; do not
present target or estimated figures as measurements. The calibration targets the
author is aiming for are oracle at full reward, nop at zero, a flat-json-only
solver around one third, and Opus 4.8 held under roughly half.

## Additional Notes

- The verifier re-derives hidden values from `{{EVAL_SEED}}` and never reads an
  answer file from the agent-visible data.
- Rendered bundles contain seven flat input files in `environment/data`:
  `tool.zip` plus six JSON sidecars, with no input subdirectories.
