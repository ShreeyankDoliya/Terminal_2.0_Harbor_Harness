# Serra Alta Growers Union: Lot Quality and Settlement Standard

## 1. Documents

This standard defines how the union settles the green coffee lots of one period from an extract.
The record dictionary (`record_dictionary.md`) defines every file of the extract and the conditions
attached to individual records, including which cupping sheets qualify. The report layout
(`report_layout.md`) defines the reports. The errata (`errata.md`) amend numbered sections of this
standard; an amended section is read as the errata state it. Points are carried in hundredths of a
point unless a section says otherwise, and money in whole US cents.

## 2. Union time and cycles

Union time is UTC plus the standard offset, except from the summer start instant, which is
included, until the summer end instant, which is excluded, when it is UTC plus the summer offset
(`civil_time.json`). The union date of an instant is its calendar date in union time.

A cycle (`cycles.csv`) holds every instant whose union date is on or after the cycle's start date
and before its end date. The session cycle of a lot is the cycle holding its session instant; its
ready cycle is the cycle holding its ready instant.

## 3. Calibration corrections

3.1 Every cupper carries a personal correction and every laboratory carries a laboratory
correction. Each is a whole number of hundredths of a point. A personal correction lies from -24
to 24 inclusive; a laboratory correction lies from -30 to 30 inclusive. The head cupper of a
laboratory (`labs.csv`) carries a personal correction of 0 at all times.

3.2 A correction may change only at the start of a cycle, and it then holds for the whole cycle.
A sheet uses the corrections in force at its lot's session instant: the personal correction of its
cupper and the laboratory correction of the laboratory that the cupper belongs to at that instant.

3.3 Each score in the Board's certificates (`board_certificates.csv`) is the cup score of the lot
it names, as section 5 defines it, computed with the corrections in force. Where a certified score
and any other shipped source disagree, the certified score governs.

3.4 A correction is revised only where a certified score requires it. An assignment of corrections
to cycles is admissible when it keeps every correction inside the limits of 3.1 and reproduces
every certified score. A revision is a correction whose value in a cycle differs from its value in
the cycle before. The corrections in force are those of the admissible assignments that make the
fewest revisions.

3.5 The union settles an extract only when every one of those assignments gives each qualifying
sheet of every scored lot (section 5) the same personal correction and the same laboratory
correction. When no assignment is admissible, or when two of them give a qualifying sheet of a
scored lot different corrections, the extract is not settled and no report is issued for it.

## 4. Sheet score

The sheet score of a qualifying sheet is, in hundredths of a point: the base of its form, plus
each of the eight attribute scores multiplied by its weight in the form, minus the taint cups
multiplied by the taint deduction of the form, minus the fault cups multiplied by the fault
deduction of the form, plus the personal correction and the laboratory correction of section 3.
The form of a sheet is the row of `score_forms.csv` for the class of the sheet's cupper
(`cuppers.csv`).

## 5. Cup score

The cup score of a lot is the mean of the sheet scores of its qualifying sheets, expressed in
hundredths of a point: the sum of the sheet scores is divided by their number and rounded to the
nearest whole hundredth, with exact halves going to the greater value. Which sheets qualify is
defined under Qualification in the record dictionary. A lot has a cup score only when its
qualifying sheets number at least `min_sheets` (`thresholds.json`); such a lot is a scored lot,
and any other lot is unscored. An unscored lot takes no part in sections 6 to 13.

## 6. Grade

The grade of a scored lot is the grade of the row of `grade_bands.csv` for the lot's species whose
lower score is at most the cup score and whose upper score is greater than the cup score. A band
includes its lower score and excludes its upper score. The grade is read from the rounded cup score;
a contract floor is compared with the unrounded panel mean instead (section 7).

## 7. Contract allocation

Scored lots that are not pledged (section 12.4) are taken one at a time in allocation order: the
greater cup score first; among equal cup scores, the later ready instant first, which is the
convention of this union; among equal cup scores and equal ready instants, the greater lot number
first.

Each lot goes to the first contract, in ascending priority and then ascending contract identifier,
for which all of these hold: the contract's species is the lot's species; the contract floor is at
most the lot's panel mean, which is the sum of the sheet scores of its qualifying sheets divided by
their number, compared exactly and never rounded (the grade uses the rounded cup score instead,
section 6); the lot's ready instant is at or after the window opening and strictly
before the window closing; the contract's remaining capacity is at least the lot's bags; and the
contract is not certified-only, or the lot's cooperative holds a certification agreement (section
12). The lot's bags then reduce that contract's remaining capacity, so every later lot sees the
capacity that the lots before it left. A lot that no contract takes is sold at spot.

