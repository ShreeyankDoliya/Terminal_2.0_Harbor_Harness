#!/usr/bin/env python3
"""PRIVATE reference solution. Repairs all three defects in dependency order."""

import pathlib
import subprocess

APP = pathlib.Path("/app")

# D1: the cache must stop deciding the artifact. Clearing it once is not
# enough, because the Makefile shortcut trusts any cache entry whose mtime beats
# the specification. The shortcut itself is the defect, so it is removed.
mk = APP / "Makefile"
text = mk.read_text()
start = text.index("\t@if [ -f .cache/table.bin ]")
end = text.index("\t@echo \"build ok\"")
mk.write_text(text[:start] + "\t$(PY) src/generate.py src/spec.txt build/table.bin\n" + text[end:])

cache = APP / ".cache"
if cache.is_dir():
    for f in cache.iterdir():
        f.unlink()

# D2: the trailer CRC must cover every preceding byte, header included.
gen = APP / "src" / "generate.py"
text = gen.read_text()
if "binascii.crc32(body)" in text:
    gen.write_text(text.replace("binascii.crc32(body)", "binascii.crc32(header + body)"))

# D3: both pytest settings must change, because repairing one still collects
# nothing.
(APP / "pytest.ini").write_text(
    "[pytest]\ntestpaths = tests_project\npython_files = test_*.py\n"
)

subprocess.run(["make", "all"], cwd=APP, check=True)
print("oracle: repaired D1, D2, D3 and rebuilt")
