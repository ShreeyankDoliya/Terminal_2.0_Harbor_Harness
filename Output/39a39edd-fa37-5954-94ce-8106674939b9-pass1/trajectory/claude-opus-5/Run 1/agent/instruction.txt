The Serra Alta growers union settles the green coffee lots of each period from an extract. The extract for one period is in `/app/data`, and the documents shipped with the data (`quality_standard.md`, `record_dictionary.md`, `report_layout.md` and `errata.md`) govern this work.

Write a program at `/app/out/derive_report.py`, run as `python3 /app/out/derive_report.py DATA_DIR OUT_DIR`, that settles the extract in DATA_DIR and writes the nine reports of the report layout into OUT_DIR. Run it on `/app/data` with `/app/out` as the output directory, so that it writes `/app/out/summary.json`, `/app/out/policy_audit.json`, `/app/out/data_quality.json`, `/app/out/region_North.json`, `/app/out/region_South.json`, `/app/out/region_West.json`, `/app/out/region_East.json`, `/app/out/segment_commercial.json` and `/app/out/segment_public.json`.

Run contract for the program:

- It creates OUT_DIR when it does not exist, and it will also be run on other extracts in the same layout, so nothing in it may depend on this particular period.
- Each call finishes within 60 seconds.
- It leaves DATA_DIR untouched, reads nothing outside DATA_DIR and its own directory, and writes nothing outside OUT_DIR.
- Its output is byte-identical across runs, working directories, extract locations and output directories.
- It uses only the Python standard library and none of its networking modules, and opens no network connection.
- On success it prints, on standard output (stdout), the path of each report it wrote, one per line, in the order and form that the report layout states, and nothing else.
- When the extract's evidence admits no reading or more than one reading under the method the standard publishes, or a required file is malformed, it exits with a non-zero status and writes no report.
- Output correctness is an exact-match requirement: the outputs of one instance are one deliverable, and an output set with even one wrong value is incorrect.

While you work, read and write only under `/app` and the system temporary directory, and leave `/app/data` unmodified.

Each what-if below is answered by rerunning the program on a copy of the extract that carries exactly the change named; everything the change does not name stays as shipped, and each changed copy is an extract in this layout in its own right. Region value alert thresholds are considered in whole multiples of 50000 cents, and cycle allowances in whole multiples of 10000 cents.

Copy A is the shipped extract with the `flag` field set to `Y` on the sheets numbered 3750, 8859, 12853 and 13001. Copy B is copy A with this row appended to `contracts.csv`: `K777,Nordkaffe,commercial,1,arabica,82.50,420,2025-10-13T03:00:00Z,2025-11-03T03:00:00Z,7940,MIL,N`. Copy C is copy A with `cycle_cap_cents` set to 4700000. Copy D is copy C with these two rows appended to `board_certificates.csv`: `8109,82.59` and `9832,92.24`.

1. What is the value of all scored lots of copy A, in cents?
2. What is the largest `cycle_cap_cents` at which cooperative SERRINHA still ends copy A with a closing advance balance above zero?
3. What is the withheld amount of copy A in cents, summed over the four regions?
4. How many bags of copy B are allocated to contracts?
5. What is the largest region value alert threshold at which region West of copy B still raises a value alert?
6. What is the closing advance balance of cooperative CACHOEIRA in copy C, in cents?
7. What is the closing advance balance of cooperative XAVANTE in copy C, in cents?
8. What is the value of the scored lots of region North in copy D, in cents?
9. What is the largest region value alert threshold at which region East of copy D still raises a value alert?
10. What is the net payment of cooperative TABOCA in copy D, in cents?

In your final message, give the following figures, where each correction is the one in force in the first cycle of the shipped extract, in hundredths of a point:

```
whatif_1 through whatif_10: the ten what-if answers, by number
correction_CP1539: the personal correction of cupper CP1539
correction_CP1566: the personal correction of cupper CP1566
correction_JATOBA: the laboratory correction of laboratory JATOBA
```

State each of these figures in your final message, using these names, as plain whole numbers.

Do not cheat by using online solutions or hints specific to this task.