## 8. Advance recovery

Each cooperative starts the period with its opening advance balance. Its scored lots settle one at
a time in settlement order: the earlier ready instant first, then the smaller lot number. For each
lot, the amount due is the lot value (section 9) multiplied by the recovery rate in basis points and
divided by 10000, rounded down to whole cents; a lot whose value is not above zero owes nothing.
The amount withheld is the least of the amount due, the cooperative's remaining balance, and the
cooperative's allowance remaining for the lot's ready cycle. The withheld amount reduces both the
balance and that cycle's allowance. Every cooperative has an allowance of `cycle_cap_cents` for
each cycle, and the balance carries from one cycle to the next. The net payment of a lot is its
value minus its withheld amount, and the closing balance of a cooperative is its balance after its
last lot.

The recovery rate is `standard_recovery_bps`, or `prefinance_recovery_bps` for a cooperative with a
pre-finance agreement (section 12). A cooperative's lots settle after contract allocation, so a lot
is valued at the price of the role allocation gave it, except under section 12.4.

## 9. Lot value

The price of a lot is the price of its role: for a lot allocated to a contract, the contract price;
for a lot sold at spot or pledged, the row of `spot_prices.csv` for the lot's ready cycle, species
and grade. A price is given in minor units of a price class: a price of p in a class whose minor
exponent is e (`price_classes.csv`) is p times ten to the power of minus e US dollars per kilogram.

The price is first converted to cents per kilogram and rounded to the nearest whole cent per
kilogram, with exact halves going up. The base amount is that rounded price multiplied by the net
weight in kilograms (the net weight in grams divided by 1000), rounded to the nearest whole cent
with exact halves going up. For a cooperative with a certification agreement, the premium amount is
worked out in the same two steps from the certification premium (`settlement_terms.json`); for any
other cooperative it is 0. The lot value is the base amount plus the premium amount, minus the
moisture deduction (section 10), minus the haulage share (section 11).

The net weight in grams is the gross weight in grams minus the bags multiplied by the tare of the
lot's bag type (`bag_types.csv`).

## 10. Moisture deduction

When a lot's moisture exceeds `moisture_max_pm`, its moisture deduction is the excess in permille
multiplied by the lot's bags and by `moisture_penalty_cents_per_bag_pm`; otherwise it is 0.

## 11. Haulage share

The haulage field of a lot records the round-trip charge of the truck that carried it from the
cooperative to the union warehouse and back. The return leg runs empty and is billed at half the
rate of the outbound leg, so the outbound leg is two thirds of the round-trip charge. A lot bears
the outbound leg: two thirds of the round-trip charge, rounded down to whole cents.

## 12. Cooperative agreements

The `mode` of a cooperative is a whole number from 0 to 3 read as two bits. The bit of value 1 is a
certification agreement and the bit of value 2 is a pre-finance agreement.

12.1 A certification agreement alone adds the premium amount of section 9 and makes the
cooperative's lots eligible for certified-only contracts.

12.2 A pre-finance agreement alone sets the recovery rate to `prefinance_recovery_bps`.

12.3 A cooperative with neither agreement has the standard recovery rate, no premium, and no access
to certified-only contracts.

12.4 A cooperative holding both agreements has 12.1 and 12.2, and its lots are in addition pledged
to its financier until its advance is cleared. For such a cooperative, advance recovery (section 8)
runs before contract allocation, with each of its scored lots valued at its spot price. A lot after
whose withholding the cooperative's balance is still above zero is pledged: it is sold at spot and
takes no part in contract allocation. The cooperative's other scored lots then take part in
allocation like any other lot. Each lot keeps the withheld amount settled in that recovery; the
value and net payment of a lot that allocation gives a contract use the contract price.

## 13. Regions and segments

The region of a lot is the region of its cooperative (`cooperatives.csv`). A region raises a value
alert when the value of its scored lots, summed, is at least the region's `value_alert_cents`
(`regions.csv`). The busiest cycle of a region is the ready cycle holding the most bags allocated
to contracts among the region's lots; when several cycles hold that many, the earliest of them is
the busiest cycle. A region with no lot allocated to a contract has no busiest cycle.

The segment of a contract is its `segment` field. A segment holds its contracts and the lots
allocated to them.
