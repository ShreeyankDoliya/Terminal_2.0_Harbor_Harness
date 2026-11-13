# Tamsin Rights Collective: airplay settlement standard

This standard governs how the Collective settles the airplay royalties of its member stations for one
settlement period. Field names, file layouts and the qualification of logs are in
`record_dictionary.md`; the shape of every report is in `report_layout.md`; `standard_errata.md`
amends this standard and takes precedence over the sections it names.

## 1. Time

1.1 Every instant in the extract is a UTC instant written `YYYY-MM-DDTHH:MM:SSZ`.

1.2 A play's civil day is the date of its instant after adding the civil offset in force at that
instant. `parameters.json` gives the standard offset, the summer offset and the summer interval.
The summer offset applies from `summer_start` inclusive to `summer_end` exclusive; an instant
exactly at `summer_end` already uses the standard offset.

1.3 The settlement period is divided into settlement cycles. `cycle_starts` lists the start of each
cycle in ascending order; a cycle runs from its start inclusive to the next start exclusive, and the
last cycle runs to `period_end`. A play belongs to the cycle whose interval holds its instant.

## 2. Plays and logs

2.1 Each broadcast play is one row of `plays.csv`. Monitoring posts log the plays they hear; a
log names its play, the code the post wrote and the figure it logged. Which logs are in force and
which of them qualify for their play is defined in `record_dictionary.md` sections 4 and 5.

2.2 The log value of a qualifying log, in tenths of a second, is its airtime (record dictionary
section 6) plus the trims of section 4 that apply to it.

## 3. Credited airtime

3.1 The credited airtime of a play is the mean of the log values of its qualifying logs, rounded to
a whole tenth of a second, a half tenth rounded up. It is expressed in tenths of a second.

3.2 A play with fewer qualifying logs than `min_qualifying_logs` has no credited airtime. It is a
short play: it is not screened, draws nothing from the pool and carries no fee, and it is reported
as a data quality issue.

3.3 The audit bulletin (`audit_bulletin.csv`) is published by the Rights Audit Office, which audits
a sample of plays independently of the Collective. The audited airtime it lists for a play is that
play's credited airtime.

3.4 Sections 5 and 6 also use the unrounded mean of a play: the sum of the log values of its
qualifying logs divided by their number, compared exactly and never rounded.

## 4. Trims

4.1 Every log value carries the post trim of the post that logged it. A relay log (record
dictionary section 6) also carries the vendor trim of the vendor that post belongs to at the play
instant (`vendor_roll.csv`). An off-air log carries no vendor trim.

4.2 Trims are whole tenths of a second. A post trim lies between -24 and 24 inclusive and a vendor
trim between -20 and 20 inclusive.

4.3 A trim can change only at the start of a settlement cycle. A log uses the trims in force at its
play instant.

4.4 A trim history gives every post trim and every vendor trim a value in every cycle. A change is
one trim taking, at one cycle start, a value different from the one it had in the cycle before.
A history agrees with the bulletin when, for every play the bulletin lists, the credited airtime
computed by section 3.1 with the trims of that history equals the listed audited airtime.

4.5 The trims in force are those of an admissible history: one that agrees with the bulletin and
has the fewest changes of all histories that agree with it.

4.6 The settlement is issued only when every admissible history gives every qualifying log the same
trims. When no history agrees with the bulletin, or when two admissible histories give some
qualifying log different trims, the settlement is void: no report of the period is issued.

## 5. Rotation screening

5.1 Screening runs station by station. A play with credited airtime is a feature when its credited
airtime is at least `feature_floor_tenths`; this floor reads the credited airtime of section 3.1,
not the unrounded mean that section 5.4 reads. Other plays with credited airtime are background
plays and are not screened.

5.2 The features of a station are taken one at a time in screening order: greater credited airtime
first; equal credited airtime, more qualifying logs first; then the later instant first; then the
greater play number first.

5.3 When a feature's turn comes and it is not yet settled, it becomes a lead. It then settles as
rotation plays every unsettled feature of the same station and the same work whose instant lies
from the lead's instant inclusive to the lead's instant plus the rotation window exclusive, and that
meets the rotation floor. A feature already settled when its turn comes is passed over.

5.4 The rotation floor compares the unrounded mean of section 3.4, not the credited airtime that
section 5.1 reads, with `rotation_floor_tenths`; a feature meets it when its unrounded mean is at
least that value.

5.5 The work of a play is the work its work code names at the play instant (`works.csv`). The
rotation window is `rotation_window_s` seconds unless the station's terms change it (section 6.3).

## 6. Allowance pool and licence terms

6.1 Each station has an allowance pool measured in tenths of a second. The pool is empty before the
first cycle. At the start of every cycle, before any play at that instant, the balance becomes the
smaller of the balance plus the weekly allowance and the pool cap of the station's licence class
(`licence_classes.csv`).

6.2 Drawing plays draw from the pool in settlement order: earlier instant first, then the smaller
play number. A drawing play covers the smaller of the balance and its credited airtime, the balance
falls by the covered amount, and the rest of its credited airtime is uncovered. A play that does not
draw has all of its credited airtime uncovered.

6.3 The `terms` field of a station is a two-bit number. Bit 1 (value 1) alone doubles the rotation
window of the station. Bit 2 (value 2) alone makes rotation plays draw from the pool as well as
leads. With neither bit only leads draw and the window is not doubled.

6.4 When both bits are set (terms 3) the pool runs before screening for that station: every
feature draws from the pool in settlement order; a feature the pool covers in full is a lead and is
not screened; the remaining features, those with uncovered airtime, are then screened by section 5
with the window not doubled. Neither single-bit rule of section 6.3 applies to terms 3.

## 7. Fees

7.1 Rates are in minor currency units per minute of airtime. A lead pays the feature rate on its
uncovered airtime.

7.2 A rotation play pays the rotation rate on its uncovered airtime. A background play pays the
background rate on its whole credited airtime and never draws from the pool.

7.3 The fee of each play is rounded to a whole minor unit, a half unit rounded up, and the royalty
of a station is the sum of the fees of its plays.

## 8. Regions, segments and alerts

8.1 A station belongs to the region of `region_bounds.csv` whose `area_from` is at most its area and
whose `area_to` is greater than its area. A station in no region is unassigned; its royalty counts in
the period totals and in no region.

8.2 The segment of a station is the `segment` field of `stations.csv`. Region and segment figures are
the sums over their stations.

8.3 A region raises an alert when its royalty is at least `region_alert_minor`.

8.4 The busiest day of a region is the civil day with the most leads of its stations; between days
with equal counts the earliest day is the busiest.
