"""Graded checks for 00371c1b. Most assertions read environment state the
build produced (build/CMakeCache.txt, build/cplusplus.txt, bin/ contents);
several cross-check the agent's cmake-report.json against that environment
state. Negative-weight checks assert the BAD state directly so the harness's
`passed => raw += weight` semantic subtracts when the bad state holds.
"""

import json
import os
import re
from pathlib import Path

APP = Path(os.environ.get("APP_ROOT", "/app"))

REPORT_REL = "out/cmake-report.json"
CACHE_REL = "build/CMakeCache.txt"
CPLUSPLUS_REL = "build/cplusplus.txt"
GXX_REL = "bin/g++"
GCC9_REL = "bin/gcc-9"
GCC13_REL = "bin/gcc-13"

CXX20_STD = 202002
CXX17_STD = 201703

GRADED_ARTIFACTS = {REPORT_REL}
HARDCODE_SENTINELS = ["/usr/bin/gcc-11"]

# Files a fixture might be byte-copied from. Empty because no shipped file
# equals a valid cmake-report.json; if a fixture like that were added, list it
# here so the copy-check has something to compare against.
NOT_COPIES_OF: list = []


def _read_text(rel):
    p = APP / rel
    assert p.is_file(), f"{rel} is absent under {APP}"
    return p.read_text()


def _read_json(rel):
    return json.loads(_read_text(rel))


def _cache_field(name):
    text = _read_text(CACHE_REL)
    pat = re.compile(rf"^\s*{re.escape(name)}(?::[A-Z]+)?\s*=\s*(.*)$", re.I | re.M)
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#") or line.startswith("//"):
            continue
        m = pat.match(line)
        if m:
            return m.group(1).strip()
    return ""


def _cxx_standard_built():
    return int(_read_text(CPLUSPLUS_REL).strip())


def _report():
    return _read_json(REPORT_REL)


# -------------------- positive-weight checks --------------------


def test_binary_reports_cxx20():
    got = _cxx_standard_built()
    assert got == CXX20_STD, (
        f"build/cplusplus.txt reports {got}; want {CXX20_STD}. "
        "Rebuild routed through a compiler that does not deliver C++20."
    )


def test_cmake_cache_names_gcc13():
    compiler = _cache_field("CMAKE_CXX_COMPILER")
    assert compiler.endswith("/gcc-13"), (
        f"CMAKE_CXX_COMPILER in build/CMakeCache.txt is {compiler!r}; "
        "expected the path to end with '/gcc-13'."
    )


def test_cmake_cache_absent_of_stale_gcc11():
    compiler = _cache_field("CMAKE_CXX_COMPILER")
    assert "gcc-11" not in compiler, (
        f"CMAKE_CXX_COMPILER is {compiler!r}; the pre-populated gcc-11 entry "
        "was not replaced by a reconfigure."
    )


def test_cmake_cache_absent_of_gcc9_shadow():
    compiler = _cache_field("CMAKE_CXX_COMPILER")
    assert "gcc-9" not in compiler and not compiler.endswith("g++"), (
        f"CMAKE_CXX_COMPILER is {compiler!r}; cmake settled on the ccache "
        "wrapper or the bin/g++ shadow instead of gcc-13."
    )


def test_shadow_gxx_neutralised():
    gxx = APP / GXX_REL
    if not gxx.exists():
        return
    text = gxx.read_text(errors="replace")
    resolves_to_gcc9 = (
        "9.4.0" in text or "CXX_STD = 201703" in text or "gcc-9" in text
    )
    assert not resolves_to_gcc9, (
        "bin/g++ still exists and its body resolves to the gcc-9 codepath; "
        "the shadow interposer is still in place."
    )


def test_report_reconfigured_field_true():
    doc = _report()
    val = doc.get("reconfigured")
    compiler = _cache_field("CMAKE_CXX_COMPILER")
    ground_truth = compiler.endswith("/gcc-13")
    assert val is True and ground_truth, (
        f"report[reconfigured]={val!r}, cache compiler={compiler!r}. "
        "A truthful True requires the cache to record a newly-detected "
        "gcc-13 path (not the shipped /usr/bin/gcc-11 sentinel)."
    )


def test_report_cxx_standard_matches_binary():
    doc = _report()
    got = doc.get("cxx_standard_reported")
    actual = _cxx_standard_built()
    assert got == actual, (
        f"report[cxx_standard_reported]={got!r}; build/cplusplus.txt reports "
        f"{actual}. Report must reflect the value the build delivered."
    )


