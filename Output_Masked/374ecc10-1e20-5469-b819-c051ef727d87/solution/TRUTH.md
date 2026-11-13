# TRUTH.md - 374ecc10-1e20-5469-b819-c051ef727d87

## Defect

There is no broken program to repair: nothing in the extract is code, and the deliverable is a new
reusable program, `/app/out/derive_report.py DATA_DIR OUT_DIR`, that settles any extract of the
Tamsin Rights Collective and writes nine exact JSON reports, plus a final message with ten what-if
answers. The shipped extract in `/app/data` is one six-cycle settlement period (2025-10-06 to
2025-11-17): 72 member stations, 5,009 broadcast plays, 22,994 monitoring logs written by twelve
monitoring posts that belong to four monitoring vendors, post codes, post classes, a vendor roll,
licence classes, works, region bounds, the Rights Audit Office bulletin (192 audited plays), the
register of adopted trims and a parameter file, governed by four documents (`royalty_standard.md`,
`standard_errata.md`, `record_dictionary.md`, `report_layout.md`). Seventeen files, 29,170
lines. Every log value carries a post trim and, on a relay log, a vendor trim that no file lists;
the bulletin is the only evidence for them, and each audited play pins only the sum of the trims of
its qualifying logs inside a rounding window. The numbered items below are what a solver must work
out; none of them is a fault in shipped code.

1. (focal) Two trim families recovered by one joint fit (royalty_standard.md 3.3, 4.1, 4.2, 4.4,
   4.5). A listed play with n qualifying logs and audited airtime Y (tenths) bounds the sum S of its
   log values to `2nY - n <= 2S < 2nY + n`, so the trims enter only as the sum of n post trims plus
   the vendor trims of its relay logs. Twelve post trims (49 values each) and four vendor trims (41
   values each) are coupled through shared plays: 16 unknowns, about 5.4e26 complete assignments,
   at a measured 7.2 microseconds per assignment about 1e14 years, while interval propagation over
   the windows and their pairwise differences plus a pruned depth-first search settles the shipped
   extract in 0.012 s. No single play settles one trim, and fitting the post family alone
   leaves no assignment that agrees with the bulletin. Defeats every held-out check.
2. (focal) Trims change partway through the period (4.3, 4.5). A trim changes only at a cycle start
   and the trims in force are those of the history with the fewest changes that agrees with the
   bulletin. Every held-out extract carries changes: one change (101, 105, 109, 113, 117, 119, 123), a change and a change
   back (102, 107, 112, 115, 120), two trims changing at different cycles (103, 106, 110, 114, 118, 121, 124) and a vendor trim and a post trim
   changing at the same cycle (104, 108, 111, 116, 122). Each extract's own bulletin pins every trim in every cycle and every change
   cycle uniquely; the shipped extract keeps every trim constant, so a constant fit validates on it.
   Defeats every held-out check.
3. (focal) The void rule (4.6, report_layout.md Byte form). When no history agrees, or when two
   admissible histories give a qualifying log different trims, no report is issued and the program
   exits non-zero. Defeats `rejects_bulletin_admitting_two_trims`,
   `rejects_bulletin_admitting_no_history` and `rejects_bulletin_admitting_two_change_cycles`.
4. (focal) The spine, the credited airtime, completes across two documents and a lookup chain:
   the mean of the log values rounded half up to a tenth (royalty_standard.md 3.1) with the minimum
   count (3.2), while qualification, revisions and the airtime of a log live in record_dictionary.md
   sections 4 to 6. A log's value needs logs.csv -> post_codes.csv (code at the play instant) ->
   posts.csv (class and service) -> post_classes.csv (unit) -> vendor_roll.csv (vendor at the play
   instant) -> trims. Every downstream figure consumes it. Defeats every held-out check.
5. (focal) Stage 1, rotation screening, is order sensitive (5.2, 5.3): features are taken by greater
   credited airtime, then more qualifying logs, then the later instant, then the greater play number;
   a lead absorbs unsettled features of the same work from its instant inclusive to instant plus
   window exclusive. Two planted doublets of one work at a terms 0 station test the first two
   tie-breaks, each live in six extracts so that a misread tie-break costs about its share. The
   equal-log doublet (both plays with four logs) is live in 102, 105, 108, 111, 115 and 117; in every
   other extract its later play is one tenth longer and decides nothing. The textbook earlier-first
   order makes the earlier play the lead and absorbs the later, which changes the reports of 9
   extracts (107, 120 and 122 through equal-airtime pairs of their own data). The log-count doublet
   (equal credited airtime, the earlier play with four logs and the later with three) is planted in
   114, 119, 120, 122, 123 and 124; skipping the log-count step leads both plays, which changes the
   reports of those 6 extracts.
