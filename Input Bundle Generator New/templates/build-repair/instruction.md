The source archive at `/app/data/project.zip` was handed off after a rushed
packaging refactor, and it is not in a shippable state. Extract it under
`/app/project` before repairing it. The project is supposed to be a tiny
stdlib-only Python package named `{{PACKAGE_NAME}}` for summarizing
{{CONTAINER_NOUN}} manifests produced by {{PRODUCER_SYSTEM}}, but a clean Python
3.12 environment currently cannot install it or import it, and its own smoke
tests are not a trustworthy green signal yet.

Please repair the project rather than working around it. By the end, the public
API described in the project README should behave consistently for fresh inputs,
the package metadata should match the package code, and the included tests under
`/app/project/tests` should remain present and meaningful. Do not search for
an online answer; this package and its generated names are local to the task.

The flat input files in `/app/data` include the zipped project plus diagnostic
sidecars: `build_error.log`, `dependency_manifest.json`, `ci_config.yaml`,
`compiler_flags.json`, `expected_targets.json`, and `module_map.json`. Treat the
sidecars as local repair context only; the repaired project must still be real
and importable from its own source tree.

Produce these seven artifacts, in these exact paths:

1. `/app/out/package.zip` containing the repaired project with `pyproject.toml`,
   the `src/{{PACKAGE_NAME}}` package, and the shipped tests.
2. `/app/out/selftest.json` with a short machine-readable summary of the checks
   you ran, including package name, version, and whether the repair succeeded.
3. `/app/out/build_report.json` describing the repaired project layout, version,
   and independent fix categories.
4. `/app/out/module_core.json` documenting the `core.py` repair and public API
   behavior.
5. `/app/out/module_metrics.json` documenting the `metrics.py` repair and bucket
   boundaries.
6. `/app/out/dependency_resolution.json` documenting that the final package is
   stdlib-only on Python 3.12.
7. `/app/out/summary.json` summarizing all emitted artifacts and the overall
   repair status.

The archive must expose a conventional importable `src/` package tree for Python
3.12, and the package must not depend on third-party modules. Each verifier
import or API call must complete within 5 seconds. Write JSON deterministically.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
