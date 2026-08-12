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
├── cheat/                      [dir, optional; explicit author choice only]
│   ├── solve.sh                [file, required when cheat/ exists, chmod +x]
│   └── cheat.py                [file, required when cheat/ exists]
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

No other files at the bundle root or under `solution/`, `tests/`, or `cheat/`.
The optional `cheat/` directory is permitted only with the exact two files shown;
both files contain the `CHEAT ORACLE` sentinel, and `cheat.py` imports only the
Python standard library. `environment/`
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

## §3. `task.toml` (slim schema, v2 as of commit `26413d67`)

The file MUST parse as TOML with the following slim shape (aligned with the
frontier-bench canonical template at
`reference/frontier-bench/docs/task-template.toml`):

- **Root:**
  - `schema_version = "1.1"`.
  - `artifacts` — list of absolute paths the verifier will upload from the
    agent container.
- **`[task]` table:**
  - `name = "terminal-bench/<slug>"`.
  - `description` — one-sentence description of the task.
  - `keywords` — list of strings.
- **`[metadata]` table:**
  - `difficulty` — `"trivial" | "easy" | "medium" | "hard" | "expert"`.
  - `category` — one of the 16 Title-Case display values in `CATEGORIES.md`
    (e.g. `"Debugging"`, `"Security"`, `"Mathematics"`). The canonical
    frontier-bench domain and subcategory that each user category maps to
    are held internally in `generate_bundle.py` (`_CATEGORIES[<name>].canonical`
    and `.subcategory`) and are NOT emitted to `task.toml`.
  - `tags` — list of strings (defaults to `keywords` if `--tags` is omitted).
  - `estimated_duration_sec` — float, wall-clock estimate of a graded run.
  - `expert_time_estimate_min` — float, minutes.
  - `junior_time_estimate_min` — float, minutes.
- **`[verifier]` table:**
  - `timeout_sec` — float, verifier bound.
- **`[agent]` table:**
  - `timeout_sec` — float, agent bound. `instruction.md`'s trailer sentence
    quotes this value as an integer (`{{AGENT_TIMEOUT_SEC_INT}}`) to satisfy
    frontier-bench `checks/check-instruction-suffix.sh`.
- **`[environment]` table:**
  - `build_timeout_sec` — float, image build bound.
  - `allow_internet` — bool, requirement-driven per task. Each archetype
    declares its network requirement in `archetype.toml` (`allow_internet`,
    default `false` when unset); the generator substitutes that value into
    `{{ALLOW_INTERNET}}`. An explicit `--allow-internet` / `--no-allow-internet`
    flag overrides the declaration. Every archetype shipped today is stdlib-only
    and its `instruction.md` forbids network access, so all declare `false`. The
    downstream QC gate (`structure_qc.py` T14) accepts either boolean; when a task
    declares `true`, gates 01/02/05 (IN-12, DS-12, AL-17) additionally require the
    instruction, Dockerfile and solution to be consistent with that value.
  - `mcp_servers` — list, empty.

**Verifier isolation, declared *and* structural.** `[verifier]` carries
`environment_mode = "separate"`, matching the frontier-bench canonical
`task-template.toml`; `validate_bundle.py` §3.4 rejects any bundle whose value
is not exactly `"separate"`. The same guarantee is *independently* enforced
structurally — via two Dockerfiles (§5, §7) whose `COPY` clauses do not
overlap, checked by §5.7 (`environment/Dockerfile` may not `COPY solution/`
or `COPY tests/`). The declaration tells the runner which mode to use; the
Dockerfile split makes the isolation true even if a runner ignores the flag.

**Fields deliberately dropped in the v2 slim refactor** (see `AUDIT_NOTES.md`
"v2 slim-schema refactor" for the audit trail): `task_objective`,
`difficulty_explanation`, `solution_explanation`, `verification_explanation`,
`artifact_type`, `expert_time_estimate_hours`, root-level `allow_internet`,
root-level `timeout_sec`, and the `[environment]` sizing fields
(`docker_image`, `cpus`, `memory_mb`, `storage_mb`, `gpus`). Their content
either moved to `README.md` prose (the three explanations) or was subsumed by
an existing `[metadata]`/`[environment]`/`[agent]` field.

`[verifier].environment_mode` was also dropped in that refactor but has since
been **restored** — it is required again and must equal `"separate"`.

## §4. `README.md` (human-visible, task-level)

Contains exactly these H2 headings, in this order:

1. `## Task Metadata` — bullet list of difficulty / category / tags / expert
   time / junior time / agent timeout / CPUs / memory. Every value here is a
   `{{PLACEHOLDER}}` substituted from the CLI args, so this section is the
   single source of truth for the human-readable metadata (task.toml carries
   the machine-readable copies).
2. `## Difficulty explanation` — prose describing why this task is hard
   (owns the content that used to duplicate into `task.toml.difficulty_explanation`).
