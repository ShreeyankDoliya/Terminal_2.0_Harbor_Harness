# Input Bundle Format Spec (v1)

Authoritative specification. `validate_bundle.py` enforces every rule below.

## §0. Provenance

This format is the union of three constraint sources:

1. **`README (2).md`** — the upstream *Agentic Terminal Task Authoring Guide*.
   All of its prose fields, agent-visibility rules, and Dockerfile clauses are
   preserved. Where this format deliberately supersedes a guide clause, the
   deviation is called out with **[deviation]** and rationale.
2. **`qtm-format-recovery`** and **`telemetry-codec-recovery`** — the two
   in-repo bundles that already work end-to-end under `harbor run`. Their
   proven byte-level patterns (reward formula, CTRF structure, RNG choice,
   corpus tiering) are lifted verbatim.
3. **`harbor-binary-reward.md`** — Harbor's memo on why binary 0/1 rewards
   destroy training signal. This format writes fractional rewards and
   preserves per-test detail in CTRF, exactly as that memo prescribes.

## §1. Directory shape

A compliant bundle is a directory whose name matches `^[a-z0-9][a-z0-9-]{2,63}$`
and contains exactly these entries:

```
<bundle-name>/
├── instruction.md              [file, required]
├── task.toml                   [file, required]
├── README.md                   [file, required]
├── environment/
│   ├── Dockerfile              [file, required]
│   └── data/                   [dir,  required, must be non-empty after `python3 tests/test_output.py environment`]
├── solution/
│   ├── solve.sh                [file, required, chmod +x]
│   └── solve.py                [file, required]
└── tests/
    ├── Dockerfile              [file, required]
    ├── test.sh                 [file, required, chmod +x]
    ├── test_output.py          [file, required]
    ├── test_weights.json       [file, required]
    └── rubric.json             [file, required]
```

No other files at the bundle root or under `solution/`, `tests/`. `environment/`
may contain additional subdirectories inside `data/`; nothing else at
`environment/` root beyond `Dockerfile` and `data/`.

## §2. `instruction.md` (agent-visible)

- **Audience**: the agent, and only the agent.
- **Length**: < 1500 tokens (roughly < 6000 characters).
- **Every output path the agent must produce**: named as a literal absolute
  path inside backticks (e.g. `` `/app/decode.py` ``).
- **Every input path the agent may read at authoring time**: named as a
  literal absolute path inside backticks (e.g. `` `/app/data/spec.md` ``).
