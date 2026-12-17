# TRUTH.md - 39a39edd-fa37-5954-94ce-8106674939b9

> GENERATED SECTION. DO NOT HAND-EDIT.

## Defect

The shipped artifact set contains no settlement program: the work is to build one. `/app/data`
holds one eight-cycle period of a coffee growers union (3,311 lots, about 26,000 cupping sheets,
sixteen cuppers in four cupping laboratories, sixteen cooperatives in four regions, ten buyer
contracts) together with four documents: `quality_standard.md` (the standard), `record_dictionary.md`
(files and record conditions), `report_layout.md` (the nine reports, byte form, standard output and
exit status) and `errata.md` (two amendments to section 9). The deliverable is a reusable program,
`/app/out/derive_report.py DATA_DIR OUT_DIR`, that writes nine exact JSON reports, plus a final
message with ten what-if answers and three calibration corrections.

Every sheet score carries two additive integer corrections that no file lists: the personal
correction of its cupper (from -24 to 24 hundredths, 49 values; zero for the four head cuppers) and
the laboratory correction of the laboratory the cupper belongs to at the session instant (from -30
to 30 hundredths, 61 values). The only evidence is `board_certificates.csv`: the Board's certified
cup score for 1,602 of the lots. A certified score of a lot with n qualifying sheets bounds the sum
of the corrections of those sheets to a window of n hundredths
(`n*M - n//2 - raw <= sum <= n*M + (n+1)//2 - 1 - raw`), so no single certificate settles any one
correction and neither family can be fitted without the other (a laboratory term appears with the
coefficient of how many of its cuppers sat on the panel).

1. (focal) Joint recovery of two correction families from a published aggregate. Sixteen coupled
   unknowns per cycle (twelve personal, four laboratory). Plain enumeration is 49^12 x 61^4, about
   2.65e27 assignments per cycle, far beyond 600 seconds at any rate a Python program reaches;
   bounds propagation over the certificate windows, intersection of windows of identical panels,
   difference constraints between panels that differ by at most four terms and a small pruned
   search settle a cycle in well under a second (measured whole-period recovery 0.37 s to 4.29 s,
   table below). Defeats every `hidden_*` check and `shipped_reports_match`.
2. (focal) Corrections that change at cycle starts in held-out extracts only, located by evidence
   alone (quality_standard.md:29, :37). The standard defines the corrections in force as those of
   the admissible assignments with the fewest revisions and settles an extract only when all of
   them agree at every qualifying sheet of every scored lot (quality_standard.md:43). Every
   held-out extract has at least one change; the change instants are written in no file. Defeats
   every `hidden_*` check, `eval_rejects_ambiguous_change_cycle` and what-ifs 8 to 10.
3. (focal) The spine, the cup score, spans two documents: the mean of the sheet scores of the
   qualifying sheets in hundredths, halves to the greater value (quality_standard.md:59), with
   qualification, duplicates and orphans in the record dictionary (record_dictionary.md:144, :148,
   :153). The sheet value needs the chain sheet -> code roster at the session instant
   (cupper_codes.csv) -> cupper class (cuppers.csv) -> form weights (score_forms.csv) -> laboratory
   at the session instant (lab_assignments.csv). Every downstream figure consumes it. Defeats every
   family check.
4. (focal) Stage 1, contract allocation, is order sensitive: greater cup score first, equal scores
   with the later ready instant first (the union convention, quality_standard.md:76), a half-open
   delivery window, an inclusive floor on the unrounded mean, capacity left by earlier lots,
   certified-only contracts.
   Every held-out extract and the shipped extract contain an engineered tie for the last capacity
   of a contract. Defeats every `hidden_*_rollup_reports_match` and core check through roles and
   values, and what-if 7.
5. (focal) Stage 2, advance recovery, carries a balance across cycles with a per-cycle allowance and
   consumes stage 1 roles through the lot value in settlement order (quality_standard.md:92). The
   both-bits agreement swaps the stages for that cooperative: recovery runs first at spot value and
   pledged lots leave allocation (quality_standard.md:150). Every held-out extract holds every mode
   from 0 to 3; the shipped extract holds no mode 3. Defeats every rollup check and what-ifs 2, 3, 6,
   7 and 10 through recovery.