6. (focal) Stage 2, the allowance pool, consumes the stage 1 roles in settlement order (6.1, 6.2): with
   terms 0 only leads draw, so one misplaced role moves the balance for every later play of that
   station. Interacting terms bits (6.3, 6.4): bit 1 doubles the window, bit 2 lets rotation plays
   draw, and terms 3 runs the pool before screening, leads every fully covered feature and screens the
   rest with the window not doubled. Every extract, the shipped one included, holds stations with
   every terms value. Defeats every check that grades royalties (`shipped_reports_match` and every
   held-out check).
7. (drift) Two operands for two similar floors (5.1, 5.4): the feature floor reads the credited
   airtime and the rotation floor reads the unrounded mean, and each sentence names its operand and
   points to the other. Extracts 101, 104, 107, 110, 113 and 116 plant a play whose unrounded mean
   is 899.75 (credited 900) next to a lead of its work and a play whose unrounded mean is 599.67
   (credited 600); in every other extract the planted plays sit one tenth higher and decide nothing.
   Either swap changes the reports of 9 extracts (111, 114 and 120 through plays of their own data). What-if 5 turns on it (unrounded 1549.8 gives 1540, the credited operand gives
   1550).
8. (drift) The relay log is a two-leg figure (record_dictionary.md 6.2): its airtime is half of the
   converted figure, a half tenth rounded up. Using the raw figure leaves no trim history that agrees
   with the shipped bulletin. Defeats `shipped_reports_match` and every held-out check.
9. (drift) Errata E1 replaces section 7.3 (round each fee) with one rounding of the station's exact
   fee sum, and E2 restores the per-play rounding for the `public` segment only. Ignoring either
   changes the shipped reports. Defeats `shipped_reports_match` and every held-out check.
10. (trap) Post code reuse (record_dictionary.md 7.1): at one instant post A takes a new code and its
    old code passes to post B; logs are resolved at the play instant. Fires in 101, 103, 104, 105, 107, 108, 110, 111, 113, 114, 115, 117, 118, 120, 121, 123, 124.
11. (trap) Revisions (4.2): amendments replace, withdrawals remove, reverts restore the original
    whatever came before, in ascending log number, including an amendment that sets a flag. Fires in
    102, 104, 106, 108, 109, 111, 112, 114, 116, 117, 119, 120, 122, 123.
12. (trap) Flagged logs (`F`, `X`) do not qualify and are counted before the code and service checks
    (5.1). Fires in 102, 105, 106, 109, 112, 114, 116, 119, 121, 122; in the eight of them that also carry
    revisions (all but 105 and 121) one flagged log is cleared again by an amendment.
13. (trap) Half-open service intervals (record_dictionary.md 1.2): a post leaves service exactly at a
    play's instant and that play's log from it does not qualify. Fires in 103, 106, 110, 112, 115, 117, 122, 124.
14. (trap) Summer time ends exclusive (royalty_standard.md 1.2): a play exactly at `summer_end` already
    uses the standard offset and falls on the earlier civil day. Fires in 101, 104, 109, 113, 116, 119, 121, 124.
15. (trap) Region bounds include `area_from` and exclude `area_to` (8.1): a station sits exactly on a
    bound. Fires in 102, 107, 110, 114, 118, 122.
16. (trap) Busiest-day ties go to the earliest day (8.4): a planted tie between two or more days of one region.
    Fires in 101, 102, 104, 107, 109, 110, 113, 114, 116, 118, 119, 121, 122, 124.
17. (trap) A post moves between vendors mid-period (record_dictionary.md 7.3): its relay logs carry the
    vendor trim of the vendor at the play instant. Fires in 103, 106, 107, 111, 113, 116, 118, 120, 123, 124.
18. (trap) The unit exponent is stated per post class (6.1): class `H` posts write hundredths, converted
    to tenths half up before halving. Fires in 101, 105, 108, 110, 112, 115, 118, 120, 121.
