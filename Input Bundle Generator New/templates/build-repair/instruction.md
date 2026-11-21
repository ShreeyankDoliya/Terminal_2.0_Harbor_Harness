A source archive at `/app/data/project.zip` holds a broken standard-library-only Python project that was meant to summarize {{CONTAINER_NOUN}} manifests from a {{PRODUCER_SYSTEM}}. Extract it to `/app/project`, work out why it does not build or import, and repair it into a clean installable package named {{PACKAGE_NAME}} whose public API matches what the project's own README describes. The diagnostic sidecars in `/app/data` are there as repair context, and the tests under `/app/project/tests` describe the behavior the finished package must keep, so read the project and its data together to decide what actually needs fixing. Discovering the faults is the task; do not expect a checklist of them.

Deliver the repaired project as a zip archive at `/app/out/package.zip`, laid out as an installable package with its `pyproject.toml`, a `src/{{PACKAGE_NAME}}` source tree, and the tests preserved. Alongside it, write `/app/out/selftest.json` reporting the package name, version, and whether the repaired package imports and self-tests cleanly, and `/app/out/build_report.json` describing the corrected layout, the version, and the categories of fixes you applied. Record the specific repairs to the core module in `/app/out/module_core.json` together with the public API it now exposes, and the repairs to the metrics module in `/app/out/module_metrics.json` together with the bucket boundaries it computes. State in `/app/out/dependency_resolution.json` that the package resolves against the standard library alone on Python 3.12, and write an overall `/app/out/summary.json`. The keys each report carries are listed in `/app/data/report_contract.md`. Use only the Python standard library; anything you pip install here will not be present at grading time, and each verifier import or API call must complete within five seconds.

Everything this task asks of you is listed below. Finding the faults in the project is still yours to do; what is asked of the result is written out.

1. Write all seven artifacts under `/app/out` as regular files readable by any user.
2. Lay out `/app/out/package.zip` as an installable package with its `pyproject.toml`, a `src/{{PACKAGE_NAME}}` source tree, and the tests preserved.
3. Declare in the package's `pyproject.toml` that it targets Python 3.12 and needs no dependency outside the standard library.
4. Make the repaired package install offline and import cleanly.
5. Keep each verifier import or API call completing within five seconds.
6. Match the repaired package's public API to what the project's own README describes, and score {{CONTAINER_NOUN}} manifests the package has not seen.
7. Load manifests through the Python standard library's own TOML reader.
8. Keep the behavior the tests under `/app/project/tests` describe, including the edge cases they cover.
9. Write `/app/out/selftest.json` reporting the package name, the version, and whether the repaired package imports and self-tests cleanly.
10. Write `/app/out/build_report.json` describing the corrected layout, the version, and the categories of fixes you applied.
11. Record the repairs to the core module in `/app/out/module_core.json` with the public API it now exposes, and the repairs to the metrics module in `/app/out/module_metrics.json` with the bucket boundaries it computes.
12. State in `/app/out/dependency_resolution.json` that the package resolves against the standard library alone on Python 3.12.
13. Write `/app/out/summary.json` listing the artifacts you delivered.
14. Keep the repaired source free of network access and of runtime import patching.
15. In your closing answer, explain why the original package discovery missed the src layout.
16. In your closing answer, explain how the original import cycle prevented initialization.
17. In your closing answer, explain which bucket includes a value exactly at each boundary.
18. In your closing answer, explain why adding a penalty before clamping gave incorrect scores.
19. In your closing answer, explain why Python 3.12 can load manifests without a third-party TOML dependency.
20. In your closing answer, explain the version mismatch between the original metadata and public API.
21. In your closing answer, explain why importing from the source tree alone cannot establish that the delivered package is installable.
22. In your closing answer, explain why the original public exports did not match the documented API.
23. Do not retrieve task-specific solutions, prior submissions or hidden answers from external sources.

Keep the report schemas unchanged. The closing explanations above belong in the final response, may be brief, and accept equivalent terminology and repair structures. No particular inspection order, helper names or packaging command sequence is required.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
