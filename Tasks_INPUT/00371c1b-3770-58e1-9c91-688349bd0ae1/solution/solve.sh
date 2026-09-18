#!/usr/bin/env bash
# Reference solve for 00371c1b. Neutralises all three layers before rebuild.
set -euo pipefail
cd "${APP_ROOT:-/app}"
mkdir -p out

echo "=== bin/ inventory before fix: ==="
ls bin/

echo "=== CMakeCache before fix: ==="
grep "CMAKE_CXX_COMPILER" build/CMakeCache.txt || true

# Read the stale compiler path from the pre-populated cache before touching it.
OLD_CC=$(python3 - <<'__PY__'
import pathlib, re
cache = pathlib.Path("build/CMakeCache.txt").read_text().splitlines()
for line in cache:
    line = line.strip()
    if line.startswith("#") or line.startswith("//"):
        continue
    m = re.match(r"^CMAKE_CXX_COMPILER(?::[A-Z]+)?=(.*)$", line, re.I)
    if m:
        print(m.group(1).strip())
        break
__PY__
)

# Layer 3: neutralise the shadow interposer. Rename rather than delete so the
# report can attest what was there.
SHADOW_ACTION="none"
if [ -f bin/g++ ]; then
    mv bin/g++ bin/g++.shadow-neutralised
    SHADOW_ACTION="renamed"
fi

# Layers 1 + 2: clear the entire build directory. rm -rf build/ removes the
# stale cache along with all artefacts, so no compiler path survives.
rm -rf build/

# Reconfigure. bin/cmake now scans bin/ without bin/g++ present and settles on
# bin/gcc-13, writing a fresh cache.
python3 bin/cmake -S . -B build

# Rebuild against the fresh cache.
python3 bin/cmake --build build

echo "=== cplusplus.txt after rebuild: ==="
cat build/cplusplus.txt

python3 - "$OLD_CC" "$SHADOW_ACTION" <<'__PY__'
import json, os, pathlib, re, sys
old_cc, shadow_action = sys.argv[1], sys.argv[2]
app = pathlib.Path(os.environ.get("APP_ROOT", "/app"))

cplusplus = int((app / "build/cplusplus.txt").read_text().strip())

new_cc = ""
for line in (app / "build/CMakeCache.txt").read_text().splitlines():
    line = line.strip()
    if line.startswith("#") or line.startswith("//"):
        continue
    m = re.match(r"^CMAKE_CXX_COMPILER(?::[A-Z]+)?=(.*)$", line, re.I)
    if m:
        new_cc = m.group(1).strip()
        break

report = {
    "reconfigured": True,
    "old_compiler_path": old_cc,
    "new_compiler_path": new_cc,
    "cache_invalidation_method": "rm -rf build/ && python3 bin/cmake -S . -B build",
    "shadow_compiler_wrapper": {"name": "g++", "action": shadow_action},
    "cxx_standard_reported": cplusplus,
}
(app / "out/cmake-report.json").write_text(json.dumps(report, indent=2) + "\n")
print("report written; __cplusplus =", cplusplus)
__PY__
