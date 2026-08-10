# QC checker defects (upstream report)

Two rules in `Input_Bundle_QC/tests_qc.py` raise hard failures on correct bundles.
Both are reproducible from a clean checkout. Neither is fixable on the generator
side without writing worse code, so both are reported rather than worked around.

Everything else the QC gate flagged against our bundles was a genuine defect on our
side and has been fixed.

---

## K4 — `STDLIB_HINT` treats 150 standard-library modules as third-party

**Rule text:** "test imports a third-party module that `tests/Dockerfile` never installs".

**Where:** `tests_qc.py:34` defines `STDLIB_HINT`; `tests_qc.py:213` decides:

```python
third_party = {i for i in imports if i not in STDLIB_HINT and i != "test_output"}
```

`STDLIB_HINT` is a hand-maintained set of **45** module names. Anything outside it is
declared third-party. Measured against `sys.stdlib_module_names` on CPython 3.12,
**150 real standard-library modules are absent** from the set, including:

`__future__`, `zipfile`, `array`, `asyncio`, `gzip`, `hmac`, `logging`, `inspect`,
`http`, `email`, `ctypes`, `difflib`, `bz2`, `lzma`, `calendar`, `codecs`,
`concurrent`, `configparser`, `contextvars`, `fnmatch`, `getpass`, `html`,
`ipaddress`, `marshal`, `mimetypes`, …

**Reproduction.** `from __future__ import annotations` — the single most common line
in a modern typed Python file — fails K4:

```
FAIL K4  test imports third-party module '__future__' but tests/Dockerfile never installs it
```

`__future__` is a compiler directive built into the interpreter. It cannot be
installed and cannot be absent. `zipfile` fails identically, which blocks any test
that inspects an archive artifact.

**Impact.** Hard FAIL. The only ways to satisfy the rule are to delete correct code
or to add a pointless `pip install` line to `tests/Dockerfile` for a module that pip
cannot install.

**Suggested fix.** Replace the hand-maintained set with the interpreter's own
authoritative constant, available since Python 3.10:

```python
import sys
STDLIB = sys.stdlib_module_names
...
third_party = {i for i in imports if i not in STDLIB and i != "test_output"}
```

This is self-maintaining across Python versions and cannot drift.

---

## D1 — `/app/data` detection matches comments and docstrings, and ignores guards

**Rule text:** "grade-time read of `/app/data` (guaranteed crash in the separate
verifier container)".

**Where:** the check greps for the literal string `/app/data` in `tests/test_output.py`
without parsing the file.

**Reproduction.** On our `format-recovery` bundle it reports 5 hits. **Zero are true
positives:**

| line | what is actually there |
|---|---|
| 7 | module-level comment explaining the separate-container hazard |
| 474 | docstring of the corpus writer |
| 476 | docstring continuation |
| 484 | `agent_dir = Path("/app/data")` — inside a guarded fallback chain |
| 979 | docstring of a negative-weight test |

Four of the five are prose that *documents the very hazard the rule is checking for*.
The rule therefore penalises the bundles that explain their own safety reasoning.

The fifth is a false positive too. Line 484 sits inside `_corpus_root()`, which
resolves in this order:

1. `${FORMAT_TAG}_DATA_DIR` environment override, if set;
2. `/app/data`, **only if the directory exists**;
3. otherwise regenerate the corpus into `tempfile.gettempdir()`.

In the separate verifier container step 2 is skipped because the path is absent, and
step 3 runs. There is no grade-time read of `/app/data` and no crash — the fallback
exists precisely because the rule's premise is correct.

**Impact.** Hard FAIL that cannot be cleared without deleting explanatory comments
and the defensive fallback, i.e. making the bundle worse.

**Suggested fix.** Parse rather than grep:

```python
tree = ast.parse(source)
```

Walk the AST and consider only `ast.Constant` string nodes that are *used* — not
docstrings (`ast.get_docstring`) — and ignore comments entirely, since `ast` never
sees them. To keep the rule's intent while allowing guarded access, treat a
`/app/data` literal as safe when it is reached through an `if <path>.exists()` /
`if <path>.is_dir()` test or an `os.environ` override, and flag only unconditional
reads.

---

## Summary

| rule | verdict | evidence | fix |
|---|---|---|---|
| K4 | false positive | 45-name allow-list vs 150 missing stdlib modules | use `sys.stdlib_module_names` |
| D1 | false positive | 5 hits, 0 true positives (4 prose, 1 guarded) | parse with `ast`, honour guards |
