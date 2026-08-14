The archive `/app/data/tool.zip` contains a broken local Python CLI named
`{{PACKAGE_NAME}}-ctl`. Extract it under `/app/tool`, repair the CLI itself, and
use it to produce the requested configuration. The tool is intentionally local
to this task; do not look for an online package or service.

The flat input files in `/app/data` are:

- `/app/data/tool.zip`: the broken CLI and its bundled schema.
- `/app/data/config_schema.json`: the external schema summary for required keys.
- `/app/data/defaults.json`: base scalar defaults for normalized configs.
- `/app/data/env_overrides.json`: per-profile retry and timeout adjustments.
- `/app/data/sample_config_dev.json`: the dev profile input sample.
- `/app/data/sample_config_prod.json`: the prod profile input sample.
- `/app/data/validation_rules.json`: required profile and artifact checks.

Deliver exactly these seven artifacts, in these paths:

1. `/app/out/config.json`: a single flat JSON object whose keys and scalar values
   configure the {{FORMAT_TAG}} profile for {{PRODUCER_SYSTEM}}
   {{CONTAINER_NOUN}} handling.
2. `/app/out/report.json`: a deterministic machine-readable report of the
   repaired CLI commands you ran and their results.
3. `/app/out/tool.zip`: the repaired CLI and schema, packaged so the verifier can
   execute the same tool in its separate environment.
4. `/app/out/profile_dev.json`: the normalized dev profile derived from the flat
   sidecar inputs and hidden seeded policy.
5. `/app/out/profile_prod.json`: the normalized prod profile derived from the
   flat sidecar inputs and hidden seeded policy.
6. `/app/out/validation_report.json`: deterministic checks for the main config,
   sidecar profiles, required artifacts, and flat scalar shape.
7. `/app/out/summary.json`: a compact deterministic summary of inputs consumed,
   artifacts produced, profile names, and the canonical trailer.

The main configuration must be generated and validated through the local CLI
after your repair, not by bypassing the tool. Use the sidecar files to derive the
per-profile artifacts and validation summary.

Use only the Python standard library and local files. Do not contact external
network endpoints, do not add credentials or secrets, and keep every emitted JSON
file deterministic across repeated runs.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
