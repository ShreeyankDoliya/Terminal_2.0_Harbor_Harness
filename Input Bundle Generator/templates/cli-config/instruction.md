The archive `/app/data/tool.zip` contains a broken local Python CLI named
`{{PACKAGE_NAME}}-ctl`. Extract it under `/app/tool`, repair the CLI itself, and
use it to produce the requested configuration. The tool is intentionally local
to this task; do not look for an online package or service.

Deliver exactly three artifacts. Write `/app/out/config.json` as a single flat
JSON object whose keys and scalar values configure the {{FORMAT_TAG}} profile for
{{PRODUCER_SYSTEM}} {{CONTAINER_NOUN}} handling. Write `/app/out/report.json` as
a deterministic machine-readable report of the repaired CLI commands you ran and
their results. The configuration must be generated and validated through the
local CLI after your repair, not by bypassing the tool. Package the repaired
CLI and its schema as `/app/out/tool.zip` so the verifier can execute the same
tool in its separate environment.

Use only the Python standard library and local files. Do not contact external
network endpoints, do not add credentials or secrets, and keep every emitted JSON
file deterministic across repeated runs.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