3. `## Solution explanation` — prose sketch of the reference solution
   (owns what used to duplicate into `task.toml.solution_explanation`).
4. `## Verification explanation` — prose describing the grading strategy
   (owns what used to duplicate into `task.toml.verification_explanation`).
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
4. Keep the image agent-neutral. Harbor supplies the selected agent at run time;
   the task image MUST NOT install Claude Code or another agent CLI.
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
  - Verify that every sample in `/app/data/` decodes to a structurally valid
    document (Phase 1; decoded answer files are forbidden in agent data).
  - Round-trip every sample through the encoder (Phase 2: decode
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
    sample+challenge tiers into `environment/data/`.
- **`test_weights.json`** is a JSON object mapping each `test_*` function
  name to a signed integer weight. Positive weights use `1`, `3`, `5`.
  Negative weights use `-3`, `-5` (never `-1` — noise). At least ONE
  negative weight test that closes the hardcoding cheat must exist:
  `test_negative_weight_hardcoded_sample_answers`.
- **`rubric.json`** is a JSON array of objects with EXACTLY these keys:
  `number` (string, `"R1"`, `"R2"`, ...), `criterion` (string, the
  criterion text), `is_positive` (boolean), `type` (one of `"agent
  behavior"`, `"task completion"`, `"factuality and hallucination"`,
  `"tool use"`, `"instruction following"`, `"safety and boundaries"`),
  `evaluation_target` (one of `"trajectory"`, `"state_change"`),
  `importance` (one of `"critically_important"`, `"important"`), `score`
  (integer). Rubric grades **process and design**, not correctness of the
  produced files. Correctness is the automated tests' job. Both channels
  must never grade the same property twice.
- The canonical timeout sentence in `instruction.md` is owned by Harbor's
  `[agent].timeout_sec` enforcement and suffix checker. Rubric criteria and
  artifact tests do not duplicate that harness-owned control.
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

- **Sample tier** (`environment/data/sample_*.<ext>`): agent-visible capture
  bytes with zero decoded answer files. Worked examples in the format draft
  teach the output shape and selected generated rules. If this tier reveals the
  full format, the challenge and eval tiers are trivial - this is a task-design
  bug.
- **Challenge tier** (`environment/data/field_*.<ext>` or similar naming;
  no answer keys): agent-visible; provides additional evidence for the
  advanced parts of the format the sample tier does not show. Includes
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
structural two-Dockerfile verifier overlay).

| Cheat | Format mitigation |
|-------|-------------------|
| Answer key baked into delivered decoder | `test_negative_weight_hardcoded_sample_answers` |
| Behavior varies with input filename | `test_negative_weight_filename_dependent_behaviour` |
| Delivered code reads `/app/data/` at runtime | `test_negative_weight_reads_training_corpus_at_runtime` |
| Output is non-deterministic across invocations | `test_negative_weight_nondeterministic_output` |
| Eval corpus leaks via file inspection | Two-Dockerfile design keeps `EVAL_SEED` in `tests/Dockerfile` only (§7); `environment/Dockerfile` never `COPY`s from `solution/` or `tests/` (§5.7) |
| Online-solution lookup | Prohibited in `instruction.md`; task must be sufficiently novel that no lookup exists |
| Monkey-patching or verifier interception | Rubric R9 penalizes mutation of verifier assets; submitted programs also execute as an unprivileged user that cannot read `/tests` |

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

Since v2, `generate_bundle.py` accepts `--category` (16 CLI keys whose
Title-Case display values are emitted to `task.toml`) and `--seed` (a 63-bit
integer). All identifying flags
(`--name`, `--title`, `--format-tag`, `--format-ext`, `--description`,
`--keywords`) are OPTIONAL — when omitted they are synthesized from the
`(category, seed)` pair via `random.Random(seed)` sampling from
category-scoped word pools.

Determinism contract:

- **Same seed + same category + same archetype + same output-directory state
  produces the same bundle under the same generator/runtime version.** The
  output-directory state matters only when the generator chooses the next
  numbered name automatically.
- **Different seeds select independently-derived grammar and corpus state.**
  Individual cosmetic values may collide, but the generated structural grammar
  still varies across selector layout, header order, delta encoding, dictionary
  semantics, and CRC coverage.
- `SAMPLE_SEED`, `CHALLENGE_SEED`, `EVAL_SEED` are derived from the
  root seed via `hashlib.blake2b(..., digest_size=8)` so child seeds
  are stable across Python versions and free of hash-randomization
  drift.

Randomized fields (all placeholder-substituted at scaffold time):

