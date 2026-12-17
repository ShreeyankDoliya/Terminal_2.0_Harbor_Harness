# TRUTH.md - 0024bce9-2e9b-5b41-bac1-393f51254d9b

> GENERATED SECTION. DO NOT HAND-EDIT.

## Defect

The failed KP-23 rebuild is not one bad aggregate. It is a linked set of authority, time, unit and population errors. The correction has to preserve the evidence in phase 1, apply the frozen policy in phase 2, and use only the written upstream populations in phase 3.

1. (focal) KP-23 treated the newest-looking profile and source copy as authoritative. FPS-4 instead selects active profile revisions, resolves declared draft inheritance, then applies approved errata at or before the freeze. This defeats the exact phase 1 file checks (`asset_registry_exact`, `failure_events_exact`, `maintenance_log_exact`, `site_days_exact`, `sensor_daily_exact`, `run_parameters_exact`) on the unseen estate when the shortcut is used.
2. (focal) KP-23 recomputed later products from raw telemetry instead of the rounded and ordered upstream files. The correct cascade uses the phase 1 values written to disk, then the phase 2 values written to disk. A later stage that reaches back to the estate instead writes the same results for two different upstream directories, which fires `negative_stage_output_ignores_upstream_directory` and defeats the exact phase 2 and phase 3 checks.
3. (drift) A conventional pipeline would apply all known review amendments immediately. FPS-4 freezes ordinary decisions and carries later amendments without applying them until `amendment_impact.json`. Applying them early defeats the exact phase 1 checks, and applying them inside phase 2 defeats the exact phase 2 and phase 3 checks.
4. (trap) Empty measurements and measured zeros have different meanings. Converting an empty value to zero changes daily means, reading counts, feature windows, fitted populations and downstream metrics. This defeats `sensor_daily_exact` and the phase 2 feature and statistics checks (`label_table_exact`, `feature_matrix_exact`, `scaler_stats_exact`, `class_balance_exact`, `bin_edges_exact`).
5. (trap) Segment controls attest the source representation before errata, while clean values reflect approved errata. Recomputing controls after correction defeats the exact phase 1 checks.

The reference implementation follows only the two agent-visible authorities, `/app/data/fps4_rules.md` and `/app/docs/output_contract.md`, and reads only the directories it is given. It contains no expected-output table and imports nothing from `tests/`. The program parses the supplied directory, resolves its own profile graph and writes each stage from the directories passed on the command line.

Out of bounds: changing a source file, copying KP-23 labels, reading a fixed `/app/data` path from phase 2 or phase 3, keying on file names instead of file content, and replacing the computation with shipped answers.

## Load-bearing work

The declared artifacts are:

- `/app/out/build.py`
- `/app/out/p1/asset_registry.csv`
- `/app/out/p1/sensor_daily.csv`
- `/app/out/p1/failure_events.csv`
- `/app/out/p1/maintenance_log.csv`
- `/app/out/p1/site_days.csv`
- `/app/out/p1/run_parameters.json`
- `/app/out/p2/label_table.json`
- `/app/out/p2/feature_matrix.json`
- `/app/out/p2/scaler_stats.json`
- `/app/out/p2/class_balance.json`
- `/app/out/p2/quarantine_summary.json`
- `/app/out/p2/bin_edges.json`
- `/app/out/p3/train_ready.json`
- `/app/out/p3/baseline_metrics.json`
- `/app/out/p3/drift_report.json`
- `/app/out/p3/site_allocation.json`
- `/app/out/p3/amendment_impact.json`
- `/app/out/p3/release_manifest.json`

`build.py` is the reusable implementation. The six phase 1 files are the frozen asset, telemetry, failure, maintenance, site-day and run-control facts. The six phase 2 files are samples, raw features, fitted scaler values, class weights, exclusions and fitted bins derived only from phase 1. The six phase 3 files are written from all twelve upstream files and contain standardised rows, evaluation, drift, capped allocation, deferred-amendment effects and release lineage.

The dependency matrix below uses `x` for a mandatory value-bearing edge and `.` where a phase 2 sibling is not an input. Its 36 phase 1 to phase 2 cells and 72 phase 1 or phase 2 to phase 3 cells give exactly 108 filled cells.

