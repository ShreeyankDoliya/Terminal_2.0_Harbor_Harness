# Task Bundle Structure — Team Convention

This document defines the **canonical directory and file layout** every task
bundle in this workspace must follow. It is the single source of truth for
bundle shape. Every taskwriter, QC reviewer, and trajectory runner is expected
to keep bundles aligned with this layout — **no ad hoc files, no renamed
directories, no missing artefacts**.

The layout below reflects the state of the current bundle
(`240cb4fd-04e0-51b5-a623-85e253803e9e`). All future bundles must match it
one-for-one.

---

## 1. Top-Level Bundle Layout

```
<bundle-uuid>/
├── README.md                # Task documentation (archetype, difficulty, trap portfolio, verification budget)
├── STRUCTURE.md             # This file — bundle-layout convention (do not delete or rename)
├── instruction.md           # The exact prompt shown to the agent
├── task.toml                # Task manifest (schema, artifacts, metadata, authors, timeouts)
├── environment/             # Runtime image + input data mounted at /app/data
│   ├── Dockerfile
│   └── data/                # All input files the agent sees under /app/data
├── solution/                # Reference (oracle) solution
│   ├── TRUTH.md
│   ├── solve.py
│   └── solve.sh
├── tests/                   # Verifier image + graded tests + rubric
│   ├── Dockerfile
│   ├── rubric.json
│   ├── test.sh
│   ├── test_output.py
│   └── test_weights.json
└── trajectories/            # All model runs (see §3)
    ├── <model-name-A>/
    └── <model-name-B>/
```

### Rules

- **Every file listed above is REQUIRED.** No file may be added, removed or
  renamed at the bundle root without updating this document.
- `README.md` documents the *task itself* (what it tests, difficulty, traps).
  `STRUCTURE.md` documents the *bundle layout* (this file).
- `.DS_Store` and other OS metadata are ignored but should not be committed.

---

## 2. Directories at the Bundle Root

### 2.1 `environment/`

Everything the agent's container needs at runtime.

- `Dockerfile` — Python 3.12-slim base image, copies `data/` to `/app/data`.
- `data/` — the exact set of files the agent reads from `/app/data`. Contents
  are frozen; do **not** edit, rename, add or remove files here without a
  formal task revision.

### 2.2 `solution/`

The oracle solution used for scoring baselines and CI.

- `solve.py` — the reference derivation program.
- `solve.sh` — dispatcher that copies `solve.py` into `/app/out/` and runs it.
- `TRUTH.md` — the human-readable answer key: what the oracle computes and
  why.

### 2.3 `tests/`

The verifier image and graded tests.

- `Dockerfile` — verifier image (python:3.12-slim + `pytest` + `pytest-json-ctrf`).
- `test.sh` — verifier entry point.
- `test_output.py` — the pytest module containing every graded test.
- `test_weights.json` — weight assigned to each pytest function.
- `rubric.json` — the LLM-judged rubric items (R1…R9 for this task) with
  criterion text, importance, positive/negative flag, and score.

### 2.4 `trajectories/`

Container for every model run. See §3.

---

## 3. `trajectories/` Layout

`trajectories/` contains one subdirectory per model that was evaluated on this
task. Every model directory has **exactly 8 runs** plus a `pass_summary.json`
file.

```
trajectories/
└── <model-name>/                       # e.g. claude-opus-5, glm-5.3
    ├── pass_summary.json               # Aggregate scores over all 8 runs
    ├── run_1/                          # See §4
    ├── run_2/
    ├── run_3/
    ├── run_4/
    ├── run_5/
    ├── run_6/
    ├── run_7/
    └── run_8/
```

### Rules

- Every model directory MUST contain exactly `run_1` … `run_8` (no more,
  no less) and one `pass_summary.json`.
- `pass_summary.json` is the aggregate rollup for the model. **File name is
  fixed** — do not name it `pass_8_summary.json`, `summary.json`, etc.
