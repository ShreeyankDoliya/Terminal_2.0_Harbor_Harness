The directory `/app/service` holds a local service simulator and a client CLI. Start the simulator from `/app/service` on its localhost port and drive it to the required end state through both of its channels, making at least one state change through the client CLI and at least one through its HTTP API. The written contract at `/app/data/api_contract.md` describes the local endpoints, the state operations, and the response shapes, and the other files under `/app/data` carry the recorded request log and its approvals, scenarios, expected fields, seed configuration, and channel policy the run must honor. Read the contract and those files together and decide how to reach the end state, because working that out is the task.

Capture the resulting service state in `/app/out/final_state.json` and an account of the run in `/app/out/report.json`. Record each required scenario in `/app/out/scenario_alpha.json`, `/app/out/scenario_beta.json`, and `/app/out/scenario_mode.json`, summarize the request-and-response transcript in `/app/out/transcript_summary.json`, and write an overall `/app/out/summary.json`. Use only standard-library tooling, the local files provided, and the localhost simulator; do not depend on external network hosts.

Everything this task asks of you is listed below. Working out how to reach the end state is still yours to do; what is asked of the result is written out.

1. Write all seven artifacts under `/app/out` as regular files of bounded size.
2. Write `/app/out/final_state.json` as a flat JSON object whose values are scalars. Do not include `timestamp`, `generated_at`, `uuid`, or `random_seed` fields in the final state.
3. Set every value in `/app/out/final_state.json` to the state the recorded request log and its approvals require.
4. Record in `/app/out/report.json` each state change you made through the client CLI and each one you made through the HTTP API.
5. Record the exchanges in `/app/out/report.json` in the order the run performed them.
6. Include in `/app/out/final_state.json` the canonical trailer `/app/data/api_contract.md` defines.
7. Keep the whole run offline, with no external network host and no credential material in any artifact.
8. Carry in `/app/out/report.json` a checksum that matches the delivered end state by the contract's rule.
9. Write `/app/out/scenario_alpha.json` holding the result `/app/data/scenarios.json` defines for that scenario.
10. Write `/app/out/scenario_beta.json` holding the result `/app/data/scenarios.json` defines for that scenario.
11. Write `/app/out/scenario_mode.json` holding the result `/app/data/scenarios.json` defines for that scenario.
12. Summarize in `/app/out/transcript_summary.json` the same exchanges `/app/out/report.json` records.
13. Write `/app/out/summary.json` listing the input files you used, the artifacts you wrote, and the end-state hash.
14. In your closing answer, explain which approval status makes a request replayable.
15. In your closing answer, explain which replayable request survives a duplicate idempotency key.
16. In your closing answer, explain how the client CLI reaches the same state-transition endpoint as direct API calls.
17. In your closing answer, explain why replay order matters when add and multiply operations share a key.
18. In your closing answer, explain where the two closing bonus calls fall relative to approved-history replay.
19. Fetch the final snapshot from the running simulator with `GET /state` after the last required operation and use that response for the simulator-owned fields in `/app/out/final_state.json`.
20. Start the local simulator and reach the required state using both the provided CLI and direct HTTP API for state changes during this session.
21. Do not retrieve task-specific solutions, prior submissions or hidden answers from external sources.

Keep the report schemas unchanged. The closing explanations above belong in the final response, may be brief, and accept equivalent terminology. Use the contract's replay order, but no particular inspection order or API-client implementation is required.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