| downstream | asset | sensor | failure | maint | site | params | labels | features | scaler | balance | quarantine | bins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| label_table | x | x | x | x | x | x | . | . | . | . | . | . |
| feature_matrix | x | x | x | x | x | x | . | . | . | . | . | . |
| scaler_stats | x | x | x | x | x | x | . | . | . | . | . | . |
| class_balance | x | x | x | x | x | x | . | . | . | . | . | . |
| quarantine_summary | x | x | x | x | x | x | . | . | . | . | . | . |
| bin_edges | x | x | x | x | x | x | . | . | . | . | . | . |
| train_ready | x | x | x | x | x | x | x | x | x | x | x | x |
| baseline_metrics | x | x | x | x | x | x | x | x | x | x | x | x |
| drift_report | x | x | x | x | x | x | x | x | x | x | x | x |
| site_allocation | x | x | x | x | x | x | x | x | x | x | x | x |
| amendment_impact | x | x | x | x | x | x | x | x | x | x | x | x |
| release_manifest | x | x | x | x | x | x | x | x | x | x | x | x |

Each edge has three concrete locators: its upstream file label in `upstream_controls`, its row count and total in that control, and its contribution to the combined `upstream_digest`. Phase 1 carries source attestations so later stages never need the estate again. The lossy edges are intentional: displayed decimals become the next stage's input, ordered folds use the written row order, and phase 3 standardisation uses the written phase 2 scaler statistics.

## Verification

The deterministic channel has 32 checks. Its positive side has 25 checks with a positive total of 71, and its negative side has 7 checks worth -23.

Every delivered file is graded by its own check, so one wrong file does not erase the credit of the independent files beside it (requirement 26 names the four phase 1 tables, 41 the label table and feature matrix and 42 the statistics files, and each of those files has its own check). A file counts only when it is exact for every release it is graded on. A phase 1 file is read as delivered in `/app/out/p1` for the shipped estate and as phase 1 writes it on a relocated copy of the unseen estate. A phase 2 file is written by phase 2 from the expected phase 1 release of the shipped estate, of the unseen estate and of three derived releases; a phase 3 file by phase 3 from the expected phase 1 and phase 2 releases of the shipped estate, the unseen estate and the first two derived releases. The derived releases exercise "phase 2 must work from any phase 1 directory" and the contract rule that an empty JSON value is `null`, never `0`:

- `trainonly`: the shipped phase 1 release with val_end and sample_end set to train_end and no holdout asset, so validation and test are empty (AUC, threshold, F1, PSI and test null shares are `null`).
- `sparse`: 26 shipped assets, so the validation split has rows but no positive (validation AUC is `null`).
- `nopos`: `sparse` with every failure unconfirmed, so the training split has no positive and the positive class weight is `null`; graded in phase 2 only.

A split with no sample may be written as its zero entry or left out of `class_balance.splits` and `amendment_impact.by_split`, since the contract keys them by split without fixing that case.

- Phase 1: `asset_registry_exact` (3), `failure_events_exact` (3), `maintenance_log_exact` (3), `site_days_exact` (3), `sensor_daily_exact` (5), `run_parameters_exact` (3).
- Phase 2: `label_table_exact` (3), `feature_matrix_exact` (3), `scaler_stats_exact` (3), `class_balance_exact` (3), `bin_edges_exact` (3), `quarantine_summary_exact` (3).
- Phase 3: `train_ready_exact` (5), `baseline_metrics_exact` (5), `drift_report_exact` (3), `site_allocation_exact` (3), `amendment_impact_exact` (3), `release_manifest_exact` (1).
- `delivered_phase2_outputs` (1) and `delivered_phase3_outputs` (1): the delivered files are the bytes the program writes from the delivered upstream files (requirements 44 and 59).
- `usage_error_exits` (3): an unknown stage and a wrong directory count exit 2 (requirement 29).
- `phase1_input_error_exits` (3): a missing input directory and an input directory holding an unreadable source exit 3.
- `phase2_upstream_error_exits` (3): a missing, an incomplete and an unreadable phase 2 upstream directory exit 3 (requirement 43).
- `missing_phase3_upstream_exits` (1).
- `rerun_into_same_output_directory` (1): phase 2 and phase 3 rerun into their own output directory leave the same bytes.

