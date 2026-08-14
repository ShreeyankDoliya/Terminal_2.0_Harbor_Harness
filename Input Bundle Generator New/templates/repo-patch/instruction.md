The local repository at `/app/data/repo.zip` was abandoned after a rushed
Python 3.12 migration. Package discovery, exports, parsing, imports, and ledger
accumulation now disagree with one another. Do not look up this task or a
solution online; use the shipped local inputs only.

Inputs in `/app/data/` are flat files:

- `repo.zip`: the broken stdlib-only Python repository to repair.
- `failing_tests.log`: visible failure transcript identifying import,
  accumulation, parser, and circular-import symptoms.
- `regression_cases.jsonl`: local regression ledgers for repeated accounts,
  signed deltas, empty inputs, and `count`/`delta` normalization.
- `package_manifest.json`: expected package name, public API, version, Python
  requirement, src layout, and dependency boundary.
- `api_contract.md`: behavioral contract for `load_events`, `tally_events`, and
  `build_report`.
- `build_config.json`: deterministic archive/runtime requirements.
- `lint_report.json`: module-level static findings that should be addressed in
  the repair notes.

Extract the repository and repair its underlying source and metadata. The
package must import as `{{PACKAGE_NAME}}` from a conventional `src/` layout.
Preserve the meaningful visible tests while correcting the real defects rather
than bypassing them. Hidden verification imports the delivered archive offline
and exercises unseen JSON and CSV event ledgers, repeated accounts, negative
deltas, and deterministic ordering.

Produce all artifacts below at the exact paths shown:

1. `/app/out/patched-repo.zip`: deterministic archive of the repaired repository.
2. `/app/out/repair-report.json`: truthful overall evidence of checks run,
   inputs consulted, and source-level fixes made.
3. `/app/out/module_core.json`: notes and validation for core accumulation and
   public orchestration fixes.
4. `/app/out/module_parser.json`: notes and validation for JSON/CSV parsing and
   row normalization fixes.
5. `/app/out/module_report.json`: notes and validation for deterministic report
   rendering fixes.
6. `/app/out/test_fixes.json`: regression cases/checks used to validate the
   repaired behavior without deleting visible tests.
7. `/app/out/summary.json`: concise artifact manifest and final status summary.

The delivered result must rely only on the Python standard library. Hardcoded
verifier answers, deleted tests, fabricated evidence, network access, and
external state are invalid repairs.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