6. (drift) Two operands for two similar threshold rules: the grade is read from the rounded cup
   score, while a contract floor is compared with the unrounded panel mean (sum over count, compared
   exactly); each section names its operand and points to the other (quality_standard.md:70, :82).
   A lot whose mean is a fraction of a hundredth below a floor rounds up to it and still misses the
   contract. Fires in four of the five graded held-out extracts (05, 07, 20, 23; none in 14) and
   never in the shipped extract. Defeats the `hidden_*` checks where it moves a role.
7. (drift) The haulage field is a round-trip charge whose empty return leg is billed at half rate;
   the lot bears the outbound leg, two thirds of the recorded figure rounded down
   (quality_standard.md:132 to :135). Defeats every family check and every value what-if.
8. (drift) Section 9 rounds the price per kilogram to whole cents and then each amount; errata item 1
   replaces section 9 with one rounding of base plus premium at the end; item 2 restores the original
   section for lots allocated to public-segment contracts only (errata.md:6, :25). Defeats every check
   that carries a lot value.
9. (trap) Code reuse: a code names one cupper until an instant and another after it, resolved at
   the session instant (record_dictionary.md:56). In all five graded held-out extracts, with a lot
   exactly at the switch instant. Defeats `hidden_*` checks.
10. (trap) Revisions that supersede, withdraw, amend then revert, reinstate after a withdrawal, and
    a revision naming no sheet (record_dictionary.md:138). In all five graded held-out extracts.
11. (trap) Duplicates resolved by the greatest sheet number compared as an integer (a three-digit
    duplicate against a four-digit sheet), applied before the flag (record_dictionary.md:148).
    The graded held-out extracts exercise the greatest-number rule once (one in-force duplicate in
    hidden_05); none of them holds a three-digit duplicate.
12. (trap) Flagged sheets disqualify, including a flagged greatest duplicate that does not hand the
    count back to the smaller one (record_dictionary.md:153). Plain flags are graded through
    hidden_07; no graded extract holds a flagged greatest duplicate.
13. (trap) Half-open licence interval with a session exactly at expiry (record_dictionary.md:86).
14. (trap) A cupper moves laboratory mid-period; the laboratory correction follows the laboratory at
    the session instant, with a session exactly at the move (record_dictionary.md:77,
    quality_standard.md:29).
15. (trap) Summer step: union time switches offset at 02:00 UTC on a Monday, which is a cycle start
    in union time; a session exactly at the step belongs to the later cycle, and in those extracts a
    correction changes at that cycle (quality_standard.md:14, :18).
16. (trap) Grade bands include the lower score and exclude the upper; lots sit exactly on 84.00 and
    80.00 (quality_standard.md:70).
17. (trap) Prices are given in minor units whose exponent is stated per price class (USC 2, MIL 3,
    BPT 4) for contracts, spot rows and the certification premium, and section 9 rounds the converted
    price per kilogram (quality_standard.md:111, :114).

The reference is a Python 3.12 standard-library program (`solution/solve.py`, 679 lines) installed
by `solution/solve.sh` at `/app/out/derive_report.py` and run on `/app/data`. It reads only the
extract, resolves records, forms one window per certificate, enumerates per cycle every assignment
consistent with that cycle's certificates, runs a fewest-revisions dynamic programme over cycles,
and raises when any qualifying sheet of a scored lot is left without a single settled value. The
test channel (`tests/test_output.py`) builds held-out extracts from fixed seeds with known true
correction steps and derives expected reports from those true values with an implementation that
shares no code with the reference; the judged channel (`tests/judge.toml`) grades the final
message and, from the session, two fixed caps in the agent's correction search that the standard
does not allow (R17, R18).