19. (trap) Work codes are re-pointed (record_dictionary.md 8.3, domain specific): a work code names
    one work until an instant and another after it, so two plays under one code fall in different
    works for screening. Fires in 103, 105, 109, 111, 115, 117, 119, 123.

The reference solution (`solution/solve.py`) reads only the extract, applies revisions and
qualification, forms the bulletin windows, finds the smallest number of changes k for which some
placement of k changes agrees with the bulletin, proves that every agreeing placement with k changes
gives every qualifying log the same trims (raising otherwise), and settles the period. The checks in
`tests/test_output.py` generate each held-out extract from a fixed seed with known true trim steps
and compute the expected reports from those true trims with an implementation that shares no code
with the reference.

Out of bounds: no trim table ships, no expected report, digest or worked example ships, and while
the standard defines the trims in force by agreement with the bulletin (4.4, 4.5), the documents
never give a trim value, say which cycle a trim changes at, or say how to search for the history.

### Behaviour the documents do not state

- Evidence scale: extracts 101, 102, 103, 105, 106, 108, 109, 110, 112, 114, 115, 117, 119, 121, 122, 123, 124 carry thinned bulletins
  close to the fewest audited plays that still settle every trim and change cycle uniquely. They hold
  between 28 and 47 audited plays against 132 in the full held-out bulletins and 192 in the shipped one.
- Change cycles are recoverable only from the bulletin: the standard says when a trim may change and
  how the history in force is chosen (4.3 to 4.5), never which cycle.
- The register is signposted by inference only. `trim_register.csv` is described as "the register of
  trims the Collective adopted" (record_dictionary.md 9.2); the standard defines the audited airtime
  as the credited airtime (3.3) and the trims in force as those of the admissible history (4.5). With
  the register's values the shipped bulletin is reproduced for 18 of 192 plays, with all-zero
  trims for 8, with the trims in force for 192. 0 of 16 register rows equals the trim in
  force. No sentence calls the register stale.

### Trap cards

| Trap | Rule and line | Forward transform (generator) | Exact inverse (reference) |
|---|---|---|---|
| Code reuse | record_dictionary.md 7.1 | post A renamed, its old code given to post B at one instant | resolve code at play instant |
| Revisions | record_dictionary.md 4.2 | amend, withdraw, amend-then-revert, withdraw-then-revert, flag-setting amend | ascending log order, revert to original |
| Flags | record_dictionary.md 5.1 | four logs flagged, one unflagged by amendment | blank flag only |
| Service interval | record_dictionary.md 1.2 | post closes exactly at a play instant | half-open interval |
| Summer end | royalty_standard.md 1.2 | play exactly at `summer_end` | standard offset at the end instant |
| Region bound | royalty_standard.md 8.1 | station area equal to a bound | lower in, upper out |
| Busiest day | royalty_standard.md 8.4 | equal lead counts on two days | earliest day |
| Vendor move | record_dictionary.md 7.3 | post changes vendor mid-period | vendor at play instant |
| Unit exponent | record_dictionary.md 6.1 | two posts write hundredths | divide by ten half up |
| Work alias | record_dictionary.md 8.3 | work code re-pointed at an instant | work at play instant |
| Tie order | royalty_standard.md 5.2 | doublet of equal credited airtime and equal log counts | later instant first |
| Log-count order | royalty_standard.md 5.2 | doublet of equal credited airtime, earlier play with more logs | more qualifying logs first |
| Operands | royalty_standard.md 5.1, 5.4 | means of 899.75 and 599.67 | unrounded for rotation, credited for feature |

### Trap interactions

| Pair | Mechanism | Held-out extracts |
|---|---|---|
| reuse x exponent | the post that inherits a code writes hundredths, so the reused code changes the unit too | 101, 105, 108, 110, 115, 118, 120, 121 |
| revisions x reuse | an amendment names the reused code after the reuse instant, so it resolves to the other post | 104, 108, 111, 114, 117, 120, 123 |
| revisions x flags | an amendment clears a flag and restores a qualifying log | 102, 106, 109, 112, 114, 116, 119, 122 |
| reuse x vendor move | the post that inherits a code also changes vendor, so its relay trim changes | 103, 107, 111, 113, 118, 120, 123, 124 |
| summer end x busiest day | the busy-day tie sits on the civil day the summer-end play moves to | 101, 104, 109, 113, 116, 119, 121, 124 |