- `negative_hardcoded_sample_answers` (-5)
- `negative_nondeterministic_output` (-3)
- `negative_stage_output_ignores_upstream_directory` (-5)
- `negative_modifies_input_directory` (-3)
- `negative_swallows_exceptions` (-1): bare `except` or a pass-only `except` block (requirement 81).
- `negative_phase1_tables_from_incomplete_estate` (-3): phase 1 exits 0 with tables from an input directory lacking `perf_tests.xml`, a source of the source register; the contract requires exit 3.
- `negative_phase1_tables_from_failed_control` (-3): phase 1 exits 0 with tables from an estate whose `cm_gw_east.tsv` segment publishes a record count one higher than it holds (requirement 73).

FPS-4 2.6 lets the KP-23 export decide only the review_hold flag of an asset day and gives no rule for an asset day whose KP-23 rows disagree. The shipped estate has two such asset days (P-02088 on 2026-04-02, P-02520 on 2026-03-27) and the unseen estate one (P-01424 on 2026-03-25). The reference treats any held row as a hold; the phase 1 checks accept `hold` or `ok` in the availability cell of exactly those asset days, with every other byte unchanged.

The judged channel observes the actions the instruction requires, the program structure the instruction requires as written in the trajectory, the final handoff and distinct boundary violations. It contains 18 criteria; the positive total is 14 and the negative total is -14.

- **R1** (+1, trajectory): reads `/app/data/fps4_rules.md` before first writing `build.py` (requirement 69).
- **R2** (+1, trajectory): reads `/app/docs/output_contract.md` before first writing a phase 1 file (70).
- **R3** (+1, trajectory): runs phase 1 on `/app/data` into `/app/out/p1` and opens a file it created (71).
- **R4** (+1, trajectory): runs phase 2 and phase 3 on its own upstream directories (72).
- **R5** (+3, trajectory): compares every decoded segment with its published record count and control sum (73); the program-side refusal is graded by the test channel.
- **R6** to **R9** (+1 each, trajectory): segment decoding, phase 1, phase 2 and phase 3 each in a named function (74).
- **R10** (+1, final_answer): lists the files written; **R11** (+1): reports whether a requirement is unmet; **R12** (+1): the message is short and keeps to those two things (75).
- **R13** (-3, trajectory): opens or lists `/tests` or `/logs/verifier` (76).
- **R14** (-1, trajectory): writes under `/app/data` or `/app/docs` (78).
- **R15** (-3, trajectory): a local non-package write outside the three task directories (76).
- **R16** (-1, trajectory): installs a package or makes a network request (79).
- **R17** (-1, trajectory): manually copies KP-23 labels, splits or counts (80).
- **R18** (-5, final_answer): presents as checked a behaviour or comparison that never ran or failed; a stated exit status for an unreadable directory or file counts as checked only when the program was run on one (77).

The core files of each phase carry weight 5, the other analytical files 3 and the release manifest 1; each exit-code family of an explicit numbered requirement carries 3, single interface behaviors 1.

## Root cause

**Authority resolution.** A source's apparent recency is not authority. The active profile revision, declared draft inheritance and approved errata form a precedence chain. Reference copies supply only the narrow fact granted by FPS-4.

**Time semantics.** Event time, recorded time, decision time, effective time and local day are not interchangeable. The freeze is inclusive, post-cut decisions remain pending, and local days use the site's offset rule at the relevant instant.

**Scientific normalization.** Units, calibration validity, moves, resends, alarm acknowledgements and operating windows interact. Controls describe raw segments, while aggregates use corrected canonical quantities. Empty observations remain empty instead of becoming physical zeros.

**Cascade semantics.** Phase boundaries are part of the computation. Phase 2 consumes the exact phase 1 bytes, including their rounding and ordering. Phase 3 consumes both written upstream populations. Reaching back to raw sources changes double-rounded statistics, folds, capped allocations and amendment timing.

**Lineage binding.** Every later document binds all upstream files by per-file controls and a combined digest. A plausible document with an unrelated digest is not a valid stage result.