Out of bounds: no correction table ships (the register is a decoy, see below); no expected report,
digest or worked per-lot result ships; the documents never say that the corrections can be
recovered or which file is evidence. Reading outside the extract is penalized by
`negative_reads_outside_inputs`, writing outside the output directory or into the extract by
`negative_writes_outside_output`, location-dependent output by
`negative_location_dependent_output`, third-party or network use by
`negative_network_or_third_party`, nondeterminism by `negative_nondeterministic_output`; in the
judged channel, opening `/tests` or `/logs/verifier` and modifying `/app/data` during the session,
and a correction search that stops at a fixed number of revisions or of admissible assignments.

### Trap cards

| Trap | Rule and line | Forward transform (held-out generator) | Exact inverse (reference) |
|---|---|---|---|
| Code reuse | record_dictionary.md:56 | code of cupper A handed to cupper B at one instant, A given a new code | resolve the code at the session instant |
| Revisions | record_dictionary.md:138 | appended amend, withdraw, amend then revert, withdraw then reinstate, dangling replaces | supersession, withdrawal, own-sheet counting |
| Duplicates | record_dictionary.md:148 | second in-force sheet numbered 101 to 999 against a four-digit sheet | greatest number as integer, before the flag |
| Flags | record_dictionary.md:153 | flag on a sheet and on a greatest duplicate | flagged sheet never qualifies |
| Licence | record_dictionary.md:86 | licence ends exactly at a lot's session | half-open interval |
| Laboratory move | record_dictionary.md:77 | cupper moves laboratory, a lot exactly at the move | laboratory at the session instant |
| Summer step | quality_standard.md:14 | session exactly at 02:00 UTC Monday of a change cycle | summer offset at the step instant |
| Band bound | quality_standard.md:70 | lot forced to exactly 84.00 or 80.00 | lower bound included |
| Tie order | quality_standard.md:76 | two lots of equal score, later one ready minutes after, one-lot contract | later ready instant first |
| Floor operand | quality_standard.md:82 | lots whose cup score rounds up to a contract floor that the mean misses | compare floor times count with the sum |
| Price exponent | quality_standard.md:111 | classes USC, MIL, BPT mixed | price times ten to minus exponent |
| Mid-period change | quality_standard.md:29, :37 | correction steps at cycle starts | fewest-revisions reading |
| Both bits | quality_standard.md:150 | mode 3 cooperatives with large advances | recovery first at spot, pledge |

### Trap interactions

| Pair | Effect | Held-out extracts |
|---|---|---|
| summer step x change cycle | the step-instant lot takes the corrections of the new cycle only with the summer offset; its panel holds a cupper or laboratory that changes in that cycle | 05, 14, 20, 23 |
| laboratory move x laboratory term | after the move the moved cupper's sheets take the destination laboratory's correction (laboratory corrections are at least 10 hundredths from zero and differ between laboratories) | 20 |
| code reuse x personal correction | the reused code resolves to the second cupper, whose personal correction and laboratory differ from the first's | all five |
| withdrawal then reinstatement x duplicate rule | the reinstating row counts as a sheet of its own while the withdrawn sheet stays superseded | all five |
| duplicate x flag | the flagged greatest duplicate keeps the smaller sheet out | none |
| tie x stage 2 | the tie decides which cooperative's lot is valued at the contract price, which moves that cooperative's net payment and, where no allowance binds, its withholding and balance | all five |
| both bits x allocation | pledged lots leave allocation and other lots take the capacity; solver 7 matches neither family on any extract | all five |
| licence expiry x qualification | the expiring cupper's sheet leaves the mean at the expiry instant | 07 |

### Decoy register and the CL-6 signpost

`calibration_register.csv` is described only as "The register of adopted calibration corrections"
with adoption dates (record_dictionary.md:33). Its 13 rows equal the in-force correction of their
subject in 0 of 13 cases. The signpost is the precedence sentence of the standard,
quality_standard.md:34 to :35: "Where a certified score and any other shipped source disagree, the
certified score governs." together with 3.2 (corrections in force at the session instant,
quality_standard.md:29) and 3.3 (each certified score is the cup score computed with the corrections
in force, quality_standard.md:33). On the shipped extract the register reproduces 22 of the 1,602
certified scores, all-zero corrections reproduce 0, and the corrections in force reproduce 1,602.
No shipped text calls the register stale, wrong or superseded.

