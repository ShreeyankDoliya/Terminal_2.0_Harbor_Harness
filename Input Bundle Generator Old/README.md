# Input Bundle Generator

Tooling for authoring Harbor-runnable **input bundles** (agentic terminal-task
directories) that conform to a single canonical format.

An **input bundle** is one self-contained task directory that Harbor can drive
end-to-end:

```
harbor run --path /path/to/<bundle-name> --agent oracle --env docker
```

This folder ships:

| File | What it is |
|------|------------|
| `FORMAT_SPEC.md` | The authoritative format spec. Every bundle must match it. |
| `CHEAT_VECTORS.md` | Matrix of known agent cheats and the concrete mitigation the format requires. |
| `AUDIT_NOTES.md` | Where this format sits relative to the upstream `README (2).md` guide and Harbor's binary-reward memo. |
| `generate_bundle.py` | Scaffolds an empty compliant bundle at a target path. Every generated file has clearly marked `TODO:` sections. |
| `validate_bundle.py` | Lints an existing bundle against `FORMAT_SPEC.md`. Zero-warning pass is required before a bundle ships. |
| `templates/` | The literal template files copied by `generate_bundle.py`. Editing a template edits the shape of every future bundle. |

There is exactly one authoritative bundle already checked in against this format:

```
../harness/Tasks_INPUT/snapshot-index-recovery/
```

It is treated as the canonical worked example. Every line of `FORMAT_SPEC.md` is
either satisfied by it or explicitly annotated as an optional field.

---

## Why this exists

Harbor tasks look simple on the surface (`instruction.md`, `task.toml`,
`environment/`, `solution/`, `tests/`) but the details that make a task
train-able, grade-able and cheat-resistant are not surface-level. They are
scattered across:

- The **`README (2).md`** authoring guide (agent visibility rules, prose
  fields, Dockerfile rules).
- The `qtm-format-recovery` bundle (weighted rubric, negative tests, hidden
  eval seed).
- The `telemetry-codec-recovery` bundle (bidirectional recovery, separate
  verifier mode, refined explanations).
- The **`harbor-binary-reward.md`** memo (why binary 0/1 rewards break training
  and how fractional rewards recover the signal).

This folder is the union of those constraints, expressed in one place, with
tooling to keep new bundles in line.

---

## Quick start

### Author a new bundle

```bash
cd "/Users/macbookpro/Desktop/Input_Bundle_Generator_Anubis/Input Bundle Generator"

# Scaffold an empty bundle at the standard location:
python3 generate_bundle.py \
    --name my-new-task \
    --out ../harness/Tasks_INPUT/

# Edit the TODO markers left in:
#   ../harness/Tasks_INPUT/my-new-task/instruction.md
#   ../harness/Tasks_INPUT/my-new-task/task.toml
#   ../harness/Tasks_INPUT/my-new-task/README.md
#   ../harness/Tasks_INPUT/my-new-task/environment/Dockerfile
#   ../harness/Tasks_INPUT/my-new-task/solution/solve.py
#   ../harness/Tasks_INPUT/my-new-task/tests/test_output.py
#   ../harness/Tasks_INPUT/my-new-task/tests/rubric.json
#   ../harness/Tasks_INPUT/my-new-task/tests/test_weights.json

# Regenerate the shipped data corpus (labelled + unlabelled tiers)
# from the seeds you set inside tests/test_output.py:
python3 ../harness/Tasks_INPUT/my-new-task/tests/test_output.py environment

# Lint against the format spec:
python3 validate_bundle.py ../harness/Tasks_INPUT/my-new-task/

# Dry-run oracle & no-op end-to-end on Docker:
harbor run --path ../harness/Tasks_INPUT/my-new-task/ --agent oracle --env docker
harbor run --path ../harness/Tasks_INPUT/my-new-task/ --agent nop    --env docker
```

The bundle is ready to ship when `validate_bundle.py` prints zero errors AND
the oracle scores `1.000` AND `nop` scores `0.000`.

### Lint an existing bundle

```bash
python3 validate_bundle.py ../harness/Tasks_INPUT/snapshot-index-recovery/
```

Exit code `0` means every rule in `FORMAT_SPEC.md` passes. Any non-zero exit
means at least one rule failed; the failing rule is printed with its
`FORMAT_SPEC.md` section reference.

---

## Where things live

```
Input_Bundle_Generator_Anubis/
├── Input Bundle Generator/     ← YOU ARE HERE (this folder)
│   ├── README.md
│   ├── FORMAT_SPEC.md
│   ├── CHEAT_VECTORS.md
│   ├── AUDIT_NOTES.md
│   ├── generate_bundle.py
│   ├── validate_bundle.py
│   └── templates/
│       ├── instruction.md
│       ├── task.toml
│       ├── README.md
│       ├── environment/Dockerfile
│       ├── solution/solve.sh
│       ├── solution/solve.py
│       ├── tests/Dockerfile
│       ├── tests/test.sh
│       ├── tests/test_output.py
│       ├── tests/test_weights.json
│       └── tests/rubric.json
├── harness/
│   └── Tasks_INPUT/
│       ├── qtm-format-recovery/           ← existing
│       ├── telemetry-codec-recovery/      ← existing
│       └── snapshot-index-recovery/       ← the canonical bundle authored against this format
├── README (2).md                            ← upstream authoring guide
└── harbor-binary-reward.md                  ← Harbor reward-signal memo
```

---

## What a compliant bundle looks like

Full directory shape (every entry is mandatory unless noted `optional`):

```
<bundle-name>/
├── instruction.md              agent-visible task description (<1500 tokens)
├── task.toml                   Harbor + guide dual-schema configuration
├── README.md                   human-visible prose (difficulty / solution / verification explanations)
├── environment/
│   ├── Dockerfile              agent image (digest-pinned public.ecr.aws base)
│   └── data/                   agent-visible files (spec doc, labelled samples, unlabelled challenges)
└── solution/
    ├── solve.sh                oracle dispatcher (chmod +x)
    └── solve.py                oracle reference implementation
└── tests/
    ├── Dockerfile              verifier image (pytest deps pinned)
    ├── test.sh                 verifier entrypoint; writes reward.json + reward.txt + ctrf.json (chmod +x)
    ├── test_output.py          self-contained encoder + tests + eval corpus regenerator
    ├── test_weights.json       per-test signed weights (positive total drives reward denominator)
    └── rubric.json             LLM-judged behavior criteria (grades process, not outputs)
```

See `FORMAT_SPEC.md` for the exact contents required in each file.