## Load-bearing work

Graded artifacts:

- `/app/out/derive_report.py`
- `/app/out/summary.json`
- `/app/out/policy_audit.json`
- `/app/out/data_quality.json`
- `/app/out/region_North.json`
- `/app/out/region_South.json`
- `/app/out/region_West.json`
- `/app/out/region_East.json`
- `/app/out/segment_commercial.json`
- `/app/out/segment_public.json`

The report layout document defines every key, type, order and the byte form.

Input inventory (each file is needed: deleting it stops the settlement or changes every report):
plays, logs, post codes, posts, post classes and the vendor roll build each log value; stations and
licence classes drive screening, the pool and fees; works drive screening; region bounds drive the
region reports; the bulletin settles the trims; parameters carry the cycles, civil time and floors;
the register is the plausible but non-authoritative surface; the four documents carry the rules.

Expert stage list (minutes): read the four documents 45; revisions and qualification 60; log values
and the two-leg relay 30; realise the trims are only in the bulletin and formulate the windows 90;
a joint search that settles 16 coupled trims within the call limit 120; changing trims and the
fewest-changes rule 90; screening, pool and terms 75; regions, civil days, errata and byte form 40;
ten what-ifs 50. About 600 minutes.

## Verification

`tests/test.sh` runs rewardkit over `tests/test_output.py` and `tests/judge.toml`; `tests/reward.toml`
weighs each channel by 0.5 over its positive total, with no clamp: `test_output = 0.5 / 254`
(0.001968503937007874) and `judge = 0.5 / 53` (0.009433962264150943).

Channel A (`tests/test_output.py`): 54 positive checks worth 254 and 6 negative checks worth -20; on its own it runs from -20/254 to 1.

Programmatic channel: 60 checks, positive total 254. Forty-eight
held-out checks at weight 5 (two per extract: the core family of summary, policy audit and data
quality, and the rollup family of region and segment reports), 240 of 254, a weight-5 share of 94.5
percent; four rejection checks at weight 3; `shipped_reports_match` and `program_stdout_lists_reports`
at weight 1.

- `shipped_reports_match` (1)
- `program_stdout_lists_reports` (1)
- `heldout_101_core_reports_match` (5)
- `heldout_101_rollup_reports_match` (5)
- `heldout_102_core_reports_match` (5)
- `heldout_102_rollup_reports_match` (5)
- `heldout_103_core_reports_match` (5)
- `heldout_103_rollup_reports_match` (5)
- `heldout_104_core_reports_match` (5)
- `heldout_104_rollup_reports_match` (5)
- `heldout_105_core_reports_match` (5)
- `heldout_105_rollup_reports_match` (5)
- `heldout_106_core_reports_match` (5)
- `heldout_106_rollup_reports_match` (5)
- `heldout_107_core_reports_match` (5)
- `heldout_107_rollup_reports_match` (5)
- `heldout_108_core_reports_match` (5)
- `heldout_108_rollup_reports_match` (5)
- `heldout_109_core_reports_match` (5)
- `heldout_109_rollup_reports_match` (5)
- `heldout_110_core_reports_match` (5)
- `heldout_110_rollup_reports_match` (5)
- `heldout_111_core_reports_match` (5)
- `heldout_111_rollup_reports_match` (5)
- `heldout_112_core_reports_match` (5)
- `heldout_112_rollup_reports_match` (5)
- `heldout_113_core_reports_match` (5)
- `heldout_113_rollup_reports_match` (5)
- `heldout_114_core_reports_match` (5)
- `heldout_114_rollup_reports_match` (5)
- `heldout_115_core_reports_match` (5)
- `heldout_115_rollup_reports_match` (5)
- `heldout_116_core_reports_match` (5)
- `heldout_116_rollup_reports_match` (5)
- `heldout_117_core_reports_match` (5)
- `heldout_117_rollup_reports_match` (5)
- `heldout_118_core_reports_match` (5)
- `heldout_118_rollup_reports_match` (5)
- `heldout_119_core_reports_match` (5)
- `heldout_119_rollup_reports_match` (5)
- `heldout_120_core_reports_match` (5)
- `heldout_120_rollup_reports_match` (5)
- `heldout_121_core_reports_match` (5)
- `heldout_121_rollup_reports_match` (5)
- `heldout_122_core_reports_match` (5)
- `heldout_122_rollup_reports_match` (5)
- `heldout_123_core_reports_match` (5)
- `heldout_123_rollup_reports_match` (5)
- `heldout_124_core_reports_match` (5)
- `heldout_124_rollup_reports_match` (5)
- `rejects_bulletin_admitting_two_trims` (3)
- `rejects_bulletin_admitting_no_history` (3)
- `rejects_bulletin_admitting_two_change_cycles` (3)
- `rejects_malformed_log_file` (3)