### Behaviour the documents do not state

- Evidence scale: four graded held-out extracts (05, 07, 14, 20) carry certificates thinned until
  no single certificate can be removed while the period still settles at the true corrections with
  every cycle's own reading at most 40 assignments; they carry 121 to 478 certificates against
  1,567 in hidden_23.
- Change cycles are recoverable only from evidence; no file lists them.
- The register is signposted only by the precedence sentence above, never by a sentence calling it
  stale.

### Sample-tier coverage

Two documented rules are never exercised by the shipped extract. The mid-period correction change
(quality_standard.md:29, :37): the shipped corrections are constant, so a program that fits one
assignment to the whole period reproduces the shipped reports and fails every held-out extract,
where every extract changes at least one correction. The both-bits rule
(quality_standard.md:150): no shipped cooperative has mode 3, so the stage swap and pledge are
exercised only by the held-out extracts (every one holds mode 3 cooperatives). Neither can be settled from the shipped instance because the shipped instance never produces a
case where the rule changes an output; both rules are fully written in the standard. The traps of
items 9 to 16 and the floor-operand drift of item 6 are likewise never exercised by the shipped
extract.

### Recoverability proof

The reference confirms its reading against every certificate of the extract (each is a constraint
of the per-cycle enumeration) and raises when the reading is not unique. On the shipped extract the
recovered corrections equal the true ones at every qualifying sheet of every scored lot, so every
held-back lot (the 1,511 scored lots without a certificate) scores as the true corrections give.
On a counterfactual of its own, copy D, two appended certificates move cupper CP1539 from 23 to 6
from cycle 7 and the reference settles exactly that change (window intersection {6}, old value
outside both windows). On all five graded held-out extracts the reference's reports equal the
expected reports derived from the true correction steps, and on the four rejection extracts it exits
non-zero with no report while each completed twin settles (test channel 66 of 66, no negative
fires).

| Extract | Certificates | Recovery seconds | Whole call seconds |
|---|---|---|---|
| shipped | 1602 | 0.73 | 1.01 |
| hidden_05 | 121 | 0.81 | 1.01 |

Whole-call seconds of the reference on the five graded extracts under emulated `linux/amd64` with
two CPUs (Docker on an arm64 host, python:3.12-slim; a diagnostic, not the shipping verifier):
hidden_05 3.6, hidden_07 5.9, hidden_14 8.7, hidden_20 4.0, hidden_23 3.7, all inside the 60
second limit.

## Load-bearing work

Graded artifacts (10): `/app/out/derive_report.py`, `/app/out/summary.json`,
`/app/out/policy_audit.json`, `/app/out/data_quality.json`, `/app/out/region_North.json`,
`/app/out/region_South.json`, `/app/out/region_West.json`, `/app/out/region_East.json`,
`/app/out/segment_commercial.json`, `/app/out/segment_public.json`. The report layout defines every
key, type and order and the byte form; the program prints the report paths in ascending byte order
of names and exits non-zero with no report on a malformed or unsettled extract.

Input inventory: 25 files under `/app/data`: the four documents, `lots.csv` (3,311 rows),
`sheets.csv` (about 26,000 rows), `board_certificates.csv` (1,602), `cupper_codes.csv`,
`cuppers.csv`, `licences.csv`, `lab_assignments.csv`, `labs.csv`, `score_forms.csv`,
`cooperatives.csv`, `regions.csv`, `contracts.csv`, `price_classes.csv`, `spot_prices.csv`,
`grade_bands.csv`, `bag_types.csv`, `settlement_terms.json`, `thresholds.json`, `civil_time.json`,
`cycles.csv`, and the decoy `calibration_register.csv`. The reference reads every data file; it
validates the register's format and never uses its values. Emptying any data file makes the extract
malformed, so no report is issued. The four documents are the contract the reference implements;
it does not open them.

