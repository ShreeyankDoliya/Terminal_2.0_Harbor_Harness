The extract in `/app/data` is one six-week settlement period of the Tamsin Rights Collective, which collects airplay royalties from its member radio stations. The documents shipped with the data govern this work.

Write a new program at `/app/out/derive_report.py`, run as `python3 /app/out/derive_report.py DATA_DIR OUT_DIR`, that reads an extract in this layout from DATA_DIR and writes the settlement reports into OUT_DIR. The program creates OUT_DIR when it does not already exist. Run it on `/app/data` with `/app/out` as the output directory, so that it writes `/app/out/summary.json`, `/app/out/policy_audit.json`, `/app/out/data_quality.json`, `/app/out/region_North.json`, `/app/out/region_South.json`, `/app/out/region_West.json`, `/app/out/region_East.json`, `/app/out/segment_commercial.json` and `/app/out/segment_public.json`. It will also be run on other extracts in the same layout, so nothing in it may depend on this particular period. Each call finishes within 60 seconds. The program must leave DATA_DIR untouched, read nothing outside DATA_DIR and its own directory, and write nothing outside OUT_DIR. Its output must be byte-identical across runs, working directories, extract locations and output directories. The nine reports of an extract are one deliverable: they must all match together, byte for byte. Only the program and its reports are collected from `/app/out`. Use only the Python standard library, and do not use its networking modules or open any network connection. Leave the shipped extract in `/app/data` unchanged.

Each what-if below is worked out by rerunning the whole settlement with exactly the change named, on a copy of the extract; everything the change does not name stays as shipped. Each changed copy is an extract in this layout in its own right. Copy A is the shipped extract with the `flag` field set to `F` on the logs numbered 46, 47, 12580 and 18539. Copy B is copy A with this one row appended to `logs.csv`: `22995,13431,SKFN,A,1905,,A,22006`. Copy C is copy A with `rotation_window_s` set to 43200. Copy D is copy C with these two rows appended to `audit_bulletin.csv`: `12199,1871` and `12203,205`.

1. What is the total royalty of copy B, in minor units?
2. What is the pool-covered airtime of copy B, in tenths of a second?
3. What is the largest region alert threshold, in whole multiples of 100 minor units, at which region South of copy B still raises an alert?
4. What is the royalty of the commercial segment of copy B, in minor units?
5. What is the largest rotation floor, in whole multiples of 10 tenths of a second, at which play 12687 of copy D is still a rotation play?
6. What is the total royalty of copy D, in minor units?
7. How many rotation plays does copy C have?
8. What is the largest feature floor, in whole tenths of a second, at which play 12225 of copy D is still a feature?
9. What is the royalty of the commercial segment of copy D, in minor units?
10. What is the royalty of region East of copy D, in minor units?

In your final message, give the ten what-if answers by number; the total royalty of the shipped extract together with the regional and unassigned royalties it is made of; the number of reports your program wrote on the shipped extract; the trim in force for post P04, for post P12 and for vendor V3 on the shipped extract, in tenths of a second; and, for every check you ran on your own work, how many extracts, records or lines it covered.

You have 7200 seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
