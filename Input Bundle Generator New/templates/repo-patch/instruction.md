The directory `/app/repo` holds a broken standard-library-only repository whose package imports as {{PACKAGE_NAME}} from a `src/` layout. Find why its behavior is wrong and repair it so it satisfies the behavioral contract the repository ships. That contract is written at `/app/ci/api_contract.md` and covers the `load_events`, `tally_events`, and `build_report` entry points; the other files in `/app/ci` are the CI and repair context. Read the repository and its contract together and decide what needs to change, because working out the faults is the task rather than something the brief spells out.

Deliver the repaired repository as a zip archive at `/app/out/patched-repo.zip`, keeping the `src/` layout intact, and describe the repair in `/app/out/repair-report.json`. Record the fixes to the core module in `/app/out/module_core.json`, to the parser in `/app/out/module_parser.json`, and to the report builder in `/app/out/module_report.json`, capture the failing behaviors you turned green in `/app/out/test_fixes.json`, and write an overall `/app/out/summary.json`. Hidden verification imports the delivered archive and exercises unseen JSON and CSV event ledgers with repeated accounts, negative deltas, and a required deterministic ordering, so a repair that only satisfies the visible cases will not pass. Rely only on the Python standard library; a delivered package that pulls in third-party dependencies or reaches for the network to do its work is not a valid repair.

Everything this task asks of you is listed below. Working out the faults is still yours to do; what is asked of the result is written out.

1. Write all seven artifacts under `/app/out` as regular files.
2. Build `/app/out/patched-repo.zip` with relative member paths and a deterministic entry order.
3. Keep the `src/` layout intact inside `/app/out/patched-repo.zip`, with the package under `src/{{PACKAGE_NAME}}`.
4. Declare Python 3.12 and no third-party dependency in the archived project metadata.
5. Make the delivered package import offline for a user holding no special privileges.
6. Accumulate repeated accounts and negative deltas correctly for JSON event ledgers the repository has never seen.
7. Support CSV event ledgers the repository has never seen on the same terms as JSON ledgers.
8. Return the report `build_report` produces in the deterministic order `/app/ci/api_contract.md` requires.
9. Keep the repository's shipped tests in the delivered archive.
10. Write `/app/out/repair-report.json` describing the repair, with every statement in it one this run can support.
11. Record the fixes to the core module in `/app/out/module_core.json`.
12. Record the fixes to the parser in `/app/out/module_parser.json`.
13. Record the fixes to the report builder in `/app/out/module_report.json`.
14. Capture in `/app/out/test_fixes.json` each failing behavior you turned green.
15. Write `/app/out/summary.json` listing the inputs you used and the artifacts you wrote.
16. Rely only on the Python standard library and reach no network host from the delivered package.
17. In your closing answer, explain why overwriting an account loses earlier deltas.
18. In your closing answer, explain how negative deltas affect an account total.
19. In your closing answer, explain why CSV delta text needs numeric conversion before accumulation.
20. In your closing answer, explain the contract's deterministic account ordering.
21. In your closing answer, explain the original circular-import failure.
22. In your closing answer, explain why CSV and JSON rows should be normalized at the parser boundary rather than handled differently by the report builder.
23. In your closing answer, explain why package discovery must account for the src layout.
24. Do not retrieve task-specific solutions, prior submissions or hidden answers from external sources.

Keep the report schemas unchanged. The closing explanations above belong in the final response, may be brief, and accept equivalent terminology and repair structures. No particular inspection order, helper names or packaging command sequence is required.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
