The flat input directory `/app/data` contains seven local inputs:

- `service.zip`: deterministic simulator, client CLI, and operation plan.
- `api_contract.md`: local HTTP endpoints and accepted state operations.
- `sample_requests.jsonl`: representative CLI/API state transitions.
- `expected_schema.json`: required top-level fields for output artifacts.
- `seed_config.json`: generated service labels and localhost port.
- `scenarios.jsonl`: scenario names for the per-key result artifacts.
- `auth_policy.json`: offline localhost-only channel policy.

Extract `/app/data/service.zip` under `/app/service`, start the simulator on
localhost, and drive it through real CLI and HTTP API interactions. The task is
entirely offline; do not contact external network hosts.

Use the local operation plan in the extracted files to bring the service to its
intended final state. At least one state-changing operation must go through the
provided CLI and at least one distinct state-changing operation must go through
the HTTP API directly. Then write all of these deterministic JSON artifacts:

1. `/app/out/final_state.json`: flat snapshot of the resulting service state.
2. `/app/out/report.json`: ordered CLI/API interactions plus final-state hash.
3. `/app/out/scenario_alpha.json`: alpha scenario result and source channels.
4. `/app/out/scenario_beta.json`: beta scenario result and source channels.
5. `/app/out/scenario_mode.json`: mode-code scenario result and source channels.
6. `/app/out/transcript_summary.json`: compact transcript signature summary.
7. `/app/out/summary.json`: delivered artifact list, input list, scenarios, and state hash.

Use only standard-library tooling and local files. Do not include credentials or
secrets, and make the final artifacts deterministic across repeated runs.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
