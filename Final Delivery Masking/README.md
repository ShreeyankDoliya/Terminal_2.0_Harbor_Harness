# Final Delivery Masking

Replace a task's name with one deterministic UUIDv5 everywhere it appears, so a
delivered bundle cannot be traced back to the authored task.

A bundle ready for delivery still names itself in nine or ten places: the
directory, `[task] name`, the oracle's header comment, the verifier's docstring,
the `environment/Dockerfile` label, the `TRUTH.md` title and provenance block,
and the `task_name` / `trial_name` / `trial_uri` / `task_id.path` fields inside
every recorded trajectory. Masking rewrites all of them in one pass and then
proves, byte by byte, that nothing survived.

## The identifier

```
MASK_NAMESPACE = uuid5(NAMESPACE_URL, "https://ethara.ai/anubis/final-delivery-masking")
               = 6ade1436-3d67-5d4f-b47a-0bd4590db73d

identifier     = uuid5(MASK_NAMESPACE, "<original bundle directory name>")
```

Derived, never random, so two operators on two machines get the same answer and
the mapping can be recomputed from the slug alone if a manifest is ever lost.
The namespace literal is asserted on import: edit the seed and `mask_lib` refuses
to load, because a changed namespace would renumber every task already delivered.

**Derivation takes the slug, not the bundle bytes.** Bytes change whenever a QC
fix lands. An identifier that moved with the bytes would deliver the same task
twice under two names.

Every derived identifier is checked against the bundle-name rule
`^[a-z0-9][a-z0-9-]{2,63}$` that `Input_Bundle_QC/structure_qc.py` applies to the
directory (S1). A canonical dashed UUID satisfies it, so the masked directory
needs no escaping.

## What is rewritten

| Spelling | Becomes | Why it is handled separately |
|---|---|---|
| `session-watermark-settlement` | the full UUID | the slug, which also covers `terminal-bench/<slug>` |
| `session_watermark_settlement` | the UUID with underscores | a dashed UUID would not parse as an identifier or import |
| `Session Watermark Settlement` | the full UUID | prose headings name the task as plainly as the slug |
| `<slug truncated to 32>__9qDm7tL` | `<uuid truncated to 32>__9qDm7tL` | Harbor builds trial names as `task_name[:32] + "__" + suffix`, so a 36-char UUID truncates where a short slug did not |

The trial-name rule is applied before the bare-slug rule. Reversed, a trajectory
directory would be rewritten to the full 36 characters and stop matching any name
Harbor can produce.

`--extra-term` adds literals for internal codenames or ticket ids.

## What is deliberately left alone

- **Authors.** `authors = [{ name = "...", email = "...@ethara.ai" }]` stays.
  The already-delivered reference bundle keeps its author, and
  `structure_qc.py` T14 hard-fails placeholder names, so a masked author would
  not pass QC.
- **Canary lines.** `harbor-canary GUID ...` and `ENGRAM-CANARY-...` are leak
  tripwires; `scripts/validate_adapter.py` fails when they surface where they
  should not. Rewriting one disarms the trap. The masker counts them and reports
  that they survived.
- **`solve_py_sha256`, `task_checksum`, `language`.** These describe the shipped
  bytes, not the task's identity.
- **Container paths.** `/app/...` is the runtime contract and must survive
  untouched, so only `/Users/...` and `/home/...` are rewritten.

## Host paths

Recorded trajectories quote the authoring machine's absolute paths in
`task_id.path`, `config.task.path`, `trials_dir` and `trial_uri`. Those name the
operator's account and the private staging tree a task came from, and
`.kiro-staged-tasks` alone discloses the tooling. They are rewritten onto one
neutral root by default; `--keep-host-paths` opts out.

| Before | After |
|---|---|
| `/Users/op/terminal-harbor-harness-v4/.kiro-staged-tasks/<uuid>` | `/<uuid>` |
| `file:///Users/op/h4/Output/<uuid>-pass1/<uuid32>__bJuYdnn` | `file:///<uuid>/<uuid32>__bJuYdnn` |
| `/Users/op/Documents/17 oct qc new/.../<uuid>` | `/<uuid>` |
| `/Users/op/notes.txt` | `/notes.txt` |
| `/app/out/report.json` | unchanged |

A path that already names the masked task keeps everything from that component
onward, so the record still reads as a task directory. A path that names no task
keeps only its final component, because every component above it is the
authoring machine's private tree. The `file://` scheme is preserved.

Scrubbing runs **after** the name substitution: anchoring on the identifier only
works once the slug has already become the identifier.

Two patterns are needed. Authoring paths contain spaces
(`/Users/op/Documents/17 oct qc new/...`), but a space-tolerant pattern would
swallow the prose following a path mentioned in a sentence. Inside a JSON string
the closing quote is an unambiguous terminator, so the quoted form is matched
separately and may contain spaces; bare paths in prose stop at whitespace.

## `solution/TRUTH.md` provenance

Default `--provenance rewrite` repoints `uuid`, `instance_id` and `task_name` at
the masked identity while keeping `solve_py_sha256`. The `uuid` field matters:
slug substitution alone would leave an internal identifier that still resolves to
the task in our own records.

`--provenance strip` deletes the whole fenced block, matching the already-shipped
reference bundle, which carries no provenance at all.

## Usage

Preview is the default. Nothing is written without `--apply`, and the source
bundle is never modified in either mode.

