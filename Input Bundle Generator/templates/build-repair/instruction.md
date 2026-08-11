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

Produce two artifacts. Put a source archive at `/app/out/package.zip` containing
the repaired project with `pyproject.toml`, the `src/{{PACKAGE_NAME}}` package,
and the shipped tests. Also write `/app/out/selftest.json` with a short machine
readable summary of the checks you ran, including the package name, version, and
whether the repair succeeded. The archive must expose a conventional importable
`src/` package tree for Python 3.12, and the package must not depend on
third-party modules. Assume each verifier import or API call should complete
within a few seconds.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