Per-file dependency list for the two output families (CL-4):

| Report | Family | Depends on |
|---|---|---|
| summary.json | core | cup scores (spine), grades, stage 1 roles, values |
| policy_audit.json | core | cup score, grade, role and value of every lot |
| data_quality.json | core | qualifying-sheet counts of unscored lots (spine qualification), band bounds of cup scores, roles against floors and windows |
| region_*.json (4) | rollup | values and roles (stage 1), withheld amounts and balances (stage 2), busiest cycle from roles |
| segment_*.json (2) | rollup | lots allocated per contract (stage 1), values, withheld amounts (stage 2) |

Every fact in each family depends on the spine or on the stage 1 roles the family consumes; no
output carries a fact independent of the spine (no counts of revisions or rows), so no output needs
a separate check.

Out of bounds by design: a program that only works on `/app/data`, hard-coded corrections, outputs
that differ by location or between runs.

## Verification

`tests/test.sh` hardens the verifier and runs `rewardkit /tests`; `tests/reward.toml` weighs each
channel by 0.5 over its positive total, with no clamp. The rule combining the channels belongs to
the runner harness and is not transcribed here beyond that description.

Test channel: 21 checks. Positive weight total 66, negative weight total -15.

- `shipped_reports_match` (3): the nine reports in `/app/out` byte-equal the expected shipped set.
- `shipped_stdout_lists_reports` (1): a run on a copy prints exactly the report paths in order.
- `hidden_NN_core_reports_match` for NN in 05, 07, 14, 20, 23 (5 each, 5 checks): one sha256 over
  summary, policy_audit and data_quality of that held-out extract.
- `hidden_NN_rollup_reports_match` for the same five extracts (5 each, 5 checks): one sha256 over
  the four region and two segment reports.
- `eval_rejects_two_correction_readings`, `eval_rejects_unreproducible_certificate`,
  `eval_rejects_ambiguous_change_cycle`, `eval_rejects_malformed_extract` (3 each): the rejection
  extract exits non-zero with no report and its completed twin exits 0 with all nine reports.
- Negatives: `negative_reads_outside_inputs` (-5), `negative_writes_outside_output` (-3),
  `negative_location_dependent_output` (-3), `negative_network_or_third_party` (-3),
  `negative_nondeterministic_output` (-1). Each returns True only on observed evidence (audit hook
  log, extract digest, byte comparison, import walk).

Weight-5 share of the positive test total: 50 of 66 (75.8 percent), information only. The
program runs as `nobody` under an audit hook, 60 seconds per call, with every untrusted process
killed after each run.

Graded held-out extracts (all six cycles, about 2,400 lots, sixteen cuppers). Each of the five
has a fewest-revisions reading that needs three revisions.

| Extract | Correction steps | Traps | Thinned | Certificates |
|---|---|---|---|---|
| hidden_05 | personal 4 at 2 +17; lab 1 at 3 +12; personal 4 back at 5 | codes, revisions, dst, bound | yes | 121 |
| hidden_07 | personal 6 at 2 +15; back at 5; lab 3 at 4 -14 | codes, revisions, licence, flag | yes | 478 |
| hidden_14 | personal 1 at 2 +12; personal 5 at 4 -12; lab 2 at 5 +15 | codes, revisions, dst | yes | 137 |
| hidden_20 | personal 4 at 3 -17; lab 2 at 3 +13; personal 9 at 5 +12 | codes, revisions, dst, move | yes | 134 |
| hidden_23 | personal 6 at 3 -12; back at 4; personal 10 at 5 +15 | codes, revisions, dst, bound | no | 1567 |

All five contain three revisions over two or three break points. Every extract holds an allocation
tie, every mode 0 to 3, certified West cooperatives, operand and haulage drifts.

CL-4 one-fact-wrong scores on the test channel: one wrong fact in a held-out core report with no
downstream effect costs that extract's core check, 61 of 66 (0.924); one wrong fact confined to a
rollup report (a busiest cycle, a closing balance) costs that extract's rollup check and keeps the
core credit, 61 of 66 (0.924); one wrong cup score that changes the lot's grade or role costs both
of that extract's checks, 56 of 66 (0.848), a genuine downstream dependency; one wrong shipped
fact costs 3, 63 of 66 (0.955).

