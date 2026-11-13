# Record dictionary

This dictionary describes every file of an extract. The settlement rules are in
`royalty_standard.md` (and its errata); the report shapes are in `report_layout.md`.

## 1. Conventions

1.1 CSV files have one header row, comma separators, no quoting and no embedded commas. A blank cell
is empty. Integers are written in decimal; play numbers and log numbers are compared as integers.

1.2 Instants are UTC instants as defined in standard section 1.1. A validity interval written as a
`from` and a `to` column holds from `from` inclusive to `to` exclusive; a blank `to` is open.

1.3 Codes and identifiers are compared exactly as written.

## 2. Files

| File | Holds |
|---|---|
| `plays.csv` | one row per broadcast play |
| `logs.csv` | the logs of the monitoring posts and their revisions |
| `post_codes.csv` | which post writes under a code, and when |
| `posts.csv` | the monitoring posts, their class and their service interval |
| `post_classes.csv` | the unit each post class writes its logged figures in |
| `vendor_roll.csv` | which monitoring vendor each post belongs to, and when |
| `stations.csv` | the member stations |
| `licence_classes.csv` | rates, weekly allowance and pool cap of each licence class |
| `works.csv` | which work a work code names, and when |
| `region_bounds.csv` | the area ranges of the regions |
| `audit_bulletin.csv` | the Rights Audit Office bulletin |
| `trim_register.csv` | the register of adopted trims |
| `parameters.json` | period, cycles, civil time and settlement parameters |

## 3. plays.csv

`play,station,work_code,instant`: the play number, the station that broadcast it, the work code it
was announced under and the instant it started.

## 4. logs.csv and revisions

4.1 `log,play,post_code,source,logged,flag,kind,revises`. `kind` is `O` for an original log, `A` for
an amendment, `W` for a withdrawal and `R` for a revert. `revises` is blank on an original and names
the original log number on every other kind.

4.2 Rows take effect in ascending log number. An amendment replaces the target log's `play`,
`post_code`, `source`, `logged` and `flag` with its own and keeps it in force. A withdrawal takes the
target out of force. A revert puts the target back in force exactly as its original row was written,
whatever amendments or withdrawals came before. The logs in force are the targets as they stand after
the last row; only logs in force can qualify.

## 5. Qualification

5.1 A log in force qualifies for its play when all three checks pass, taken in this order: its `flag`
is blank (`F` marks a fragment, `X` a log the post itself excluded); its `post_code` names a post at
the play instant (`post_codes.csv`); and that post is in service at the play instant (`posts.csv`).
A log that fails a check is counted under the first check it fails.

5.2 The qualifying logs of a play are what its credited airtime is built from; the mean, the rounding
and the minimum number of qualifying logs are in standard section 3.

## 6. Airtime of a log

6.1 `logged` is written in the unit of the post's class: `unit_exponent` 1 is tenths of a second and
2 is hundredths. A figure in hundredths is converted to tenths by dividing by ten, a half tenth
rounded up.

6.2 `source` is `A` for a log taken off air and `R` for a log taken from the vendor relay. The relay
carries every play on two legs, a primary and a mirror stream, and a relay log records the figure of
both legs together; the airtime of a relay log is half of its converted figure, a half tenth rounded
up. The airtime of an off-air log is its converted figure.

6.3 The log value adds the trims of standard section 4 to the airtime.

## 7. Posts and vendors

7.1 `post_codes.csv`: `code,post,valid_from,valid_to`. A code can pass from one post to another; the
post a log belongs to is the one its code names at the play instant.

7.2 `posts.csv`: `post,post_class,in_service_from,in_service_to`. `post_classes.csv`:
`post_class,unit_exponent,description`.

7.3 `vendor_roll.csv`: `post,vendor,member_from,member_to`. A post belongs to exactly one vendor at
any instant and may move from one vendor to another.

## 8. Stations, works and regions

8.1 `stations.csv`: `station,segment,licence_class,area,terms`. `segment` is `commercial`, `public` or
`community`. `terms` is the two-bit field of standard section 6.3.

8.2 `licence_classes.csv`: `licence_class,feature_rate,rotation_rate,background_rate,
weekly_allowance_tenths,pool_cap_tenths`.

8.3 `works.csv`: `work_code,work,valid_from,valid_to`. A work code can be pointed at another work
from an instant on; a play's work is the one its code names at the play instant.

8.4 `region_bounds.csv`: `region,area_from,area_to`.

## 9. Bulletin, register and parameters

9.1 `audit_bulletin.csv`: `play,audited_tenths`, the audited airtime of each play the Rights Audit
Office audited, in tenths of a second (standard section 3.3).

9.2 `trim_register.csv`: `kind,id,trim_tenths,adopted_on`, the register of trims the Collective
adopted, one row per post or vendor, with the date each was adopted.

9.3 `parameters.json`: `report_id`; `period_start` and `period_end`; `cycle_starts`; `civil_time`
with `standard_offset_min`, `summer_offset_min`, `summer_start` and `summer_end`;
`min_qualifying_logs`; `feature_floor_tenths`; `rotation_floor_tenths`; `rotation_window_s`;
`region_alert_minor`.