- No other files or directories may live directly under `<model-name>/`.

### `pass_summary.json` shape

```json
{
  "model": "<model-name>",
  "runs": 8,
  "average_combined_score": <float>,
  "average_test_weights_percentage": <float>,
  "average_rubric_weights_percentage": <float>,
  "per_run": [
    {
      "run_index": 1,
      "include_multimodal": false,
      "test_weights_percentage": <float>,
      "rubric_weights_percentage": <float>,
      "combined_score": <float>
    }
    // ... one entry per run, indices 1..8
  ]
}
```

---

## 4. Per-Run Layout (`run_N/`)

Every `run_N/` directory must match this layout **exactly**:

```
run_N/
├── agent/
│   └── trajectory.json       # Full agent trajectory (only file allowed here)
├── artifacts/                # Untouched output produced during the run
│   ├── app/                  # Everything the agent wrote under /app
│   │   └── out/              # The graded output files (see §5)
│   ├── logs/                 # Container/runtime logs (as produced)
│   └── manifest.json         # Artifact manifest (source → destination map)
├── config.json               # Trial configuration passed to the runner
├── report.json               # Per-run graded report (pytest + rubric + final_reward)
├── result.json               # Runtime metadata (timings, token usage, cost)
├── trajectory_usage.json     # Usage and cost record for this run
└── verifier/
    ├── ctrf.json             # Machine-readable pytest CTRF report
    ├── reward.json           # Final numeric reward (single number)
    ├── reward_raw.json       # Raw verifier reward before harness normalization
    ├── reward-details.json   # Rewardkit component and criterion detail
    ├── score.json            # Distilled rubric + weights + final_reward (see §6)
    └── test-stdout.txt       # Verbatim stdout from the verifier run
```

### Required files

- **In `run_N/` root:** exactly `config.json`, `report.json`, `result.json`, `trajectory_usage.json`,
  and the three subdirectories `agent/`, `artifacts/`, `verifier/`.
- **In `agent/`:** exactly one file, `trajectory.json`.
- **In `verifier/`:** exactly `ctrf.json`, `reward.json`, `reward_raw.json`,
  `reward-details.json`, `score.json`, `test-stdout.txt`.

### Files that MUST NOT appear in a clean bundle

The following are runner intermediates that must be removed before hand-off:

- Bundle root of the run: `judge_response.txt`, `lock.json`, `trial.log`
- Inside `agent/`: `claude-code.txt`, `instruction.md`, `metrics.json`,
  `sessions/`, `setup/`
- Inside `verifier/`: `report/`, `reward.txt`, `reward_raw.txt`

If any of these appear, the bundle is not clean — remove them before
committing.

---

## 5. `artifacts/` — DO NOT MODIFY

The `artifacts/` subtree contains **exactly what the agent (or tasker) produced
during the run**. Its contents are the ground truth for what was written into
`/app/out` and what was captured from `/logs/` inside the container.

**Rules — absolute:**

1. **Never edit, add, rename, reorder or delete anything inside
   `artifacts/`.** Not the `.json` outputs, not `derive_report.py`, not
   `manifest.json`, not the logs.
2. Do not "clean up" formatting, whitespace, or trailing newlines in any file
   under `artifacts/`.
3. If an artifact appears wrong, that is *evidence about the run* — leave it
   as it is. Failing artifacts are a valid outcome; they are not a defect to
   be patched.
4. `artifacts/manifest.json` describes the source → destination mapping for
   every captured file. Its `status` field (`ok`, `empty`, `missing`, …) is
   the truth about what was produced. Do not overwrite this.

Expected shape for this task's `artifacts/` tree:

```
artifacts/
├── app/
│   └── out/
│       ├── data_quality.json
│       ├── derive_report.py
│       ├── policy_audit.json
│       ├── region_East.json
│       ├── region_North.json
│       ├── region_South.json
│       ├── region_West.json
│       ├── segment_commercial.json
│       ├── segment_public.json
│       └── summary.json
├── logs/
│   └── artifacts/            # container log capture (may be empty)
└── manifest.json
```