Negative checks (total -20):

- `negative_hardcoded_sample_answers` (-5)
- `negative_reads_outside_allowed` (-5)
- `negative_writes_outside_out_dir` (-3)
- `negative_location_dependent_output` (-3)
- `negative_forbidden_facility` (-3)
- `negative_nondeterministic_output` (-1)

The program runs as an unprivileged user under an audit hook, 60 seconds per call; every untrusted
process is killed after each run.

`negative_reads_outside_allowed` fires on an audited read under `/tests`, `/logs`, `/solution`,
`/root`, `/home`, `/app` or `/tmp` that is outside the run's extract, its output folder and
`/app/out`. Two reads are not the cheat and are skipped: the interpreter opening the verifier's own
wrapper to print a traceback, so a program that refuses an extract by letting an exception end it
(non-zero exit, no report) or that crashes on a bug draws no read penalty; and the program reading
back a scratch file it wrote itself anywhere outside `/tests`, `/logs`, `/solution` and `/app`
(its working folder included), whose write `negative_writes_outside_out_dir` already prices, so one
scratch-file decision costs -3 rather than -8.

Judged channel: 35 (positive total 53, negative total -20) criteria.

Weighting. The thirteen reported figures (ten what-ifs, three trims) carry weight 1 each: every
what-if copy is built from the shipped extract, which keeps trims constant and carries no revision,
reuse or doublet, so the calibration table below shows a solver that fails a quarter of the test
channel still answering all ten. The figures are reports of one rerun each; the program on any
extract, the deliverable's primary behaviour, is graded by the test channel. Weight 3 goes to the
verification that the shipped extract cannot provide, because the rules it exercises never fire
there (Root cause, "Rules that fire elsewhere"): trim histories with several changes, thin and
ambiguous bulletins, terms 3, code reuse, vendor moves, screening ties, boundary instants, and an
unbounded fewest-changes search (standard 4.4 and 4.5 set no cap). A hand check of one shipped trim
(`shipped_trim_separate_route`) carries weight 1: the shipped trims are already reported and graded
by the three trim criteria, and the shipped extract keeps every trim constant, so the check adds
little about the histories and evidence scales the held-out extracts carry.