```bash
cd "Final Delivery Masking"

# one bundle
python3 mask_bundle.py "<tasks>/collateral-gated-settlement-ladder" --out /delivery
python3 mask_bundle.py "<tasks>/collateral-gated-settlement-ladder" --out /delivery \
        --apply --manifest ~/internal/mask_map.json

# a whole tree, nested by QL and author, into one flat delivery root
python3 mask_batch.py "<tasks>/Pass@1_New" --out /delivery \
        --manifest ~/internal/mask_map.json --apply

# require the three canonical recorded-run metadata files in every run
python3 mask_batch.py "<tasks>/Perfect_for_Delivery" --out /delivery \
        --manifest ~/internal/mask_map.json \
        --ensure-trajectory-metadata --apply

# prove it
python3 verify_mask.py /path/to/delivery/<uuid> --slug session-watermark-settlement \
        --qc ../Input_Bundle_QC
python3 verify_mask.py /delivery --manifest ~/internal/mask_map.json
```

Useful flags: `--uuid` pins an identifier to re-deliver a task under the name it
already shipped with; `--slug` supplies the original name when the directory has
already been renamed; `--only` restricts a batch run; `--namespace` overrides the
derivation namespace; `--keep-host-paths` leaves the authoring machine's paths
in place.

`--ensure-trajectory-metadata` guarantees the canonical files
`trajectory_usage.json`, `verifier/reward-details.json`, and
`verifier/reward_raw.json`. The masker first copies a real file already present
in the bundle, including the older `output/trajectory/.../Run N/` layout. If no
real copy exists, it creates a deterministic record from `result.json`,
`config.json`, and `agent/trajectory.json`; unavailable usage fields are `null`,
and synthesized reward details are explicitly marked instead of inventing
criterion-level reasoning. The source bundle remains untouched.

## The mapping manifest

The manifest is the only artifact that reverses the masking, so it must stay on
our side of the hand-off. Both scripts refuse to write it at or under `--out`.
Batch mode requires `--manifest` so no run loses the mapping by accident.

It records the namespace, the derivation rule, every slug and identifier, and
which files changed with counts.

## Verification

`verify_mask.py` reads every shipped file as **bytes**, so a leak inside a SQLite
page or a spreadsheet is caught as surely as one in the TOML, and it checks the
relative paths too.

| Check | Asserts |
|---|---|
| M1 | the directory is a canonical v5 UUID |
| M2 | the slug re-derives to that UUID under the namespace |
| M3 | `[task] name` is `terminal-bench/<directory>` (`structure_qc` T13) |
| M4 | no spelling of the slug survives in any content or path |
| M5 | the five required root entries are present |
| M6 | no `.DS_Store`, `__pycache__` or editor spill reached the delivery |
| M7 | the provenance block carries only the masked identity |
| M8 | all four `Input_Bundle_QC` scripts still pass (with `--qc`) |
| M9 | no authoring-machine home or temporary path survives in any delivered file |
| M10 | every recorded run carries one absolute delivery path, integer check weights and no placeholder tool version |

A failure exits non-zero and names the file and the count.

## Recorded-run metadata

Harbor and rewardkit record three shapes a delivery must not ship as captured,
so every `trajectories/<model>/run_*` directory is normalized:

| Field | Captured | Delivered | Why |
|---|---|---|---|
| `config.json` `task.path`, `trial_name`, and `trials_dir`; `result.json` task paths, `trial_name`, and `trial_uri`; `trajectory_usage.json` `_diagnostics.task_path` and `trajectory_id` | `/delivery/<uuid>-pass1/...`, `/var/folders/.../regrade-task-058`, or `regrade-task-058__YYELNDN` | `/<uuid>`, with trial names rewritten as `<uuid[:32]>__<suffix>` and URIs as `file:///<uuid>/<trial>` | a delivery exposes one absolute path and one UUID-derived trial identity per bundle; local staging and regrade aliases are provenance |
| `verifier/ctrf.json` `results.tool.version` | `"unknown"` | the key is absent | rewardkit writes the block before it can read pytest's version, and a placeholder version cannot be told apart from a real one |
| `report.json` and `verifier/ctrf.json` `weight` | `3.0` | `3` | weights are whole numbers by contract, and a float round-trips as `3.0`, which reads as fractional |

A `/delivery` path that does not name this bundle (a scratch file, another task)
is left alone, and the pass is idempotent: a normalized run reports no change.
`--keep-run-metadata` opts out and ships the capture verbatim.

## Binary inputs

A task name inside a `.sqlite`, `.xlsx` or `.docx` cannot be rewritten: the UUID
is a different length, and the container's offsets and checksums would no longer
match. The masker copies such files untouched, reports them as `binary_leaks`,
and exits 1. Regenerate those inputs from a name-free source and mask again.

## Guarantees

- **Idempotent.** Masking twice is byte-identical; the destination is rebuilt
  rather than merged, so no stale file from an earlier run survives.
- **Non-destructive.** The source bundle is read-only throughout, and masking a
  bundle onto itself is refused.
- **Previewable.** A dry run reports the same files and the same counts as the
  run that writes.

## Tests

```bash
python3 -m pytest tests/test_masking.py -c /dev/null
```

30 tests cover the pinned namespace, determinism, Harbor's trial-name
truncation, host-path scrubbing in all four shapes, provenance in both modes,
idempotency, source immutability, dry-run/apply agreement, spill removal,
canonical trajectory metadata copy/synthesis, binary refusal, canary survival,
manifest containment, and nested-tree discovery.

## Files

| File | Role |
|---|---|
| `mask_lib.py` | derivation, spelling variants, copy and rewrite, manifest |
| `mask_bundle.py` | one bundle |
| `mask_batch.py` | a tree, with collision detection across derived identifiers |
| `verify_mask.py` | the M1-M10 proof, optionally plus the four QC scripts |
| `tests/test_masking.py` | the contract suite |
