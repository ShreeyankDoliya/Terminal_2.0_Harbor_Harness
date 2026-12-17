# Record Dictionary

Every file of an extract is UTF-8 text. CSV files have a header row and comma-separated fields with
no quoting; a column may appear in any position, and rows are in no particular order. Instants are
written `YYYY-MM-DDTHH:MM:SSZ` in UTC and dates `YYYY-MM-DD`. An integer is written in base ten with
an optional leading `-`. A score is written as a whole number of points, a `.` and exactly two digits
of hundredths, such as `84.37`. The quality standard (`quality_standard.md`) defines every quantity
derived from these files.

## Malformed extracts

An extract is malformed when a file listed below is missing, when a CSV file lacks a column listed
for it or a JSON file lacks a key listed for it, when a field holds a value that does not parse as
its stated type (a field described as possibly blank may be blank), when the session instant or the
ready instant of a lot falls in no cycle, when one of these fields names no row of the file it
refers to: a lot's cooperative or bag type, a cooperative's region, a cupper's class, the cupper
of a code, the price class of a contract or of a spot price, the certification premium class, or a
laboratory's head cupper; when regions.csv lacks one of the four regions the report layout names;
or when a scored lot has no grade band or no spot price for its ready cycle, species and grade. A
malformed extract is not settled and no report is issued for it.

## bag_types.csv

Columns: `bag_type` (text), `tare_g` (integer, grams of tare per bag).

## board_certificates.csv

The Board's certificates. Columns: `lot` (integer), `certified_score` (score). A row whose lot is
absent from lots.csv is ignored. The standard defines what a certified score is (section 3.3).

## calibration_register.csv

The register of adopted calibration corrections. Columns: `subject` (a cupper or a laboratory
identifier), `kind` (`personal` or `laboratory`), `correction` (points with two decimal places,
such as `-0.07`), `adopted` (date).

## civil_time.json

Keys: `standard_offset_minutes` (integer), `summer_offset_minutes` (integer), `summer_from_utc`
(instant, the summer start instant), `summer_to_utc` (instant, the summer end instant).

## contracts.csv

Columns: `contract` (text identifier), `buyer` (text), `segment` (`commercial` or `public`),
`priority` (integer), `species` (`arabica` or `robusta`), `floor` (score), `capacity_bags`
(integer), `window_open_utc` (instant), `window_close_utc` (instant), `price_minor` (integer),
`price_class` (text), `certified_only` (`Y` or `N`).

## cooperatives.csv

Columns: `cooperative` (text identifier), `region` (text), `mode` (integer from 0 to 3),
`opening_advance_cents` (integer).

## cupper_codes.csv

Columns: `code`, `cupper`, `valid_from_utc` (instant), `valid_to_utc` (instant, possibly blank). A
code names the cupper from `valid_from_utc`, which is included, until `valid_to_utc`, which is
excluded; a blank `valid_to_utc` leaves the interval open. A code may name different cuppers in
different intervals. The code of a sheet is resolved at the session instant of the sheet's lot.

## cuppers.csv

Columns: `cupper` (text identifier), `class` (text, a class of score_forms.csv).

## cycles.csv

Columns: `cycle` (integer), `start_date` (date), `end_date` (date). Cycles do not overlap and are
numbered in time order; the earliest cycle is the first.

## grade_bands.csv

Columns: `species`, `grade` (text), `from_score` (score), `to_score` (score).

## lab_assignments.csv

Columns: `cupper`, `lab`, `from_utc` (instant), `to_utc` (instant, possibly blank). The cupper
belongs to the laboratory from `from_utc`, which is included, until `to_utc`, which is excluded; a
blank `to_utc` leaves the interval open.

## labs.csv

Columns: `lab` (text identifier), `head_cupper` (a cupper identifier).

## licences.csv

Columns: `cupper`, `valid_from_utc` (instant), `valid_to_utc` (instant). A cupper is licensed from
`valid_from_utc`, which is included, until `valid_to_utc`, which is excluded. A cupper may hold
several licence rows.

## lots.csv

Columns:

- `lot`: lot number, a positive integer unique within the file.
- `cooperative`: the cooperative that delivered the lot.
- `species`: `arabica` or `robusta`.
- `session_utc`: the instant of the cupping session in which the panel scored the lot.
- `ready_utc`: the instant the lot is ready for shipment.
- `bags`: integer number of bags.
- `bag_type`: a bag type of bag_types.csv.
- `gross_g`: integer gross weight in grams.
- `moisture_pm`: integer moisture in permille.
- `haul_rt_cents`: integer haulage charge in cents (section 11 of the standard says what it covers).

## price_classes.csv

Columns: `price_class` (text), `minor_exponent` (integer).

## regions.csv

Columns: `region` (text), `value_alert_cents` (integer).

## score_forms.csv

Columns: `class` (text), `species` (the species the form scores), `base_centi`, `w_fragrance`,
`w_flavor`, `w_aftertaste`, `w_acidity`, `w_body`, `w_balance`, `w_uniformity`, `w_overall`,
`taint_centi`, `fault_centi` (all integers; points in hundredths).

## settlement_terms.json

Keys (all integers unless stated): `moisture_max_pm`, `moisture_penalty_cents_per_bag_pm`,
`certification_premium_minor`, `certification_premium_class` (text, a price class),
`standard_recovery_bps`, `prefinance_recovery_bps`, `cycle_cap_cents`.

## sheets.csv

Cupping sheets. Columns:

- `sheet`: sheet number, a positive integer unique within the file.
- `lot`: lot number.
- `code`: cupper code, resolved under cupper_codes.csv.
- `fragrance`, `flavor`, `aftertaste`, `acidity`, `body`, `balance`, `uniformity`, `overall`:
  attribute scores in hundredths of a point (integers); all eight are blank on a withdrawal.
- `taint_cups`, `fault_cups`: integers; blank on a withdrawal.
- `flag`: `Y` when the panel leader rejected the sheet, `N` otherwise.
- `replaces`: the sheet number of the sheet this row revises, or blank.

A row that names a sheet in `replaces` supersedes that sheet, and a superseded sheet no longer
counts. A row with blank attribute scores is a withdrawal: it supersedes the sheet it names and does
not count itself. A row that supersedes a withdrawal restores nothing by itself; it counts as a
sheet of its own. A `replaces` value that names no sheet of the file supersedes nothing. A sheet is
in force when no row supersedes it and it is not a withdrawal.

An in-force sheet whose lot is absent from lots.csv is an orphan of unknown lot. An in-force sheet
whose code names no cupper at its lot's session instant is an orphan of unknown code. Orphans take
no further part.

Duplicates: when more than one in-force sheet that is not an orphan remains for the same lot and
the same cupper, the sheet with the greatest sheet number counts and each of the others is set
aside as a duplicate. Sheet numbers are compared as integers. The duplicate rule is applied before
the flag is looked at.

Qualification: a sheet that counts qualifies for its lot when all of these hold: its `flag` is `N`;
its cupper holds a licence valid at the lot's session instant; the species of its cupper's form
(score_forms.csv, by the cupper's class) is the lot's species; and its cupper belongs to a
laboratory at the lot's session instant (lab_assignments.csv).

## thresholds.json

Key: `min_sheets` (integer, the minimum number of qualifying sheets for a cup score).