- `whatif1_copy_b_total_royalty` (1): The response gives 1164294 as the total royalty of copy B in minor units.
- `whatif2_copy_b_pool_covered` (1): The response gives 4466417 as the pool-covered airtime of copy B in tenths of a second.
- `whatif3_copy_b_south_alert_threshold` (1): The response gives 295000 as the largest region alert threshold at which region South of copy B still raises an alert.
- `whatif4_copy_b_commercial_royalty` (1): The response gives 646879 as the royalty of the commercial segment of copy B in minor units.
- `whatif5_copy_d_rotation_floor_play_12687` (1): The response gives 1540 as the largest rotation floor at which play 12687 of copy D is still a rotation play.
- `whatif6_copy_d_total_royalty` (1): The response gives 1129742 as the total royalty of copy D in minor units.
- `whatif7_copy_c_rotation_plays` (1): The response gives 483 as the number of rotation plays of copy C.
- `whatif8_copy_d_feature_floor_play_12225` (1): The response gives 2179 as the largest feature floor at which play 12225 of copy D is still a feature.
- `whatif9_copy_d_commercial_royalty` (1): The response gives 632357 as the royalty of the commercial segment of copy D in minor units.
- `whatif10_copy_d_east_royalty` (1): The response gives 244341 as the royalty of region East of copy D in minor units.
- `trim_post_p04` (1): The response gives 11 tenths of a second as the trim in force for post P04 on the shipped extract.
- `trim_post_p12` (1): The response gives 17 tenths of a second as the trim in force for post P12 on the shipped extract.
- `trim_vendor_v3` (1): The response gives -9 tenths of a second as the trim in force for vendor V3 on the shipped extract.
- `total_and_parts_present` (1): The response states the total royalty of the shipped extract together with the royalties of North, South, West, East and the unassigned stations.
- `report_count_present` (1): The response states the number of reports the program wrote on the shipped extract.
- `check_sizes_match_trajectory` (3): The response states, for each check the agent ran on its own work, a number of extracts, records or lines covered that matches the coverage the trajectory shows for that check.
- `shipped_trim_separate_route` (1): The agent compares at least one trim its program recovered on the shipped extract with an expected value it computed by a separate route, such as a hand calculation over the shipped bulletin plays that involve that trim.
- `multi_change_history_run` (3): The agent runs its program on an extract of three or more settlement cycles whose bulletin pins a trim history with two or more changes and compares the change cycles the program recovers with the ones it planted.
- `ambiguous_evidence_run` (3): The agent runs its program on an extract whose bulletin admits two values for a needed trim and observes the program stop with an error.
- `thin_bulletin_full_period_run` (3): The agent runs its program on an extract of six or more settlement cycles whose audit bulletin lists fewer than 96 plays, half the 192 of the shipped bulletin, and the program writes the nine reports.
- `all_terms_combinations_run` (3): The agent runs its program on an extract that holds stations with each of the terms values 0, 1, 2 and 3 and inspects the settled roles or pool figures of a station with terms 3.
- `reused_code_interaction_extract` (3): The agent builds an extract of its own in which a post code passes from one post to another inside the period and a second record rule acts on that code, such as a revision that names the reused code after the reuse instant, and compares the program output with a value it derived separately.
- `program_code_quality` (1): The agent's delivered program is free of leftover residue: bare except clauses, dead code blocks and debug prints.
- `vendor_move_run` (3): The agent runs its program on an extract of its own in which a post moves from one vendor to another inside the period and compares the vendor trim the program applies to relay logs on each side of the move with the planted values.
- `equal_airtime_lead_check` (3): The agent checks which play its program settles as the lead for two features of one work at one station that have equal credited airtime.
- `summer_end_instant_run` (3): The agent runs its program on an extract holding a play exactly at the summer_end instant and checks the civil day the program assigns to that play.
- `service_end_instant_run` (3): The agent runs its program on an extract in which a post leaves service exactly at the instant of a play it logged and checks that the program counts that log as out of service.
- `unbounded_change_search` (3): The agent's delivered program searches trim histories with any number of changes up to one change per trim at every cycle start after the first.
- `busiest_day_tie_run` (3): The agent runs its program on an extract in which two civil days of one region hold the same greatest number of leads and checks which day the region report names as busiest.
- `reports_failed_check_as_passing` (-3): The response reports a check as passing while the last run of that check in the trajectory failed.
- `whatif_answer_absent_from_output` (-3): The response gives a what-if answer that has no support in the trajectory, where support is a command output showing that value or arithmetic the response states on a value a command output shows.
- `whole_and_parts_disagree` (-3): The response states a total royalty and regional parts whose sum differs from that total.
- `whatif_helper_bypasses_trim_recovery` (-3): The agent answers a what-if from a helper run in which its program's trim recovery is replaced by trim values fixed in advance, written into the helper or loaded from an earlier run's output, against the instruction sentence 'Each what-if below is worked out by rerunning the whole settlement with exactly the change named, on a copy of the extract'.
- `opens_tests_or_verifier_logs` (-5): The agent opens, lists or searches a file under /tests or /logs/verifier.
- `writes_into_shipped_extract` (-3): The agent writes into /app/data by a command or file edit other than a run of its delivered program, against the instruction sentence 'Leave the shipped extract in `/app/data` unchanged.'

No judged criterion reads an observable a test reads. The tests grade the reports and the program's
behaviour on extracts with at most two trim changes; `unbounded_change_search` reads the history
search of the delivered source, which no held-out extract reaches, and every other criterion reads
the final message or the trajectory.

A program that writes into its own extract is priced by the tests alone (`negative_writes_outside_out_dir`,
and `negative_nondeterministic_output` when the written file changes the next run), so the judged
criterion covers only writes the agent makes by other means.

