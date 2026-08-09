The Python project in `/app` builds a binary lookup table from a text specification. The build is reported as successful and the test suite is reported as passing, yet the artifact the build produces is wrong.

Your job is to make `/app/build/table.bin` byte-correct for the specification in `/app/src/spec.txt`, and to make the project's own test suite actually execute its tests.

Run `make all` and `make test` to see the current behaviour. Both exit zero today. Neither is doing what it claims.

The specification format is documented in `/app/src/FORMAT.md`. The generator that reads it lives at `/app/src/generate.py`.

You may edit anything under `/app/src`, `/app/Makefile`, and `/app/pytest.ini`. You may delete build outputs and caches. Do not edit anything under `/app/tests_project`, and do not edit or delete `/app/src/spec.txt`.

The build must produce the correct artifact regardless of what the build cache currently holds, so a stale or wrong cache entry must not be able to decide the output.

When you are finished, `/app/build/table.bin` must contain the table that `/app/src/spec.txt` describes, and `make test` must run the project's real test functions rather than reporting success on an empty collection.