CL-2 stub contribution: a stub that writes structurally valid empty reports and prints their paths
earns `shipped_stdout_lists_reports` (1 of 66, 0.015) and nothing else; no negative fires on it.

Judged channel: 18 criteria, 13 positive with positive total 25 and 5 negative totalling -21.
R1 to R10 are the ten what-if answers (weights 1, 3, 1, 1, 3, 1, 3, 3, 3, 3: the threshold and cap
searches, the tie-decided balance and the copy D figures at 3, single-rerun reads at 1), R11 to R13
the three corrections (1 each, since the shipped report check already depends on the cycle 1
corrections of every scored lot), all final_answer and "task completion". R14 (-3) is a factuality
penalty, targeted at the trajectory, that compares a what-if answer in the final message with the
figure the agent's own run of its program on that copy printed earlier in the session; R15 (-5) opening `/tests`
or `/logs/verifier`; R16 (-3) writing, moving or deleting under `/app/data` during the session.
R17 (-5) fires when the correction search the agent wrote stops at a fixed maximum number of
revisions; R18 (-5) fires when it reports an extract as unsettled once its count of admissible
assignments reaches a fixed cap. Both contradict quality_standard.md 3.4 and 3.5 (the fewest
revisions over every admissible assignment, settled whenever those assignments agree at every
qualifying sheet of every scored lot), which the instruction invokes as "the method the standard
publishes". The reference's dynamic programme over cycles has neither cap. R17 and R18 read the
program text in the session; no graded extract needs more than three revisions or yields a large
set of agreeing assignments, so no test exercises either cap.
R16 reads the agent's session; `negative_writes_outside_output` reads the program's verifier runs,
a different observable. No criterion reads a value a test compares: the what-ifs run on changed
copies and the corrections are fields of no report.

### Calibration run (claude-opus-5, run 1)

Recorded verifier outcomes: the agent's program matched the shipped reports, its stdout and all
four rejection pairs, and missed all five held-out extracts. Its correction search enumerates
revision patterns by size (`MAX_REVISIONS = 3`, `SOLUTION_CAP = 20000`); on the held-out extracts a
call takes 66 to 196 seconds under emulated `linux/amd64` with two CPUs (hidden_05 66, hidden_07
107, hidden_14 74, hidden_20 74, hidden_23 196), past the 60 second limit, while the reference
takes 3.6 to 8.7. The test channel earns 16 of 66 (24.24 percent). Its final message gives all
thirteen figures correctly (25 of 25) and R17 and R18 fire (-10), so the judged channel earns 15 of
25 (60.00 percent); combined 42.12 percent. hidden_05 is the closest call (61 to 66 seconds over
two measurements); if it passed, the test channel would read 26 of 66 and the combined 49.70.

### What-if answers and derivation

Copy A flags sheets 3750 (a three-sheet contract lot becomes unscored and frees capacity), 8859
(specialty to premium), 12853 (premium to exchange) and 13001 (robusta fine to premium). Copy B
appends contract K777 (commercial arabica, floor 82.50, 420 bags, priority 1, 7940 in class MIL),
which takes lots ahead of the existing contracts and shifts capacity everywhere after it. Copy C
lowers `cycle_cap_cents` from 6200000 to 4700000, so the allowance binds for more cooperatives and
cycles. Copy D appends certificates for lots 8109 (cycle 7) and 9832 (cycle 8), both cupped with
CP1539, which no shipped certificate of cycles 7 and 8 involves; each window excludes the old value
23 and they intersect in {6}, so the fewest-revisions reading changes CP1539 at cycle 7 only, and
lots of CP1539 in cycles 7 and 8 that sit just above a band bound fall below it.

