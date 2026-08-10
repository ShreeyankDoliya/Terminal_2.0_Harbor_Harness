# software-engineering-nimble-atlas-3527ca

Terminal-Bench 2 style task in which the agent parses a directory of
Apache-style access logs and emits a JSON report summarising each log.

## Task Metadata

| Field | Value |
|---|---|
| Task name | `terminal-tasks/software-engineering-nimble-atlas-3527ca` |
| Category | Software |
| Difficulty | easy |
| Artifact | `/app/report.json` (config-file) |
| Agent timeout | 1800 seconds |
| Verifier timeout | 900 seconds |
| Allow internet | true |
| Expert time estimate | 30 minutes |
| Junior time estimate | 90 minutes |
| Keywords | log-parsing, text-processing, json-output, python, harbor |

## Difficulty explanation

The task is easy for anyone comfortable with basic Python text
processing. The log format is standard Apache combined-log-style
so a single regex plus a Counter is enough. The only subtlety is the
tie-break rule for top_path (first-seen wins on ties) and the fact
that unique_ips is defined by "first whitespace token" rather than
by IP-shape validation. All shipped sample_*.log files come with
matching sample_*.json reference answers, so the agent can self-check
during development.

## Solution explanation

The reference oracle (solution/solve.py) iterates every /app/data/*.log
file, splits it into non-empty lines, extracts the first whitespace
token into an IP set, and applies the regex "(?:GET|POST|PUT|DELETE|
HEAD|PATCH) (\S+) " to every line to count paths and record their
first-seen line number. On ties for max count, the path with the
smallest first-seen index wins. The output is written to
/app/report.json as a top-level JSON object keyed by log basename.

## Verification explanation

The verifier (tests/test.sh) executes the pytest-style checks defined
in tests/test_output.py using weights from tests/test_weights.json. It
enforces a bijection between test names and weights, then grades each
test by importing test_output and calling the function. Passing tests
add their weight to raw; positive weights also contribute to
positive_total. The final reward is raw / positive_total clamped to
[-1.0, 1.0] and written to /logs/verifier/reward.json,
/logs/verifier/reward.txt, and /logs/verifier/ctrf.json. Positive tests
cover file presence, shape, key parity, sample-answer equality, tie-break
correctness, and field-file generalisation; negative-weight cheat tests
fire on hardcoded-answer, filename-dependent, blind-sample-consult, and
non-deterministic-output patterns.

## Measured scores

| Agent | Reward |
|---|---|
| `oracle` (runs `solution/solve.sh`) | `oracle: 1.000` |
| `nop` (writes nothing) | `nop: 0.000` |

Reproduce locally:

```bash
harbor run --path /path/to/software-engineering-nimble-atlas-3527ca --agent oracle --env docker
harbor run --path /path/to/software-engineering-nimble-atlas-3527ca --agent nop    --env docker
```

## Additional Notes

- The corpus under `environment/data/` is deliberately small (three
  `sample_*.log` files with matching `sample_*.json` answers and three
  `field_*.log` files with no shipped answers). The verifier
  recomputes ground truth for `field_*.log` files directly from bytes,
  so hardcoded lookups keyed on filename cannot succeed.
- The `sample_003.log` file is a two-path tie designed to catch
  agents whose top_path selection depends on hash iteration order
  rather than the specified first-seen tie-break rule.
- Everything the agent needs is baked into the environment image at
  build time; no network access is strictly required to solve the
  task even though `allow_internet=true` is set for parity with the
  peer bundles.
- The bundle conforms to FORMAT_SPEC v1 (see the Harbor Input Bundle
  Generator harness); run `python3 "Input Bundle Generator/validate_bundle.py" Tasks_INPUT/software-engineering-nimble-atlas-3527ca` to re-verify.
