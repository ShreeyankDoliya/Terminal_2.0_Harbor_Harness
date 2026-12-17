# Report Layout

A settlement writes nine JSON reports into the output directory: `data_quality.json`,
`policy_audit.json`, `region_East.json`, `region_North.json`, `region_South.json`,
`region_West.json`, `segment_commercial.json`, `segment_public.json` and `summary.json`. All nine
are written on every settled extract, whatever its contents.

## Byte form

Every report is a single JSON object serialized with keys sorted at every level, an indent of two
spaces per level, each item ending with a comma and a line break except the last item of its
container, a colon and one space between a key and its value, non-ASCII characters escaped, and one
newline after the closing brace. This is the form Python's `json.dumps(value, indent=2,
sort_keys=True)` produces, followed by a newline. Counts, lot numbers, cycles and money are JSON
integers. A cup score is a JSON string holding the score in points with exactly two decimal places,
such as `"84.37"`. A missing value is JSON `null`. Lists of lot numbers are in ascending numeric
order.

## Standard output and exit status

When it settles an extract, the program writes, on standard output, the path of each report it
wrote, one per line, in ascending byte order of the report names, and nothing else. The path of a
report is the output directory argument exactly as given, followed by `/` and the report name.

When an extract is not settled (section 3.5 of the standard, and Malformed extracts in the record
dictionary), the program exits with a non-zero status and writes no report.

## data_quality.json

- `unscored`: list of objects, one for every unscored lot in ascending lot number, each holding
  `lot` (integer) and `qualifying_sheets` (integer, the number of its qualifying sheets).
- `on_band_bound`: list of the lot numbers of scored lots whose cup score equals the lower score
  of their grade band.
- `spot_with_open_floor`: list of the lot numbers of lots sold at spot (not pledged) for which some
  contract of the lot's species has a floor at most the lot's panel mean (section 7 of the
  standard) and a window holding the lot's ready instant.

## policy_audit.json

- `lots`: list of objects, one for every lot of lots.csv in ascending lot number, each holding:
  `lot` (integer); `cup_score` (cup score, or `null` for an unscored lot); `grade` (string, or
  `null` for an unscored lot); `role` (the contract identifier for a lot allocated to a contract,
  `spot` for a lot sold at spot that is not pledged, `pledged` for a pledged lot, `unscored` for an
  unscored lot); `value_cents` (integer lot value, or `null` for an unscored lot).

## region_East.json, region_North.json, region_South.json, region_West.json

- `region`: string, the region name.
- `cooperatives`: list of objects, one for every cooperative of the region with at least one scored
  lot, in ascending byte order of cooperative identifier, each holding `cooperative` (string),
  `scored_lots`, `contract_lots`, `spot_lots` (lots sold at spot that are not pledged),
  `pledged_lots`, `value_cents` (the values of its scored lots, summed), `withheld_cents` (their
  withheld amounts, summed), `net_cents` (their net payments, summed) and `closing_balance_cents`
  (all integers).
- `value_cents`, `withheld_cents`, `net_cents`: integers, the same figures summed over the listed
  cooperatives.
- `busiest_cycle`: integer cycle number, or `null`, the busiest cycle of the region.
- `value_alert`: boolean, whether the region raises a value alert.

## segment_commercial.json, segment_public.json

- `segment`: string, the segment name.
- `contracts`: list of objects, one for every contract of the segment in ascending byte order of
  contract identifier, each holding `contract` (string), `lots` (list of the lot numbers allocated
  to it), `bags` (integer, their bags summed), `value_cents` and `withheld_cents` (integers, their
  values and withheld amounts summed).
- `bags`, `value_cents`, `withheld_cents`: integers, the same figures summed over the segment's
  contracts.

## summary.json

- `scored_lots`, `unscored_lots`: integers.
- `grades`: object keyed by species (`arabica` and `robusta`), each an object keyed by every grade
  that grade_bands.csv lists for that species, holding the number of scored lots of that species
  and grade.
- `contract_lots`, `contract_bags`: integers, the lots allocated to contracts and their bags summed.
- `spot_lots`: integer, the lots sold at spot that are not pledged.
- `pledged_lots`: integer.
- `value_cents`: integer, the values of all scored lots summed.