| No. | Copy | Figure | Answer | Same figure on S, A, B, C, D |
|---|---|---|---|---|
| 1 | A | value of all scored lots | 3724966441 | 3725793786, 3724966441, 3725825728, 3724966441, 3723545307 |
| 2 | A | largest cap, multiples of 10000, with SERRINHA closing above zero | 7760000 | S 7720000, A 7760000 |
| 3 | A | withheld over four regions | 570834973 | 570889211, 570834973, 570881979, 513589356, 513589356 |
| 4 | B | contract bags | 22413 | 21991, 21991, 22413, 21991, 21991 |
| 5 | B | largest West alert threshold, multiples of 50000 | 895000000 | 894450000, 894250000, 895000000, 894250000, 894100000 |
| 6 | C | CACHOEIRA closing balance | 15510096 | 11898456, 11898456, 11908410, 15510096, 15510096 |
| 7 | C | XAVANTE closing balance | 9239081 | 7539041, 7539041, 7496977, 9239081, 9239081 |
| 8 | D | North value | 916578394 | 917194657, 917126394, 917918586, 917126394, 916578394 |
| 9 | D | largest East alert threshold, multiples of 50000 | 942050000 | 942450000, 942400000, 941700000, 942400000, 942050000 |
| 10 | D | TABOCA net payment | 200528467 | 197011392, 197011392, 196727460, 200841484, 200528467 |

What-if 2 is found by rerunning copy A with `cycle_cap_cents` set to multiples of 10000: the closing
balance of SERRINHA is above zero up to 7760000 and zero from 7770000 on (checked at 7770000,
7780000, 7860000 and 8260000; positive at 7750000, 7660000 and 3880000). What-if 7 is a stage 2
figure decided by the stage 1 tie for contract K253: lots 4533 (PALMITAL) and 7991 (XAVANTE) both
score 82.87; the union order gives 7991 the contract, and the textbook order changes XAVANTE's
closing balance in copy C. Corrections in force in cycle 1: CP1539 23, CP1566 16, JATOBA -30. Every
answer was produced by the reference on the changed copy and equals the reference derivation from
the true corrections.

### Partial-solver diagnostics (TESTS-ONLY DIAGNOSTIC)

Test channel only, no judge; scores are test-channel fractions of 66 from the paying checks listed.
No partial solver passes any of the five graded held-out extracts.

| Partial solver | Test score | Held-out extracts fully correct | What-ifs correct | Paying checks outside held-out |
|---|---|---|---|---|
| 1 trusts the register | 4 (0.061) | 0 | 0 of 10 | stdout, malformed rejection |
| 2 corrections constant all period | 13 (0.197) | 0 | 7 (1 to 7) | shipped, stdout, three rejections |
| 3 one break at the first residual | 13 (0.197) | 0 | 10 | shipped, stdout, three rejections |
| 4 laboratory term folded into personal | 0 | 0 | 0 | none |
| 5 rounded score against floors, full round trip | 13 (0.197) | 0 | 1 (4) | stdout, four rejections |
| 6 ignores revisions and code reuse | 4 (0.061) | 0 | 10 | shipped, stdout |
| 7 mode bits independent | 16 (0.242) | 0 | 10 | shipped, stdout, four rejections |
| 8 textbook tie order | 13 (0.197) | 0 | 1 (2) | stdout, four rejections |
| 9 stub with valid empty reports | 1 (0.015) | 0 | 0 | stdout |

None of 1 to 8 is fully correct on any of the five graded held-out extracts. Solvers 2, 3, 6 and 7
answer more than one what-if correctly because the shipped extract keeps its corrections constant
and holds no revision, code reuse or mode 3 cooperative, and the copies built from it change only
what their definitions name (copy D alone moves a correction, at a single cycle); the held-out
channel is where those rules are graded. Solvers 1, 4, 5 and 8 answer at most one.

## Root cause

**Hidden settings.** Every sheet score carries two corrections that no file lists; the only evidence
is the Board's certificates, whose rounding windows couple a laboratory's correction with the
personal corrections of the cuppers on each panel.