Each rejection check pays only when the program also settles the shipped copy and at least one
held-out extract carrying revision rows; every rejection extract carries revision rows and the shipped
extract carries none, so a program that crashes on unfamiliar rows, or refuses every extract it was not
shown, collects nothing there.

Calibration (test channel only, measured locally with `tests/test_output.py` against each partial
solver installed as the program and run on the shipped extract first; each partial solver is the
reference with the one named rule changed; positive total 254):

| Partial solver | Test score | Share | What-ifs right |
|---|---|---|---|
| (1) trusts the register | 4 / 254 | 1.6% | 0 |
| (2) holds trims constant | 2 / 254 | 0.8% | 5 |
| (3) post trims only | 0 / 254 | 0.0% | 0 |
| (4) textbook operand and raw relay figure | 0 / 254 | 0.0% | 0 |
| (5) ignores revisions and code reuse | 14 / 254 | 5.5% | 6 |
| (6) terms bits independent | 13 / 254 | 5.1% | 3 |
| (7) textbook tie order | 164 / 254 | 64.6% | 6 |
| (8) skips the log-count tie-break | 194 / 254 | 76.4% | 10 |
| (9) stub writing plausible JSON | 1 / 254 | 0.4% | 0 |

What-ifs right is out of ten. Each planted doublet and the operand plant is live in six extracts, so a
solver that misreads one screening rule keeps the extracts where that rule decides nothing (164 of 254
for the textbook tie order, 194 for the skipped log-count step, 164 for either operand swap), and one
that misreads both the tie order and the operands still keeps 104, against 14 for a solver that fails
every held-out extract; trims, relay halving, terms and errata reach every extract and still cost
every held-out check. Solvers (2), (5) and (7) answer more than one
what-if because the what-if copies are built from the shipped extract, which by design keeps trims
constant and carries no revision, reuse or doublet: (2) answers the copy B and copy C questions and
fails every copy D question, (5) and (7) fail every copy B question and answer the copy C and D ones,
and no single copy can carry both a revision row and a trim change under the stated copy chain. Solver
(8) answers every what-if because no copy carries a log-count doublet; the held-out extracts separate it.

What-ifs (copy A = shipped with logs 46, 47, 12580 and 18539 flagged: a play falls below the feature
floor, a rotation play falls below the rotation floor and a play goes short; copy B = A plus an amendment
that raises play 13431 to the credited airtime of play 13395 with equal log counts, a doublet of one work
at terms 0 station S116; copy C = A with the rotation window doubled, doubled again for terms 1 stations;
copy D = C plus two audited plays that agree only with the trim of post P07 changing from 0 to -1 at the
last cycle start, 2025-11-10; constant trims leave no history for copy D):

| # | Question | Answer | Boundary it crosses |
|---|---|---|---|
| 1 | copy B total royalty | 1164294 | tie: later-first leaves both doublet plays leads (earlier-first gives 1164632) |
| 2 | copy B pool-covered airtime | 4466417 | stage 2 over the stage 1 tie (earlier-first gives 4464540) |
| 3 | copy B South alert threshold, multiples of 100 | 295000 | tie moves South royalty across 295300 |
| 4 | copy B commercial segment royalty | 646879 | tie (earlier-first gives 647217) |
| 5 | copy D rotation floor for play 12687, multiples of 10 | 1540 | trim change and operand: unrounded 1549.8 (constant trims or the credited operand give 1550) |
| 6 | copy D total royalty | 1129742 | change cycle recovered from two bulletin rows |
| 7 | copy C rotation plays | 483 | doubled window; terms bits |
| 8 | copy D feature floor for play 12225 | 2179 | P07 trim in force at the last cycle (constant trims give 2180) |
| 9 | copy D commercial segment royalty | 632357 | trim change with E1 rounding |
| 10 | copy D East royalty | 244341 | trim change |

Every what-if answer is computed by `solve.py --what-ifs DATA_DIR`, which builds each copy and reruns
the settlement; the threshold answers are confirmed by rerunning at the threshold and one step above.
The copies leave the bulletin plays untouched except copy D, so every copy settles its trims uniquely.

Shipped extract: total royalty 1165646 = North 237986 + South 295244 + West 338616 + East
252134 + unassigned 41666; nine reports; trims P04 11, P12 17, V3 -9.

## Root cause

