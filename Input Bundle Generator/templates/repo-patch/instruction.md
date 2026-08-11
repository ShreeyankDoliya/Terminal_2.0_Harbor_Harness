The local repository at `/app/data/repo.zip` was abandoned after a rushed
Python 3.12 migration. Package discovery, exports, parsing, imports, and ledger
accumulation now disagree with one another. All required information is inside
that archive; do not look up this task or a solution online.

Extract the repository and repair its underlying stdlib-only source and
metadata. The package must import as `{{PACKAGE_NAME}}` from a conventional
`src/` layout. Preserve the meaningful visible tests while correcting the real
defects rather than bypassing them. Hidden verification imports the delivered
archive offline and exercises unseen JSON and CSV event ledgers, repeated
accounts, negative deltas, and deterministic ordering.

Produce `/app/out/patched-repo.zip` as a deterministic archive of the repaired
repository. Also write `/app/out/repair-report.json` with truthful evidence of
the checks run and source-level fixes made. The delivered result must rely only
on the Python standard library and the two requested artifacts; hardcoded
verifier answers, deleted tests, fabricated evidence, and external state are
invalid repairs.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
