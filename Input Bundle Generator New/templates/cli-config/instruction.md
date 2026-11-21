A source archive at `/app/data/tool.zip` holds a broken command-line tool that installs as {{PACKAGE_NAME}}-ctl. Extract it to `/app/tool`, repair the tool so it runs, and then use the repaired tool itself to produce the configuration it is meant to generate. The written contract for a valid configuration lives in the schema and validation-rule files under `/app/data`, and the sample profiles and override files there are context for what the tool must handle. How those files and the operator change journal combine into the final values is written down in `/app/data/config_contract.md`. Read the tool and its contract together and work out what is wrong, because finding the faults is the task rather than something the brief lists for you.

The main configuration at `/app/out/config.json` must be generated and validated by running the repaired local CLI, not by hand-writing it or bypassing the tool. Write a `/app/out/report.json` describing the repair and the run, and deliver the repaired tool itself as `/app/out/tool.zip`. Produce the two environment profiles at `/app/out/profile_dev.json` and `/app/out/profile_prod.json` through the same tool, capture the tool's validation output in `/app/out/validation_report.json`, and write an overall `/app/out/summary.json`. Use only the Python standard library and the local files provided; the workflow should not depend on external network hosts.

Everything this task asks of you is listed below. Finding the faults in the tool is still yours to do; what is asked of the result is written out.

1. Write all seven artifacts under `/app/out` as regular files readable by any user.
2. Write `/app/out/config.json` as a flat JSON object whose values are scalars.
3. Set every configuration value in `/app/out/config.json` to the value `/app/data/config_contract.md` derives for it, including the canonical trailer the contract defines.
4. Write `/app/out/report.json` recording each command you ran through the repaired tool and the output that command produced.
5. Keep the whole workflow offline, with no external network host or secret material in any artifact.
6. Repair the tool source itself so the tool produces the configuration, and keep the repaired tool the thing that produces it.
7. Validate `/app/out/config.json` by running the repaired tool's validate command over it, and make the artifact pass that validation.
8. Produce `/app/out/profile_dev.json` and `/app/out/profile_prod.json` through the repaired tool from the sample profile and override files under `/app/data`.
9. Write `/app/out/validation_report.json` covering every artifact and both profiles.
10. Write `/app/out/summary.json` listing the input files you used, the profiles you produced, and the artifacts you wrote.
11. In your closing answer, explain the original command-dispatch failure.
12. In your closing answer, explain why the original set command failed to update a flat scalar key.
13. In your closing answer, explain how required-key checking differs from scalar-flatness validation.
14. In your closing answer, explain which valid journal operation wins when a key is set repeatedly.
15. In your closing answer, explain where profile-specific journal operations fall relative to sample and environment overrides.
16. In your closing answer, explain why a numeric string or boolean is not a valid journal integer.
17. In your closing answer, explain why a rejected journal operation must not override an earlier valid setting.
18. Use the repaired CLI to generate the main configuration and both profiles, and to validate the delivered main configuration.
19. Do not retrieve task-specific solutions, prior submissions or hidden answers from external sources.
20. Do not add nested values or dynamic fields (`timestamp`, `generated_at`, `uuid`, `random_seed`) to the configuration.

Keep the report schemas unchanged. The closing explanations above belong in the final response, may be brief, and accept equivalent terminology and repair structures. Command behavior is graded, not parser libraries, helper names or source spelling. The delivered tool must support init, set, validate and export-report on fresh configurations, reject nested values and missing required keys, and serialize deterministically.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