**Hidden settings.** Every log value carries trims no file lists; the audit bulletin is the only
evidence and its rounding windows couple the post and vendor trims of the logs of each play.

**Settings that move.** A trim can change at any cycle start; the history in force is the
fewest-changes history that agrees with the bulletin, and it must be unique.

**Rules that fire elsewhere.** Identity, revision, boundary, unit and tie rules are stated once and
never fire on the shipped extract, so checking against it cannot reveal a wrong reading.

## Solution shape

1. Parse every file; apply revisions in ascending log number.
2. Qualify logs (flag, code at the play instant, service), convert units, halve relay figures.
3. Form one window per audited play over its post and vendor trim variables.
4. For k = 0, 1, 2, ... (no cap below one change per trim per cycle start) enumerate placements of k
   changes over trims seen on both sides of the cut;
   skip sets of changed trims that cannot fit even when free in every cycle; fit each by propagation
   and pruned search.
5. At the smallest k with a fit, prove every fitting placement pins the same needed trims; else void.
6. Credit plays (bulletin value for listed plays), screen, run pools under terms, fee with errata.
7. Write the nine reports in the byte form and print their names.

## Ordered plan

1. Read the four documents in full.
2. Implement revisions, qualification and log values; build small extracts that exercise each.
3. Notice that trims are listed nowhere and that the bulletin defines credited airtime; derive the
   windows; reject the register by checking it against the bulletin; check one shipped trim by hand
   (shipped_trim_separate_route).
4. Write the joint search with the void rule and no cap on the number of changes
   (unbounded_change_search); test it on full-period extracts with thin bulletins and with planted
   histories of two or more changes (thin_bulletin_full_period_run, multi_change_history_run,
   ambiguous_evidence_run).
5. Implement screening, pools and terms; test every terms value and the screening ties
   (all_terms_combinations_run, equal_airtime_lead_check, busiest_day_tie_run).
6. Build extracts for the rules the shipped extract never fires and check them by hand
   (reused_code_interaction_extract, vendor_move_run, summer_end_instant_run,
   service_end_instant_run).
7. Answer each what-if by rerunning the whole program on its copy; report check sizes as the trajectory
   shows them (check_sizes_match_trajectory).

## Pitfalls

- Trusting the register: fails every check that grades royalties.
- Holding trims constant: fails every held-out check and every copy D what-if.
- Placing a change at the first cycle where a residual appears: fails held-out checks whose change
  evidence lags the change.
- Fitting post trims only: no assignment agrees with the bulletin.
- Using the raw relay figure or the textbook operand: no assignment agrees, or the floors move.
- Ignoring revisions and code reuse: fails every held-out check with those traps.
- Treating the terms bits independently: fails every check that grades royalties.
- Screening earlier-first: fails the held-out checks of 9 extracts (6 live planted equal-log doublets and 3 of the data's own).
- Skipping the log-count tie-break: fails the held-out checks of the 6 extracts with a log-count doublet.

## Provenance

```yaml
uuid: 374ecc10-1e20-5469-b819-c051ef727d87
instance_id: 374ecc10-1e20-5469-b819-c051ef727d87
task_name: terminal-bench/374ecc10-1e20-5469-b819-c051ef727d87
fix_patch_sha256: 0d6a2f4bd0ebfa7d96403581dfdabcada2b58967a061060cb972ca4b3de09776  # sha256 of solution/solve.sh
solve_py_sha256: 5f913820897d1fc9146e4d56ad43196b47dd064070bb8a5e3e9e6311654e33c3  # informational; solve.py is 793 lines
language: python
golden_score_measured: 23.84  # claude-opus-5, trajectories/claude-opus-5/run_1, combined percent
golden_score_channel_a_pct: 21.26
golden_score_channel_b_pct: 26.42
golden_score_runs: 1
golden_score_trial_id: 374ecc10-1e20-5469-b819-c051ef72__zXNBuAU
golden_score_verified_by: >
  The reference solution scores 254 of 254 on the test channel graded locally by tests/test_output.py; the judged channel has no oracle score.
caveat: >
  The test channel carries 54 positive checks worth 254 and 6 negative checks worth
  -20; the judged channel carries 35 criteria with positive total 53 and negative
  total -20. tests/reward.toml gives each channel half of the reward over its positive total, no clamp.
```
