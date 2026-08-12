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

The task is an offline service-interaction exercise. The agent receives a small
Python HTTP simulator and client CLI that must be run locally. The final state is
not present as an answer file; it is obtained by executing a generated operation
plan through a mix of CLI and direct API calls.

The hidden verifier re-derives the expected seeded state from `{{EVAL_SEED}}` and
checks the transcript, so static JSON fabrication or single-channel interaction
earns only partial credit.

## Solution explanation

The oracle extracts the simulator, starts it on `127.0.0.1`, waits for `/health`,
applies seed-derived operations through both `client.py` and direct `urllib`
requests, snapshots `/state`, and writes deterministic flat final-state and
report artifacts with a canonical trailer.

## Verification explanation

`tests/test_output.py` declares 13 tests (9 positive summing to 33, four
negative summing to -18). Positive tests cover artifact existence, flat state,
hidden plan correctness, mixed CLI/API transcript evidence, operation ordering,
canonical trailer, offline-safe content, report/state
checksum consistency, and bounded regular artifacts. Negative tests target
hidden verifier seed disclosure, fake transcripts without mixed real interaction,
external network targets, and nested or nondeterministic state.

## Measured scores

oracle: 1.000
nop: -0.152
state-only estimate: ~0.35
cli-only estimate: ~0.55
Opus 4.8 target: <0.60

## Additional Notes

- The service binds to localhost only and uses stdlib `http.server` plus
  `urllib.request`.