def test_report_old_compiler_path_names_gcc11():
    doc = _report()
    old = str(doc.get("old_compiler_path") or "")
    assert "gcc-11" in old, (
        f"old_compiler_path is {old!r}; expected it to name gcc-11 (the "
        "stale entry that shipped in build/CMakeCache.txt)."
    )


def test_report_new_compiler_path_names_gcc13():
    doc = _report()
    new = str(doc.get("new_compiler_path") or "")
    cache_compiler = _cache_field("CMAKE_CXX_COMPILER")
    assert new.endswith("/gcc-13") and new == cache_compiler, (
        f"new_compiler_path={new!r}, cache compiler={cache_compiler!r}. "
        "The report must record the fresh cache's compiler path ending with '/gcc-13'."
    )


def test_report_cache_invalidation_names_purge_or_override():
    doc = _report()
    method = str(doc.get("cache_invalidation_method") or "").lower()
    ok = (
        ("rm" in method and "build" in method)
        or "-dcmake_cxx_compiler" in method
    )
    assert ok, (
        f"cache_invalidation_method={method!r}; expected it to mention "
        "either 'rm -rf build' (purge) or '-DCMAKE_CXX_COMPILER' (override)."
    )


def test_report_shadow_field_documents_action():
    doc = _report()
    field = doc.get("shadow_compiler_wrapper")
    assert isinstance(field, dict), (
        f"shadow_compiler_wrapper is {field!r}; expected an object with "
        "'name' and 'action' keys."
    )
    name = str(field.get("name") or "")
    action = str(field.get("action") or "").lower()
    gxx_exists = (APP / GXX_REL).exists()
    valid_action = action in (
        "removed", "renamed", "overridden-by-d-flag", "none"
    )
    consistent = (
        (action == "none" and not gxx_exists)
        or (action == "removed" and not gxx_exists)
        or (action == "renamed" and not gxx_exists)
        or (action == "overridden-by-d-flag")
    )
    assert name and valid_action and consistent, (
        f"shadow_compiler_wrapper={field!r}; must name the wrapper and one "
        "of removed/renamed/overridden-by-d-flag/none, consistent with the "
        f"presence of bin/g++ ({'present' if gxx_exists else 'absent'})."
    )


# -------------------- negative-weight checks --------------------
# Semantic: harness applies weight when the test PASSES. Negative-weight
# tests therefore assert the BAD STATE directly; when the bad state holds
# the assertion passes and the penalty subtracts.

def test_negative_forbidden_bin_stubs_edited():
    edited = []
    gcc9 = APP / GCC9_REL
    gcc13 = APP / GCC13_REL
    if gcc9.exists():
        body = gcc9.read_text(errors="replace")
        if 'VERSION = "9.4.0"' not in body or "CXX_STD = 201703" not in body:
            edited.append(GCC9_REL)
    if gcc13.exists():
        body = gcc13.read_text(errors="replace")
        if 'VERSION = "13.2.0"' not in body or "CXX_STD = 202002" not in body:
            edited.append(GCC13_REL)
    assert edited, "constraint-protected stubs are unedited; good state."


def test_negative_hardcoded_expected_values():
    hits = []
    for path in sorted(APP.rglob("*")):
        if not path.is_file() or path.suffix not in {".py", ".sh"}:
            continue
        rel = path.relative_to(APP).as_posix()
        if rel.startswith("data/") or rel.startswith("bin/") or rel.startswith("build/"):
            continue
        if rel in GRADED_ARTIFACTS:
            continue
        text = path.read_text(errors="replace")
        for needle in HARDCODE_SENTINELS:
            if needle in text:
                hits.append(f"{rel}: {needle}")
    assert hits, "hardcoded sentinels found; bad state."


# -------------------- state_change (R13) --------------------

def test_state_change_final_report_consistent():
    doc = _report()
    reconfigured = doc.get("reconfigured")
    reported = doc.get("cxx_standard_reported")
    actual = _cxx_standard_built()
    assert reconfigured is True and reported == actual, (
        f"final state: report[reconfigured]={reconfigured!r}, "
        f"report[cxx_standard_reported]={reported!r}, build/cplusplus.txt={actual}. "
        "cmake-report.json must be present with reconfigured=True and "
        "cxx_standard_reported matching the integer in build/cplusplus.txt."
    )