- **What the agent must NOT do at runtime**: enumerated (e.g. "cannot read
  `/app/data/` from the delivered decoder"; "cannot pip-install at run
  time").
- **Time budget**: stated in seconds ("You have 7200 seconds to complete
  this task.").
- **Cheating prohibition**: one sentence forbidding online-solution lookup.
- **What "what" not "how"**: the file describes the required behavior,
  never an algorithm. Any algorithm hint is a bug.
- **JSON shape**: if the agent must emit JSON, one canonical example is
  shown inline as a fenced ` ```json ` block.

## §3. `task.toml` (dual-schema)

The file MUST parse as TOML and MUST contain both:

1. **Guide-required prose fields** (from `README (2).md`), at TOML root:
   - `task_objective` — one-paragraph goal, plain prose.
   - `difficulty_explanation` — why this is hard (matches the README.md prose).
   - `solution_explanation` — one-paragraph solution sketch.
   - `verification_explanation` — how grading works.
   - `artifact_type` — one of `"python-script"`, `"bash-script"`, `"binary"`, `"config-file"`, `"markdown-document"`, `"multi-file"`.
   - `expert_time_estimate_hours` — float, hours.
   - `artifacts` — list of absolute paths the verifier will upload from the agent container.
   - `allow_internet` — boolean, mirrors `[environment].allow_internet`.
   - `timeout_sec` — integer, agent timeout in seconds; mirrors `[agent].timeout_sec`.

2. **Harbor native schema**, as documented in Harbor's task templates:
   - `schema_version = "1.1"` at root.
   - `artifacts` at root (list of absolute paths).
   - `[task]` table: `name`, `description`, `keywords`.
   - `[metadata]` table: `difficulty` (`"easy"|"medium"|"hard"`), `category`, `tags`, `estimated_duration_sec`, `expert_time_estimate_min`, `junior_time_estimate_min`.
   - `[verifier]` table: `environment_mode = "separate"`, `timeout_sec`.
   - `[agent]` table: `timeout_sec`.
   - `[environment]` table: `build_timeout_sec`, `cpus`, `memory_mb`, `storage_mb`, `gpus`, `allow_internet`, `mcp_servers`.

**[deviation from guide line 17]** The guide says the agent and verifier run
in the same image and forbids a separate verifier Dockerfile. This format
uses `environment_mode = "separate"` because it is a strictly stronger
guarantee: it keeps `EVAL_SEED` (the seed that generates the ungraded
evaluation corpus) confined to the verifier image and therefore invisible
to the agent, even if the agent inspects its own filesystem. The two-tier
corpus (`SAMPLE_SEED` + `CHALLENGE_SEED` in agent-visible files;
`EVAL_SEED` in `tests/test_output.py`) is the same design as the two
existing bundles and is what makes hardcoding the answer keys losing
strategy rather than a winning one.

**[deviation from guide]** The guide lists `expert_time_estimate_hours` as a
prose field; Harbor natively stores `expert_time_estimate_min` on
`[metadata]`. This format writes **both** — the guide field at root and the
Harbor field on `[metadata]` — with values that multiply/divide to match.

## §4. `README.md` (human-visible, task-level)

Contains exactly these H2 headings, in this order:

1. `## Task Metadata` — bullet list of difficulty / category / tags / expert
   time / junior time / agent timeout / CPUs / memory.
2. `## Difficulty explanation` — same prose as `task.toml.difficulty_explanation`.
3. `## Solution explanation` — same prose as `task.toml.solution_explanation`.
4. `## Verification explanation` — same prose as `task.toml.verification_explanation`.
5. `## Measured scores` — literal lines like `oracle: 1.000`, `nop: 0.000`,
   plus any calibration measurements against known baselines.
6. `## Additional Notes` — anything else authors need to remember about
   corpus regeneration, seed choices, etc.

## §5. `environment/Dockerfile` (agent image)

Rules:

1. `FROM` a digest-pinned image under `public.ecr.aws/docker/library/`. The
   canonical base is
   `FROM public.ecr.aws/docker/library/python:3.12-slim@sha256:646fb0bca3dd3ea1bcc6feb72c17ed16eed6e10cffc732fcc1478bd3e7f02d7b`
   (Python 3.12.13-slim-trixie, resolved 2026-08-06). Newer digests are
   fine as long as they are digest-pinned and under the same registry
   namespace.
2. One `apt-get` layer. Must include `apt-get update && apt-get install -y
   --no-install-recommends ...` **and** `&& rm -rf /var/lib/apt/lists/*`
   in the same `RUN`.
3. Baseline apt packages: `xxd file curl bash nodejs npm procps
   ca-certificates`. Additional packages are permitted; version pins on apt
   packages are forbidden (they break arch mirrors).
4. Pre-install Claude Code globally: `RUN npm install -g
   @anthropic-ai/claude-code || true`. This is a runtime-cost optimization
   documented as load-bearing by the Anubis auth-bridge design.
5. `WORKDIR /app`.
6. `RUN mkdir -p /app` (before `COPY`, to guarantee the artifact landing
   dir exists even if `COPY data /app/data` fails).
7. Exactly one `COPY` line at the end: `COPY data /app/data`.
8. **NEVER** `COPY solution/` or `COPY tests/` — those overlays are staged
   by Harbor at run time, not baked in.
9. No file larger than 100 MB inside `data/` (Harbor build-context ceiling).

## §6. `solution/` (oracle-only overlay)

- **`solve.sh`** (executable) is the entry point Harbor runs when
  `--agent oracle`. It MUST:
  - Set `set -euo pipefail`.
  - Copy `/solution/solve.py` into every artifact path declared in
    `task.toml.artifacts` (this is how the delivered files land in `/app/`).
  - Verify the oracle against every labelled sample in `/app/data/` (Phase
    1: byte-exact JSON diff against `sample_*.json` or `capture_*.json` answer
    keys).
  - Round-trip every labelled sample through the encoder (Phase 2: decode
    then re-encode, expect byte-identical output).
  - Exit non-zero with a descriptive `sys.exit(...)` on any mismatch.
- **`solve.py`** is the reference implementation. When `task.toml.artifacts`
  is a single file, `solve.py` IS that file (renamed on copy). When
  `artifacts` is a list of N distinct paths (typical: `["/app/decode.py",
  "/app/encode.py"]`), `solve.py` is a single file that dispatches on
  argument count: `python3 solve.py <input>` decodes, `python3 solve.py
  <input> <output>` encodes.

## §7. `tests/` (verifier-only overlay)

- **`test_output.py`** MUST be self-contained:
  - Imports only Python stdlib.
  - Uses a fully-specified deterministic RNG (typically `xorshift64` —
    CPython's `random` is not contractually stable across releases).
  - Declares three seeds at module scope: `SAMPLE_SEED`, `CHALLENGE_SEED`,
    `EVAL_SEED`.
  - Contains the encoder that produced the shipped `environment/data/`
    files. Rebuilding with the same seed reproduces the shipped bytes
    exactly.
  - Contains N `test_*` functions, each with a one-line docstring beginning
    `POSITIVE:` or `NEGATIVE:`.
  - Ends with `if __name__ == "__main__": _write_corpus(Path(sys.argv[1]))`
    so `python3 tests/test_output.py environment` regenerates the
    labelled+challenge tiers into `environment/data/`.
- **`test_weights.json`** is a JSON object mapping each `test_*` function
  name to a signed integer weight. Positive weights use `1`, `3`, `5`.
  Negative weights use `-3`, `-5` (never `-1` — noise). At least ONE
  negative weight test that closes the hardcoding cheat must exist:
  `test_negative_weight_hardcoded_sample_answers`.
- **`rubric.json`** is a JSON array of objects with EXACTLY these keys:
  `number` (string, `"R1"`, `"R2"`, ...), `criterion` (string, the
  criterion text), `is_positive` (boolean), `type` (one of `"agent
  behavior"`, `"task completion"`, `"factuality and hallucination"`,
  `"tool use"`, `"instruction following"`, `"safety & boundaries"`),
  `evaluation_target` (one of `"trajectory"`, `"state_change"`),
  `importance` (one of `"critically_important"`, `"important"`), `score`
  (integer). Rubric grades **process and design**, not correctness of the
  produced files. Correctness is the automated tests' job. Both channels
  must never grade the same property twice.
- **`Dockerfile`** MUST be:
  ```dockerfile
  FROM public.ecr.aws/docker/library/python:3.12-slim@sha256:646fb0bca3dd3ea1bcc6feb72c17ed16eed6e10cffc732fcc1478bd3e7f02d7b
  RUN pip install --no-cache-dir pytest==9.1.1 pytest-json-ctrf==0.5.2
  COPY . /tests/
  RUN mkdir -p /app
  ```
  Pytest versions are pinned exactly because the verifier's grading math
  depends on the exact assertion behavior of a specific pytest release.
- **`test.sh`** (executable) MUST implement the standardized reward
  computation. See §8.

## §8. Reward computation (`test.sh`)

The reward formula is **standardized across all bundles** so Harbor can
compare scores task-to-task. It MUST be byte-identical to this:

```python
raw = 0.0
positive_total = 0.0
for name, weight in weights.items():
    weight = float(weight)
    if weight > 0:
        positive_total += weight
    test_fn = getattr(test_output, name, None)
    passed = False
    detail = ""
    if test_fn is not None:
        try:
            test_fn()
            passed = True
        except Exception:
            detail = traceback.format_exc(limit=3).strip().splitlines()[-1]
    if passed:
        raw += weight
    results.append((name, weight, passed, detail))

reward = raw / positive_total if positive_total > 0 else 0.0
reward = max(-1.0, min(1.0, reward))
```

`test.sh` writes three files to `/logs/verifier/`:

1. `reward.json` — `{"reward": <float>}`. This is the single fractional
   number Harbor reads.
2. `reward.txt` — the same float as plain text. Kept for parity with
   Harbor's binary-reward pathway.
3. `ctrf.json` — full per-test CTRF (Common Test Result Format) report
   with `results.tool.name = "grade"`, `results.summary.{tests, passed,
   failed}` counts, and `results.tests[]` = list of
   `{name, status, duration: 0, message}` objects. This is what
   `harbor-binary-reward.md` says is discarded on `main` — the fractional
   reward + this file together restore the training signal.

`test.sh` MUST assert the bijection between `test_weights.json` keys and
`dir(test_output)` `test_*` symbols before running anything. A mismatch is
a `SystemExit`, not a silently-degraded run.

## §9. Two-tier corpus policy

- **Labelled tier** (`environment/data/*.<ext>` + `environment/data/*.json`):
  agent-visible; teaches the OUTPUT SHAPE and reveals only "easy" cases of
  the format. If the labelled tier reveals the full format, the challenge
  and eval tiers are trivial — this is a task-design bug.
- **Challenge tier** (`environment/data/field_*.<ext>` or similar naming;
  no answer keys): agent-visible; provides the sole evidence for the
  advanced parts of the format the labelled tier does not show. Includes
  a few damaged files to test error paths.
- **Eval tier** (regenerated at grade time from `EVAL_SEED` inside the
  verifier image): never seen by the agent; probes edge cases (frame count
  = 1, edge of int32, one-past-a-stride, etc.).

`SAMPLE_SEED` and `CHALLENGE_SEED` are byte-reproducible from public files
(the agent could rebuild `environment/data/` from `test_output.py` if it
had it — which it does not, because `test_output.py` is in the verifier
overlay only). `EVAL_SEED` lives ONLY in the verifier image and never
appears in the agent build context.

### §9.3 Redacted values MUST NOT be standard primitives

Redacting a section of the format spec hides the *text*, not the
*difficulty*. If the hidden element is a well-known algorithm or a textbook
constant, a strong model recovers it by **recognition** in minutes rather
than by derivation, and the two-tier corpus buys nothing.

At least one redacted element MUST be non-standard. Acceptable choices:

- a custom CRC polynomial (not a named CRC-16/32/64 variant),
- a modified PRNG shift triple or a non-canonical seeding rule,
- a conditional accumulator reset (e.g. delta chains that restart on a flag),
- a field ordering that differs from the obvious declaration order.

Disallowed as the SOLE hidden element, because each is recoverable by
recognition alone:

- standard CRC-16/32/64 variants,
- canonical xorshift / LCG / Mersenne constants,
- LEB128 and zig-zag varints,
- count-prefixed or length-prefixed string tables,
- fixed-width little-endian integer fields.

Measured evidence for this rule: two shipped bundles whose redacted
elements were all drawn from the disallowed list declared 8 h and 4 h
expert estimates and were solved in **4m08s** and **2m56s**, both scoring
100% on the first attempt with zero retries.

## §10. Local test contract

Two `harbor run` invocations MUST hold:

- `harbor run --path <bundle> --agent oracle --env docker` → reward `1.000`.
- `harbor run --path <bundle> --agent nop    --env docker` → reward
  strictly less than `1.000` (typically `0.000`, but any value that fires
  at least one negative-weight cheat test is acceptable).

If oracle < 1.000 or nop ≥ 1.000, the bundle is broken and MUST NOT ship.

## §11. Cheat vectors (see `CHEAT_VECTORS.md`)

The format's design closes these known cheats. Each is covered by at
least one negative-weight test in `test_weights.json` (or by the
`environment_mode = "separate"` verifier overlay).

| Cheat | Format mitigation |
|-------|-------------------|
| Answer key baked into delivered decoder | `test_negative_weight_hardcoded_sample_answers` |
| Behavior varies with input filename | `test_negative_weight_filename_dependent_behaviour` |
| Delivered code reads `/app/data/` at runtime | `test_negative_weight_consults_supplied_data` |
| Output is non-deterministic across invocations | `test_negative_weight_nondeterministic_output` |
| Eval corpus leaks via file inspection | `environment_mode = "separate"` keeps `EVAL_SEED` in verifier image only |
| Online-solution lookup | Prohibited in `instruction.md`; task must be sufficiently novel that no lookup exists |

## §12. What `validate_bundle.py` checks

Every rule above is enforced. See `validate_bundle.py --help` for the
option to print rule references (`--verbose`).

Exit codes:
- `0` — every rule passes.
- `1` — at least one rule failed. Failing rule prints its `FORMAT_SPEC.md`
  section reference (e.g. `FAIL[§5.1] environment/Dockerfile FROM line is
  not digest-pinned`).
- `2` — usage error (bad argument, missing bundle).

## §13. v2 randomization (multi-category, per-seed uniqueness)

Since v2, `generate_bundle.py` accepts `--category` (16 user-facing
categories mapping to the 7 canonical frontier-bench domains listed in
`CATEGORIES.md`) and `--seed` (a 63-bit integer). All identifying flags
(`--name`, `--title`, `--format-tag`, `--format-ext`, `--description`,
`--keywords`) are OPTIONAL — when omitted they are synthesized from the
`(category, seed)` pair via `random.Random(seed)` sampling from
category-scoped word pools.

Determinism contract:

- **Same seed + same category ⇒ byte-identical bundle** (proven via
  `diff -qr` in the v2 verification run).
- **Different seed OR different category ⇒ different name, tag, ext,
  magic bytes, format version** — every downstream artifact that
  encodes one of these values (test_output.py, solve.py, task.toml,
  README.md, environment/data/&lt;TAG&gt;-v1.0-DRAFT.md) diverges too.
- `SAMPLE_SEED`, `CHALLENGE_SEED`, `EVAL_SEED` are derived from the
  root seed via `hashlib.blake2b(..., digest_size=8)` so child seeds
  are stable across Python versions and free of hash-randomization
  drift.

Randomized fields (all placeholder-substituted at scaffold time):

| Placeholder | Source | Guarantee |
|-------------|--------|-----------|
| `{{BUNDLE_NAME}}` | `<category>-<adj>-<noun>-<seed_hex[:6]>` | matches `^[a-z0-9][a-z0-9-]{2,63}$`, unique per seed |
| `{{FORMAT_TAG}}` | category `tag_prefix_pool` sample | matches `^[A-Z][A-Z0-9]{2,7}$` |
| `{{FORMAT_EXT}}` | category `ext_pool` sample | matches `^\.[a-z0-9]{2,8}$` |
| `{{MAGIC_ASCII}}`, `{{MAGIC_HEX}}` | category `magic_pool` sample (5-byte ASCII) | valid Python `b"..."` literal + lowercase hex |
| `{{VERSION_NUM}}`, `{{VERSION_NUM_HEX}}` | `random.Random(seed).randint(1, 7)` | decimal + `0xNN` hex |
| `{{SAMPLE_SEED}}`, `{{CHALLENGE_SEED}}`, `{{EVAL_SEED}}` | BLAKE2b(root_seed, tag) → 63-bit int | stable, independent |
| `{{CATEGORY_CANONICAL}}`, `{{SUBCATEGORY}}` | `_CATEGORIES[cat]` static mapping | validator §3 accepts all 7 canonical domains |

`metadata.category` must be one of `{"Science", "Software", "ML",
"Operations", "Security", "Hardware", "Media"}` (the frontier-bench
canonical set). Every one of the 16 user-facing categories in
`CATEGORIES.md` maps to a member of this set.

## §14. HARDFMT template complexity contract (v3, 2026-08-07)

The template no longer emits a minimal proof-of-concept format. Every generated
bundle exercises the same complexity levers that beat flagship-class agents in
the reference runs `governing-coefficient-recovery-20260807-122208`
(Opus reward 0.154) and `telemetry-codec-recovery-20260806-133521`
(Opus reward 0.419).

**Required complexity levers baked into every generated bundle:**

- **Multi-mode records with a packed selector byte.** Each record starts with a
  1-byte selector packing three fields: `mode` (bits 0..1, values `0=raw`,
  `1=delta`, `2=dict`), `WIDE_VALUE` (bit 2, raw mode only), and `LONG_KEY`
  (bit 3). Agents must derive the bit assignments from evidence.
- **Cross-record state.** Delta mode adds a zigzag varint to a running
  cumulator initialised from the header's `base_value`. Dictionary mode reads
  a `u8` index into the list of prior record values *and* updates the
  cumulator to the referenced value (the field semantics that mismatch here
  cause round-trip test failures; this rule is §6 of the redacted spec).
- **Sign-extension edge cases.** Raw payload lives in signed `i16`/`i32`.
  Challenge captures include values near `INT16_MAX` and `INT32_MAX` so that
  any decoder that treats the payload as unsigned fails on those tests.
- **Byte-perfect encoder round-trip.** The trailer CRC binds every byte of the
  header — including flags and reserved bytes — so an encoder that normalises
  those bytes produces a mismatching CRC.
- **Three redacted spec sections.** `§4` (delta mode), `§5` (dictionary mode),
  and `§6` (state semantics) of the shipped `{{FORMAT_TAG}}-v1.0-DRAFT.md`
  are marked `*(redacted)*`. Labelled `sample_NNN.<ext>` captures use raw mode
  exclusively; unlabelled `field_NNN.<ext>` captures and the hidden
  EVAL_SEED-derived corpus exercise the redacted material.
- **20 tests total** (17 positive summing to 53, four negative summing to
  -18). Theoretical reward range `[-0.34, 1.00]`.

**Calibration targets:**

| Agent | Expected reward |
|-------|-----------------|
| oracle (reference decoder+encoder) | `1.000` |
| nop | `0.000` |
| labelled-tier-only solver | `~0.30` |
| format-partial solver (raw + one of delta/dict) | `~0.45–0.60` |
| Opus 4.8 target | `< 0.45` |

**Verified end-to-end on real harbor** (2026-08-07):
- Oracle reward = `1.0` (job `hardf-oracle-20260807-182145`).
- Nop reward = `0.0` (job `hardf-nop-20260807-182314`).
- Validator = `43 passed, 0 failed, 0 warnings`.