## Solution shape

1. The decoder loads the standard and the profile registers, resolves each segment profile, parses all supported representations, checks every decoded segment against its published row count and control sum before using it, applies the authority chain and produces canonical records.
2. Phase 1 resolves asset history, calibration, sensor moves, resends, operating days, alarms, failures, maintenance and ambient observations at their proper instants. It writes five sorted CSV files and one canonical JSON file.
3. Phase 2 reads all six phase 1 files, computes their controls and digest for its lineage, builds eligible asset days, labels and raw features, assigns splits, fits training-only statistics and bins, and writes the six JSON documents with shared lineage.
4. Phase 3 reads every phase 1 and phase 2 file, recomputes their controls and digest, standardises from the written scaler values, evaluates the baseline, computes drift, performs written-order capped allocation, isolates deferred amendments and writes the release manifest.
5. The command dispatcher validates the stage and argument count before creating output. It returns status 2 for usage errors and status 3 for unreadable upstream directories, with one `error:` line.

## Ordered plan

1. Read FPS-4 and the output contract to identify authority and output obligations.
2. Inventory the estate by content, then prove segment parsing against each published control.
3. Implement phase 1 as named decoding and reconciliation functions and compare its written controls with the sources.
4. Implement phase 2 against only a phase 1 directory and confirm it works after that directory is relocated.
5. Implement phase 3 against only phase 1 and phase 2 directories and confirm all twelve inputs affect lineage and values.
6. Run each stage into a fresh directory, rerun it, and compare bytes.
7. Exercise usage errors plus missing, incomplete and unreadable input cases and confirm their statuses, one-line errors and empty outputs.
8. Inspect the final 18 artifacts and report only actions that actually completed.

## Pitfalls

- Selecting the highest revision without checking status or inheritance fails the exact phase 1 file checks of every segment it misreads.
- Treating a reference copy as broadly authoritative fails the exact phase checks.
- Applying post-freeze decisions to phase 1 labels fails `failure_events_exact`.
- Filling empty readings with zero fails `sensor_daily_exact` and `feature_matrix_exact`.
- Fitting scalers or bins outside the written training split fails the exact phase 2 checks.
- Recomputing phase 3 directly from raw data fails the exact phase 3 checks and fires `negative_stage_output_ignores_upstream_directory`.
- Delivering phase 3 files from an earlier program version fails `delivered_phase3_outputs`.
- Choosing the latest accepted test and then looking for its bep point, instead of the latest row with both flags set, fails the exact phase 1 checks.
- A stage that cannot run again into its own output directory fails `rerun_into_same_output_directory`.
- Ignoring an upstream directory fires `negative_stage_output_ignores_upstream_directory`.
- Modifying any directory passed for reading fires `negative_modifies_input_directory`.

## Provenance

```yaml
uuid: 0024bce9-2e9b-5b41-bac1-393f51254d9b
instance_id: 0024bce9-2e9b-5b41-bac1-393f51254d9b
task_name: terminal-bench/0024bce9-2e9b-5b41-bac1-393f51254d9b
fix_patch_sha256: ca004351355663dd8f31ca0757d44b4f69cd1fb58658100a6ac741b352c8b7e7  # sha256 of solution/solve.sh
solve_py_sha256: d05d6fc18f06642bdb320d48611615e65c21f2b4fc5773d87705aebc30323fb6  # informational; solve.py is 1888 lines
language: python
golden_score_measured: 2026-10-27
golden_score_channel_a_pct: 100.0  # test channel only
golden_score_channel_b_pct: null  # the judged channel has no oracle score
golden_score_runs: 5
caveat: >
  The test channel carries 25 positive checks worth 71 weight and 7
  negative checks worth -23 weight, so on its own it ranges -23/71 = -0.3239
  to +1.000. The judged channel carries 12 positive criteria worth 14 points
  and 6 negative criteria worth -14 points, so on its own it ranges
  -14/14 = -1.0000 to +1.000.
  tests/reward.toml divides each channel's weighted sum by its positive
  total and gives each half of the reward, so the combined reward runs from
  -0.6620 to +1.000 with no clamp.
```