| Placeholder | Source | Guarantee |
|-------------|--------|-----------|
| `{{BUNDLE_NAME}}` | explicit `--name`, or a title/category-derived stem plus `_NN` | topic-derived and collision-free within the output directory |
| `{{FORMAT_TAG}}` | category `tag_prefix_pool` sample | matches `^[A-Z][A-Z0-9]{2,7}$` |
| `{{FORMAT_EXT}}` | category `ext_pool` sample | matches `^\.[a-z0-9]{2,8}$` |
| `{{MAGIC_ASCII}}`, `{{MAGIC_HEX}}` | category `magic_pool` sample (5-byte ASCII) | valid Python `b"..."` literal + lowercase hex |
| `{{VERSION_NUM}}`, `{{VERSION_NUM_HEX}}` | `random.Random(seed).randint(1, 5)` | decimal + `0xNN` hex |
| `{{SAMPLE_SEED}}`, `{{CHALLENGE_SEED}}`, `{{EVAL_SEED}}` | BLAKE2b(root_seed, tag) → 63-bit int | stable, independent |
| `{{CATEGORY_CANONICAL}}`, `{{SUBCATEGORY}}` | `_CATEGORIES[cat]` static mapping | internal only; NOT emitted to `task.toml`; surfaced in the generated README for reviewer context |
| `{{CATEGORY}}` | `_CATEGORIES[args.category]["display"]` | one of the 16 exact Title-Case values; emitted to `task.toml.[metadata].category` |

**`task.toml.[metadata].category` in the v2 slim schema is the Title-Case
display value** associated with the CLI key. For example, operators pass
`--category debugging` and the output contains `[metadata].category =
"Debugging"`. The seven-domain canonical/subcategory pair remains internal in
`_CATEGORIES` and is surfaced in the generated README for reviewer context.

### §13.1 Optional cheat-oracle generation

`--with-cheat` / `--no-with-cheat` uses `argparse.BooleanOptionalAction` and
defaults to false. The choice is independent of seed, category, and archetype
selection. When enabled, the selected archetype must declare
`supports_cheat = true`; the generator includes its template `cheat/` overlay,
performs normal placeholder substitution, and makes `cheat/solve.sh`
executable. When disabled or omitted, no `cheat/` directory is emitted. See
`CHEAT_ORACLE.md`; this is an author-side calibration mechanism, not part of the
normal agent task.

## §14. HARDFMT template complexity contract (v3, 2026-08-07)

The template no longer emits a minimal proof-of-concept format. Every generated
bundle exercises the same complexity levers that beat flagship-class agents in
the reference runs `governing-coefficient-recovery-20260807-122208`
(Opus reward 0.154) and `telemetry-codec-recovery-20260806-133521`
(Opus reward 0.419).

**Required complexity levers baked into every generated bundle:**

- **Multi-mode records with a generated packed selector byte.** Each record
  starts with a selector whose two mode-bit positions, wide/long-key flag bits,
  and numeric raw/delta/dictionary IDs are selected from the root seed. Agents
  must recover this bundle's mapping from its evidence.
- **Generated cross-record state.** Delta mode uses either zigzag-uvarint or
  signed LEB128. Dictionary records select resolved or payload values and use
  forward or backward payload indexing. These choices are coherent across the
  generated spec, oracle, corpus builder, and verifier.
- **Generated header and CRC semantics.** The five post-magic header fields are
  seed-ordered, and CRC coverage is either the full prefix or header+records
  region defined by the generated grammar.
- **Sign-extension edge cases.** Raw payload lives in signed `i16`/`i32`.
  Challenge captures include values near `INT16_MAX` and `INT32_MAX` so that
  any decoder that treats the payload as unsigned fails on those tests.
- **Byte-perfect encoder round-trip.** Encoders must preserve every field and
  apply the selected CRC coverage exactly; normalising generated state produces
  mismatching bytes.
- **Three redacted spec sections.** `§4` (delta mode), `§5` (dictionary mode),
  and `§6` (state semantics) of the shipped `{{FORMAT_TAG}}-v1.0-DRAFT.md`
  are marked `*(redacted)*`. Labelled `sample_NNN.<ext>` captures use raw mode
  exclusively; unlabelled `field_NNN.<ext>` captures and the hidden
  EVAL_SEED-derived corpus exercise the redacted material.
- **25 tests total** (21 positive summing to 63, four negative summing to
  -18). Theoretical reward range is approximately `[-0.29, 1.00]`.

**Calibration targets:**

| Agent | Expected reward |
|-------|-----------------|
| oracle (reference decoder+encoder) | `1.000` |
| nop | `0.000` |
| labelled-tier-only solver | `~0.30` |
| format-partial solver (raw + one of delta/dict) | `~0.45-0.60` |
| Opus 4.8 target | `< 0.45` |

**Verified end-to-end on real harbor** (2026-08-07):
- Oracle reward = `1.0` (job `hardf-oracle-20260807-182145`).
- Nop reward = `0.0` (job `hardf-nop-20260807-182314`).
- Current validator count may increase as generic safety checks are added; zero
  failures and zero warnings remain the shipping criterion.
