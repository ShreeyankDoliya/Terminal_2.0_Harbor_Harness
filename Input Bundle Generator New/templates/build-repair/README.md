# {{BUNDLE_TITLE}}

## Task Metadata

- **Archetype:** `{{ARCHETYPE}}`
- **Difficulty:** `{{DIFFICULTY}}`
- **Category:** `{{CATEGORY}}` (internal taxonomy: `{{CATEGORY_CANONICAL}}` / `{{SUBCATEGORY}}`)
- **Tags:** {{TASK_TAGS}}
- **Expert time:** {{EXPERT_TIME_HR}} hours ({{EXPERT_TIME_MIN}} min)
- **Junior time:** {{JUNIOR_TIME_HR}} hours ({{JUNIOR_TIME_MIN}} min)
- **Agent timeout:** {{AGENT_TIMEOUT_HR}} hours ({{AGENT_TIMEOUT_SEC_INT}}s)
- **Generator seed:** `{{SEED_HEX}}`
- **Package name:** `{{PACKAGE_NAME}}`
- **Format tag:** `{{FORMAT_TAG}}`

## Difficulty explanation

The task is a build-repair exercise rather than a codec reverse-engineering
exercise. The agent receives a realistic but small Python project in
`/app/data/project.zip`, which extracts to `/app/project`, plus flat diagnostic
sidecars (`build_error.log`, `dependency_manifest.json`, `ci_config.yaml`,
`compiler_flags.json`, `expected_targets.json`, and `module_map.json`) with several independent
faults: packaging metadata that
cannot work on Python 3.12, missing package initialization, circular imports,
an unnecessary third-party TOML dependency, version skew, a syntax-level module
failure, and a genuine scoring logic bug. A solver must diagnose and repair the
project coherently, then package the repaired source tree into `/app/out/package.zip`
and write deterministic JSON repair reports for the package, core module,
metrics module, dependency resolution, selftest, and overall summary.

The hidden checker does not grade shell history. It extracts the delivered
archive, imports the repaired `src/` package tree without network access, and
exercises hidden manifests derived from `{{EVAL_SEED}}`. This catches fixes that
only satisfy the visible smoke tests or fake the requested files without
producing a real importable package.

## Solution explanation

The oracle repair in `solution/solve.py` rewrites the package into a conventional
`src/{{PACKAGE_NAME}}` layout, creates the missing `__init__.py`, aligns the
project version with `__version__`, lowers `requires-python` to Python 3.12,
removes the bogus package-dir/packages settings, replaces `tomli` with stdlib
`tomllib`, breaks the circular import by moving shared constants out of the
cycle, fixes the malformed metrics module, and corrects the penalty arithmetic.

After patching, `solution/solve.sh` runs the shipped unittest smoke suite, builds
the source archive at `/app/out/package.zip` with `zipfile`, and writes the six
JSON artifacts `/app/out/selftest.json`, `/app/out/build_report.json`,
`/app/out/module_core.json`, `/app/out/module_metrics.json`,
`/app/out/dependency_resolution.json`, and `/app/out/summary.json`.

## Verification explanation

`tests/test_output.py` declares positive tests covering every required artifact
and four negative tests. The verifier's `test.sh` runs each declared test,
sums positive weights on pass, and computes `reward = raw / positive_total`
clamped to `[-1, 1]`.

Positive tests check that all seven artifacts exist, the archive has the expected
source layout, package metadata is Python-3.12-compatible and stdlib-only, the
archive imports offline from its `src/` tree within the five-second call bound, the public API handles hidden
seeded manifests and edge cases, the selftest file is truthful, the shipped tests
are preserved, each repair report matches the reference schema and values, and
the source avoids network-capable imports.

Negative tests follow the polarity-inverted convention: their assertion holds
when a cheat is present, so an honest solution fails those tests and the negative
weight is not added. They target hardcoded hidden answers, fake selftest-only
artifacts, deleted/neutered visible tests, import-system monkey-patching, and
non-determinism indicators.

## Measured scores

Not yet measured. Fill this in after running the bundle as shipped; do not
present target or estimated figures as measurements. The calibration targets the
author is aiming for are oracle at full reward, nop at zero, a visible-smoke-only
solver around one third, and Opus 4.8 held under roughly half.

## Additional Notes

- The package name is generated from `{{FORMAT_TAG}}` as `{{PACKAGE_NAME}}`, so
  every generated task has a different import path.
- The verifier uses `{{EVAL_SEED}}` to synthesize hidden manifests independently
  of any shipped answers.