The exact set of files inside `app/out/` may differ per run if the agent
failed to produce something — that partial state is preserved intentionally.

---

## 6. `verifier/score.json` — Canonical Score File

`score.json` is the distilled rubric+scoring record for a single run. Every
run's `verifier/` folder must contain one, produced from that run's
`report.json`.

### Field order (top level, must be preserved)

1. `model`
2. `run_index`
3. `rubric`                            *(array of rubric items)*
4. `rubric_weights_percentage`
5. `test_weights_percentage`
6. `final_reward`
7. `judge_model`

### Rubric item field order

1. `number`                            *(e.g. "R1")*
2. `criterion`
3. `type`
4. `evaluation_target`
5. `importance`
6. `score`
7. `is_positive`
8. `passed`
9. `justification`                     *(present only when `passed` is `false`)*

### Example

```json
{
  "model": "claude-opus-5",
  "run_index": 1,
  "rubric": [
    {
      "number": "R1",
      "criterion": "...",
      "type": "instruction following",
      "evaluation_target": "trajectory",
      "importance": "critically_important",
      "score": 5,
      "is_positive": true,
      "passed": false,
      "justification": "..."
    }
  ],
  "rubric_weights_percentage": 41.67,
  "test_weights_percentage": 10.0,
  "final_reward": 25.84,
  "judge_model": "gpt-5.6-sol"
}
```

Values are copied verbatim from the same run's `report.json`. Do not
recompute, round, or re-order.

---

## 7. `task.toml` Contract

`task.toml` (at the bundle root) is the manifest read by the harness. It
carries schema, artifacts, task metadata, authors, and per-stage timeouts.

### Required top-level keys

- `schema_version`
- `artifacts`                            *(list of files graded under `/app/out`)*
- `[task]` — name, description, keywords, authors
- `[metadata]` — difficulty, category, tags, time estimates
- `[verifier]` — timeout and environment mode
- `[agent]` — timeout
- `[environment]` — build timeout, internet flag, MCP servers

### `authors` convention

`authors` is an array of tables. Each entry uses a **role label in 2 words**
(not a personal name) in the `role` field, plus an `email`:

```toml
authors = [
    { role = "Task creator", email = "..." },
    { role = "Trajectory QC", email = "..." },
    { role = "Bundle QC",     email = "..." },
]
```

Add one entry per contributor, keeping role labels short (2 words) and
descriptive of the work performed.

---

## 8. Quick Checklist (Before Hand-Off)

Use this as the final QC gate for every bundle:

**Bundle root**
- [ ] `README.md`, `STRUCTURE.md`, `instruction.md`, `task.toml` present
- [ ] `environment/`, `solution/`, `tests/`, `trajectories/` present
- [ ] No stray files at the root

**`trajectories/<model>/`**
- [ ] Exactly `run_1` … `run_8`
- [ ] Exactly one `pass_summary.json` (named exactly this)
- [ ] Nothing else at this level

**Per `run_N/`**
- [ ] Root contains only: `agent/`, `artifacts/`, `verifier/`, `config.json`,
      `report.json`, `result.json`, `trajectory_usage.json`
- [ ] `agent/` contains only `trajectory.json`
- [ ] `verifier/` contains only `ctrf.json`, `reward.json`, `reward_raw.json`,
      `reward-details.json`, `score.json`, `test-stdout.txt`
- [ ] `score.json` field order matches §6
- [ ] `artifacts/` contents are **untouched** — matches whatever the run
      produced
- [ ] None of the "forbidden files" from §4 remain

**`task.toml`**
- [ ] Parses cleanly under Python `tomllib`
- [ ] `authors` uses the `role` + `email` convention from §7

If every box is ticked, the bundle is ready.