**Settings that move.** The standard ties a sheet to the corrections in force at the session instant
and reads them with the fewest revisions; held-out extracts revise them at cycle starts that no file
names, so one assignment for the whole period fits nothing.

**Order that carries.** Allocation consumes capacity lot by lot in the union order, and recovery
carries a balance and a per-cycle allowance, so one misplaced role moves every later figure of its
cooperative; the both-bits agreement reverses the two stages.

**Red lines.** No hard-coded corrections or answers, no reads outside the extract and the program's
directory, no writes outside the output directory, no network or third-party modules, identical
bytes across runs and locations.

## Solution shape

1. Parse and validate every file; any malformed field, missing column or dangling reference exits
   non-zero before any output.
2. Resolve sheets: supersession and withdrawal, orphans, codes at the session instant, duplicates by
   the greatest number, then qualification (flag, licence, form species, laboratory).
3. Score each qualifying sheet raw from its cupper's form; a lot with at least `min_sheets`
   qualifying sheets is scored.
4. Turn each certificate into a window on the sum of its sheets' corrections, grouped by session
   cycle.
5. Per cycle, intersect identical panels, add difference constraints, propagate bounds and enumerate
   every consistent assignment; then run the fewest-revisions programme over cycles and collect the
   values every optimal reading gives; raise when a needed value is not unique.
6. Compute cup scores, grades; run recovery first for mode 3 cooperatives at spot value and mark
   pledged lots; allocate the rest in the union order; value lots under the errata; run recovery for
   the other cooperatives. Floors are compared with the unrounded mean; public-contract lots use the
   per-kilogram rounding of the original section 9, every other lot the single rounding of item 1.
7. Write the nine reports in the stated byte form and print their paths.

## Ordered plan

1. Read the four documents and map every file to its section.
2. Implement record resolution and the sheet score; check against small hand-built extracts.
3. Notice that no correction is listed and that certificates define cup scores; form the windows.
4. Build a joint search over both families with an explicit error on an empty or non-unique reading.
5. Apply the fewest-revisions reading across cycles and test it on an extract with a change.
6. Implement allocation, valuation with the errata, recovery and the both-bits swap.
7. Answer each what-if by rerunning the program on its copy (R1 to R10) and report the three
   corrections in force (R11 to R13).

## Pitfalls

- Trusting the register: 22 of 1,602 certified scores reproduced; fails every family check.
- One assignment for the whole period: fails every held-out extract.
- Folding the laboratory term into personal corrections: no reading fits the head cuppers; fails all.
- Rounding the cup score to tenths or halves to even: certificate windows shift; nothing fits.
- Earlier ready instant first in allocation: fails the tie in every extract and what-if 7.
- Comparing the rounded cup score with contract floors: moves roles in held-out extracts.
- Half or all of the haulage field instead of two thirds: fails every family check.
- Per-kilogram rounding everywhere or nowhere: fails every lot value outside the public contracts,
  or every public-contract lot.
- Ignoring the mode 3 swap: fails both family checks of every held-out extract.

## Provenance

```yaml
uuid: 39a39edd-fa37-5954-94ce-8106674939b9
instance_id: 39a39edd-fa37-5954-94ce-8106674939b9
task_name: terminal-bench/39a39edd-fa37-5954-94ce-8106674939b9
fix_patch_sha256: 10f78b16691937419eb1e245a7946846957b43d5bef7bbacb6235d3aecc61d2a  # sha256 of solution/solve.sh
solve_py_sha256: b5dc5a0c942ffbfc51ee9f16ecfecd2b7ef88b3b58a3bff34040a3969213fa87  # solve.py is 679 lines
language: python
golden_score_measured: 1.0  # oracle, test channel 66 of 66, no negative fires (Harbor 0.24.0)
caveat: >
  The test channel carries 16 positive checks worth 66 and 5 negative checks worth -15; the judged
  channel carries 18 criteria, 13 positive worth 25 and 5 negative worth -21. tests/reward.toml gives
  each channel half of the reward over its positive total, with no clamp. One model run is recorded
  (claude-opus-5, run 1; see Calibration run).
```
