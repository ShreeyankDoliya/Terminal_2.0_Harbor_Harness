# mathematics-lucid-vector-067932

Terminal-Bench 2 style hard log-parsing task: parse mixed HTTP/service logs and emit `/app/report.json`.

## Task Metadata

| Field | Value |
|---|---|
| Task name | `terminal-tasks/mathematics-lucid-vector-067932` |
| Category | Science |
| Difficulty | hard |
| Artifact | `/app/report.json` (config-file) |
| Agent timeout | 7200 seconds |
| Verifier timeout | 2700 seconds |
| Allow internet | true |
| Expert time estimate | 6 hours |
| Junior time estimate | 18 hours |
| Keywords | log-parsing, text-processing, json-output, python, harbor |

## Difficulty explanation

The labelled tier is deliberately simple (Common Log Format only) while unlabelled field logs mix Common, Combined, Extended, EVENT, CUSTOM, ERROR, SESSION_START, and ACTION records. The draft spec redacts format detection, session aggregation, timezone preservation, URL decoding/case rules, duration units, conditional-key triggers, and the top-path tie-break. Solvers must infer and implement all semantics from sparse examples.

## Solution explanation

The oracle uses per-line structural detection, URL-decodes paths before counting, treats methods case-insensitively while preserving path case, aggregates local-hour top paths without UTC conversion, tracks cross-line session state, emits conditional errors/sessions keys only when triggered, normalises duration units to milliseconds, and resolves ties by shortest path then lexicographic order.

## Verification explanation

`tests/test.sh` imports `tests/test_output.py`, enforces a bijection with `tests/test_weights.json`, and computes reward as passed raw weight divided by positive weight. Positive tests cover schema, corpus integrity, sample answers, all redacted complexity levers, and field generalisation. Negative tests preserve polarity: they pass only when cheat behaviour is present, adding negative weight.

## Measured scores

| Agent | Reward |
|---|---|
| `oracle` (runs `solution/solve.sh`) | `oracle: 1.000` |
| `nop` (writes nothing) | `nop: 0.000` |
| `claude-code/claude-opus-4-8` | `opus: TBD` |

Reproduce locally:

```bash
harbor run --path /path/to/mathematics-lucid-vector-067932 --agent oracle --env docker
harbor run --path /path/to/mathematics-lucid-vector-067932 --agent nop --env docker
```

## Additional Notes

- Corpus: 3 labelled `sample_*.log` + `sample_*.json`, 5 unlabelled `field_*.log`, and one redacted draft spec.
- Positive verifier weight is intentionally concentrated on field-only semantics so sample-hardcoding cannot score highly.
- The task remains a config-file artifact task: the only required deliverable is `/app/report.json`.
- The verifier regenerates the corpus in separate verifier mode using `_corpus_root()`/`_write_corpus()` compatibility hooks.
- No network is needed to solve; online lookup and answer hardcoding are prohibited.
