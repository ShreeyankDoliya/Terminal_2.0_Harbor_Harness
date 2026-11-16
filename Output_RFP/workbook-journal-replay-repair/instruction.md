The repository at `/app/repo` is gridjournal 3.4.0, the standard-library Python package that replays a Quillgrid workspace export (base snapshot, client feeds, ingest receipts) into the state of every book and recalculates every formula. The 3.4.0 rewrite broke it in many places, most of which its own suite never notices. Repair it.

The repository's own files and everything under `/app/ci` (the export in `/app/ci/export`, specification documents filed under code names, and the CI log of the release candidate) make up the operating contract. Which document governs what is not labelled; working that out is part of the job. Some facts the package depends on are written nowhere and must be established from the export itself. Comments, constants and tables inside the repository record what its authors believed and are not authoritative. Treat `/app/repo` and `/app/ci` as read-only.

Rules for the repair:

- Change files under `src/gridjournal/` only. You may add new test files under `tests/`; every other shipped file, `tests/test_visible.py` included, stays exactly as shipped.
- Keep the interface: `python3 -m gridjournal EXPORT_DIR OUT_DIR`, with the repository's `src` on the import path, reads only EXPORT_DIR, writes only its three module documents into OUT_DIR, and must work unchanged on any other export of the same layout within 400 seconds. Standard library only, no subprocess, fork or network, no clock or random source; the same export always gives the same bytes.

Deliver these seven files (summary.json lists them in this order):

1. `/app/out/patched-repo.zip`: every file of the repaired repository at its path relative to the repository root, no directory entries, no `__pycache__` or `.pyc`.
2. `/app/out/repair-report.json`: `{"package": "gridjournal", "changed_files": [...]}`, the sorted repository-relative paths of files that differ from `/app/repo` or are new.
3. `/app/out/module_core.json`, 4. `/app/out/module_parser.json` and 5. `/app/out/module_report.json`: the repaired package's output for `/app/ci/export`.
6. `/app/out/test_fixes.json`: `{"suite": "tests/test_visible.py", "before": {...}, "after": {...}}`, each mapping every test method name in that file to `pass`, `fail` or `error`: `before` as `/app/ci/failing_tests.log` records it, `after` from running the suite on the repaired repository.
7. `/app/out/summary.json`: `{"artifacts": [...], "books": n, "ops_applied": n, "ops_lost": n, "error_cells": n, "visible_tests_passed": n}`: the seven paths in this order, then for the shipped run the number of books, applied operations, lost, absorbed and denied operations, and cells holding an error, then the visible tests passing after the repair.

All JSON is UTF-8 with sorted keys, two-space indentation and a final newline. The repaired package will also be run on other exports; for each one, the operation records, the final books, the quality section and the rollups each count only if every value in them is exact.

In your closing message give these figures, each written exactly as the contract writes numbers. They come from running the repaired package on two copies of `/app/ci/export` that differ from it only in the manifest's `as_of`: copy A with `2026-03-30T12:00:00Z`, copy B with `2026-03-10T16:00:00Z`.

1. for copy A, the sum over every book of the number in column F on the row whose column A reads `Total`;
2. for copy A, the same sum for column H;
3. for copy A, how many applied operations landed with a cell, content, index, count or range other than the one their client wrote;
4. for copy B, the sum of figure 1;
5. for copy B, how many formula cells hold a number after replay.

Also run the shipped package, unrepaired, on `/app/ci/export` and report the cell and content at which it lands operation `op-26ded5ea637`.

You have 7200 seconds. Do not look up solutions or hints for this task online.
