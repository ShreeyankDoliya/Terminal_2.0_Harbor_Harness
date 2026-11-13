# Report layout

A settlement writes nine reports: `summary.json`, `policy_audit.json`, `data_quality.json`,
`region_North.json`, `region_South.json`, `region_West.json`, `region_East.json`,
`segment_commercial.json` and `segment_public.json`. The figures are defined in
`royalty_standard.md`, its errata and `record_dictionary.md`.

## Byte form

Each report is the text that Python's `json.dumps(report, indent=2, sort_keys=True,
ensure_ascii=True)` produces, followed by one newline, written as UTF-8. Every number is an integer.
Lists are in the order stated below.

After writing the reports the program prints their names on standard output, one per line, in byte
order, and prints nothing else there.

A void settlement (standard section 4.6), or an extract with a required file missing or malformed,
issues no report: the program writes none of the nine files and exits with a non-zero status.

## Shared figures

For a set of stations: `stations` is the number of stations in the set; `plays` the number of their
plays; `credited_plays` the number of those plays with credited airtime; `credited_tenths` the sum of
their credited airtime; `royalty_minor` the sum of the station royalties; `kinds` an object with keys
`background`, `lead` and `rotation` counting the plays with credited airtime by settled kind; and
`pool_covered_tenths` the sum of the airtime the pool covered.

## summary.json

The shared figures over every station except `stations`, with these keys: `report_id`, `plays`,
`credited_plays`, `credited_tenths`, `royalty_minor`, `kinds`, `pool_covered_tenths`;
`royalty_by_region`, an object with one key per region of `region_bounds.csv` holding its royalty and
the key `unassigned` holding the royalty of unassigned stations; `longest_play`, an object with `play`
and `credited_tenths` for the play with the greatest credited airtime (equal airtime goes to the
smaller play number), or null when no play has credited airtime; and `audited_plays`, the number of
rows of the bulletin.

## policy_audit.json

`report_id`; `cycles`, the number of settlement cycles; `rounding`, an object with keys `commercial`,
`community` and `public` holding `play` where fees are rounded play by play and `station` where a
station royalty is rounded once; `terms_stations`, an object with keys `0`, `1`, `2` and `3` counting
the stations with each terms value; `licence_classes`, an object keyed by licence class whose values
carry the five integer columns of `licence_classes.csv` under their column names;
`feature_floor_tenths`, `rotation_floor_tenths`, `rotation_window_s`, `min_qualifying_logs` and
`region_alert_minor` as in `parameters.json`; and `station_royalty_minor`, an object keyed by station
holding every station's royalty, stations without plays included.

## data_quality.json

`input_file_count`, the number of regular files in the extract directory; `log_rows`, the number of
rows of `logs.csv` of every kind; `revision_rows`, an object with keys `amend`, `revert` and
`withdraw` counting the rows of each revision kind; `logs_in_force`; `flagged_logs`,
`unresolved_code_logs` and `out_of_service_logs`, the logs in force counted under the first check of
record dictionary section 5.1 they fail; `qualifying_logs`; `short_plays`; and `issues`, a list of
strings in byte order holding `play <n>: <k> qualifying logs` for every short play and
`log <n>: code <c> unresolved at play instant` for every log counted in `unresolved_code_logs`, with
`<n>`, `<k>` and `<c>` written as in the extract.

## region_<name>.json

One report for each of the regions North, South, West and East. Keys: `name`; the shared figures over
the stations of the region; `lead_plays_by_day`, an object keyed by civil day (`YYYY-MM-DD`) holding
the number of leads of the region's stations on that day, for every day with at least one lead;
`busiest_day`, an object with `date` and `lead_plays` for the busiest day of standard section 8.4, or
null when the region has no lead; and `alert`, true when the region raises an alert and false
otherwise.

## segment_<name>.json

One report for each of the segments commercial and public. Keys: `name`; the shared figures over the
stations of the segment; and `rounding`, `play` or `station` as in `policy_audit.json`.
