The archive `/app/data/service.zip` contains a deterministic local simulator and
client for a {{FORMAT_TAG}} {{CONTAINER_NOUN}} control service. Extract it under
`/app/service`, start the simulator on localhost, and drive it through real CLI
and HTTP API interactions. The task is entirely offline; do not contact external
network hosts.

Use the local operation plan in the extracted files to bring the service to its
intended final state. At least one state-changing operation must go through the
provided CLI and at least one distinct state-changing operation must go through
the HTTP API directly. Then write `/app/out/final_state.json` as a flat JSON
snapshot of the resulting service state, and write `/app/out/report.json` as a
deterministic report containing the ordered interactions you performed.

Use only standard-library tooling and local files. Do not include credentials or
secrets, and make the final artifacts deterministic across repeated runs.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
