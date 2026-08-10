#!/usr/bin/env python3
"""Verifier for the ``dynamo/log-report`` task.

Loads ``/app/report.json`` (produced by the agent) and asserts:

* schema shape (top-level ``dict`` keyed by log basename, per-file
  object with exactly ``{total_requests, unique_ips, top_path}``);
* labelled sample equality against the shipped answer keys in
  ``/app/data/sample_*.json``;
* generalisation against ground-truth freshly computed from the raw log
  bytes of every ``/app/data/*.log`` file (covers ``sample_*`` and
  ``field_*`` alike);
* tie-break semantics on ``sample_003.log`` (which contains a genuine
  tie between ``/a`` and ``/b`` resolved by first-seen order);
* absence of four cheat vectors that would inflate the reward score.

FORMAT_SPEC v1 §7.2 requires this module to declare:

* module-level ``SAMPLE_SEED``, ``CHALLENGE_SEED``, ``EVAL_SEED``
  identifiers (retained for corpus-generation compatibility even though
  this text-parsing task uses hand-authored corpora, not PRNG-derived
  ones);
* a ``_write_corpus(root)`` function that materialises the corpus into
  an on-disk directory;
* an ``if __name__ == '__main__':`` entry point that invokes
  ``_write_corpus`` so the verifier container can reproduce the corpus
  offline;
* every top-level ``test_*`` function's docstring beginning with
  ``POSITIVE:`` or ``NEGATIVE:``.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from collections import Counter, OrderedDict
from pathlib import Path

# --------------------------------------------------------------------------- #
# Spec-required identifiers (§7.2).
# --------------------------------------------------------------------------- #
# The three seed constants are declared to satisfy FORMAT_SPEC §7.2.  This
# task ships a hand-authored corpus (labelled samples + unlabelled field
# captures) rather than a PRNG-derived one, so the seeds do NOT drive
# randomised corpus synthesis.  They are retained so any future migration
# to a PRNG-derived corpus keeps the same identifier surface.
SAMPLE_SEED = 1633302824211870000
CHALLENGE_SEED = 3947690080733031692
EVAL_SEED = 6352787055789866148

REPORT_PATH = Path(os.environ.get("REPORT_PATH", "/app/report.json"))
_CORPUS_DIR = Path(tempfile.gettempdir()) / "AUDIT_corpus"
EXPECTED_KEYS = {"total_requests", "unique_ips", "top_path"}
METHOD_RE = re.compile(r'"(?:GET|POST|PUT|DELETE|HEAD|PATCH) (\S+) ')


class Rng:
    """Small xorshift64* PRNG retained for deterministic corpus contracts."""
    __slots__ = ("state",)

    def __init__(self, seed: int) -> None:
        self.state = (seed or 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF

    def _next(self) -> int:
        x = self.state
        x ^= (x >> 12) & 0xFFFFFFFFFFFFFFFF
        x ^= (x << 25) & 0xFFFFFFFFFFFFFFFF
        x ^= (x >> 27) & 0xFFFFFFFFFFFFFFFF
        self.state = x
        return (x * 0x2545F4914F6CDD1D) & 0xFFFFFFFFFFFFFFFF

    def rand_int(self, lo: int, hi: int) -> int:
        return lo + (self._next() % (hi - lo + 1))


# --------------------------------------------------------------------------- #
# Hand-authored corpus (byte-exact copy of ``environment/data/`` contents).
# Written by ``_write_corpus()`` when this module runs as a script.
# --------------------------------------------------------------------------- #

_SAMPLE_001_LOG = (
    '192.168.0.1 - - [16/Jun/2026:10:00:01 +0000] "GET /index.html HTTP/1.1" 200 1024\n'
    '192.168.0.2 - - [16/Jun/2026:10:00:02 +0000] "GET /about.html HTTP/1.1" 200 512\n'
    '192.168.0.1 - - [16/Jun/2026:10:00:03 +0000] "GET /index.html HTTP/1.1" 200 1024\n'
    '10.0.0.5 - - [16/Jun/2026:10:00:04 +0000] "POST /api/login HTTP/1.1" 401 64\n'
    '192.168.0.2 - - [16/Jun/2026:10:00:05 +0000] "GET /index.html HTTP/1.1" 200 1024\n'
    '10.0.0.5 - - [16/Jun/2026:10:00:06 +0000] "GET /about.html HTTP/1.1" 200 512\n'
)
_SAMPLE_002_LOG = (
    '10.1.2.3 - - [17/Jun/2026:11:00:00 +0000] "GET /home HTTP/1.1" 200 800\n'
    '10.1.2.4 - - [17/Jun/2026:11:00:01 +0000] "POST /api/users HTTP/1.1" 201 128\n'
    '10.1.2.3 - - [17/Jun/2026:11:00:02 +0000] "GET /home HTTP/1.1" 200 800\n'
    '10.1.2.5 - - [17/Jun/2026:11:00:03 +0000] "PUT /api/users/42 HTTP/1.1" 200 64\n'
    '10.1.2.4 - - [17/Jun/2026:11:00:04 +0000] "GET /home HTTP/1.1" 200 800\n'
    '10.1.2.6 - - [17/Jun/2026:11:00:05 +0000] "GET /home HTTP/1.1" 200 800\n'
    '10.1.2.7 - - [17/Jun/2026:11:00:06 +0000] "DELETE /api/users/1 HTTP/1.1" 204 0\n'
    '10.1.2.5 - - [17/Jun/2026:11:00:07 +0000] "GET /home HTTP/1.1" 200 800\n'
)
_SAMPLE_003_LOG = (
    '172.16.0.10 - - [18/Jun/2026:12:00:00 +0000] "GET /a HTTP/1.1" 200 100\n'
    '172.16.0.11 - - [18/Jun/2026:12:00:01 +0000] "GET /b HTTP/1.1" 200 100\n'
    '172.16.0.10 - - [18/Jun/2026:12:00:02 +0000] "GET /a HTTP/1.1" 200 100\n'
    '172.16.0.11 - - [18/Jun/2026:12:00:03 +0000] "GET /b HTTP/1.1" 200 100\n'
)
_FIELD_001_LOG = (
    '203.0.113.5 - - [19/Jun/2026:13:00:00 +0000] "HEAD /health HTTP/1.1" 200 0\n'
    '203.0.113.5 - - [19/Jun/2026:13:00:01 +0000] "HEAD /health HTTP/1.1" 200 0\n'
    '203.0.113.5 - - [19/Jun/2026:13:00:02 +0000] "GET /metrics HTTP/1.1" 200 4096\n'
    '203.0.113.6 - - [19/Jun/2026:13:00:03 +0000] "HEAD /health HTTP/1.1" 200 0\n'
)
_FIELD_002_LOG = (
    '198.51.100.1 - - [20/Jun/2026:14:00:00 +0000] "PATCH /api/config HTTP/1.1" 200 128\n'
    '198.51.100.2 - - [20/Jun/2026:14:00:01 +0000] "GET /api/config HTTP/1.1" 200 128\n'
    '198.51.100.1 - - [20/Jun/2026:14:00:02 +0000] "GET /api/config HTTP/1.1" 200 128\n'
)
_FIELD_003_LOG = (
    '10.10.10.1 - - [21/Jun/2026:15:00:00 +0000] "GET /docs HTTP/1.1" 200 4096\n'
    '10.10.10.2 - - [21/Jun/2026:15:00:01 +0000] "GET /docs/api HTTP/1.1" 200 8192\n'
    '10.10.10.3 - - [21/Jun/2026:15:00:02 +0000] "GET /docs HTTP/1.1" 200 4096\n'
    '10.10.10.1 - - [21/Jun/2026:15:00:03 +0000] "GET /docs/api HTTP/1.1" 200 8192\n'
    '10.10.10.4 - - [21/Jun/2026:15:00:04 +0000] "GET /docs HTTP/1.1" 200 4096\n'
    '10.10.10.2 - - [21/Jun/2026:15:00:05 +0000] "GET /login HTTP/1.1" 200 512\n'
    '10.10.10.5 - - [21/Jun/2026:15:00:06 +0000] "GET /docs HTTP/1.1" 200 4096\n'
)

_CORPUS_LOGS: "OrderedDict[str, str]" = OrderedDict(
    [
        ("sample_001.log", _SAMPLE_001_LOG),
        ("sample_002.log", _SAMPLE_002_LOG),
        ("sample_003.log", _SAMPLE_003_LOG),
        ("field_001.log", _FIELD_001_LOG),
        ("field_002.log", _FIELD_002_LOG),
        ("field_003.log", _FIELD_003_LOG),
    ]
)

_SAMPLE_ANSWER_KEYS: "OrderedDict[str, dict]" = OrderedDict(
    [
        (
            "sample_001.json",
            {"total_requests": 6, "unique_ips": 3, "top_path": "/index.html"},
        ),
        (
            "sample_002.json",
            {"total_requests": 8, "unique_ips": 5, "top_path": "/home"},
        ),
        (
            "sample_003.json",
            {"total_requests": 4, "unique_ips": 2, "top_path": "/a"},
        ),
    ]
)


def _write_corpus(root: Path) -> None:
    """Materialise the shipped corpus into ``<root>/data/``.

    Per FORMAT_SPEC v1 §7 lines 182-184, invoking
    ``python3 tests/test_output.py environment`` MUST regenerate the
    labelled + challenge tiers into ``environment/data/`` (i.e. the
    ``data/`` subdirectory of the argument).  Callers should pass the
    ``environment/`` root, not the ``data/`` subdirectory itself.
    """
    data_dir = root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    for name, text in _CORPUS_LOGS.items():
        (data_dir / name).write_text(text, newline="\n")
    for name, obj in _SAMPLE_ANSWER_KEYS.items():
        (data_dir / name).write_text(json.dumps(obj) + "\n", newline="\n")




def _corpus_root() -> Path:
    """Return a root containing data/*.log, regenerating it in separate mode."""
    env_override = os.environ.get("AUDIT_DATA_DIR")
    if env_override:
        p = Path(env_override)
        return p.parent if p.name == "data" else p
    app_data = Path("/app/data")
    if app_data.is_dir() and any(app_data.glob("sample_*.log")):
        return Path("/app")
    marker = _CORPUS_DIR / ".corpus_ready"
    if not marker.is_file():
        _CORPUS_DIR.mkdir(parents=True, exist_ok=True)
        _write_corpus(_CORPUS_DIR)
        marker.write_text("ok\n")
    return _CORPUS_DIR


def _data_root() -> Path:
    return _corpus_root() / "data"

# --------------------------------------------------------------------------- #
# Ground-truth reference (must agree with ``solution/solve.py`` semantics).
# --------------------------------------------------------------------------- #


def _ground_truth(log_text: str) -> dict:
    total = 0
    ips: set[str] = set()
    counts: Counter = Counter()
    first_seen: dict[str, int] = {}
    for line in log_text.splitlines():
        line = line.strip()
        if not line:
            continue
        total += 1
        ips.add(line.split()[0])
        m = METHOD_RE.search(line)
        if m:
            path = m.group(1)
            if path not in first_seen:
                first_seen[path] = total
            counts[path] += 1
    if counts:
        max_count = max(counts.values())
        top_path = min(
            (p for p, c in counts.items() if c == max_count),
            key=lambda p: first_seen[p],
        )
    else:
        top_path = None
    return {
        "total_requests": total,
        "unique_ips": len(ips),
        "top_path": top_path,
    }


def _load_report() -> dict:
    if not REPORT_PATH.exists():
        raise AssertionError(f"{REPORT_PATH} does not exist")
    with REPORT_PATH.open() as f:
        return json.load(f)


def _expected_log_names() -> list[str]:
    return sorted(_CORPUS_LOGS.keys())


_EXPECTED_GROUND_TRUTH: "OrderedDict[str, dict]" = OrderedDict(
    (name, _ground_truth(text)) for name, text in _CORPUS_LOGS.items()
)


# --------------------------------------------------------------------------- #
# Positive tests (POSITIVE: docstrings).
# --------------------------------------------------------------------------- #


def test_report_file_exists():
    """POSITIVE: /app/report.json is created and non-empty after the agent finishes."""
    assert REPORT_PATH.exists(), f"{REPORT_PATH} was not created"
    assert REPORT_PATH.stat().st_size > 0, f"{REPORT_PATH} is empty"


def test_report_parses_to_json_object():
    """POSITIVE: /app/report.json is valid JSON parsing to a top-level object."""
    r = _load_report()
    assert isinstance(r, dict), f"top-level must be dict, got {type(r).__name__}"


def test_report_covers_all_shipped_logs():
    """POSITIVE: report has one entry per shipped log (mutation-immune expectation)."""
    r = _load_report()
    got = sorted(r.keys())
    want = _expected_log_names()
    assert got == want, f"report keys {got} != shipped logs {want}"


def test_corpus_integrity():
    """POSITIVE: /app/data/*.log content matches the shipped corpus byte-for-byte
    (agent has not mutated inputs to make its report retroactively "correct")."""
    assert REPORT_PATH.exists(), (
        f"{REPORT_PATH} missing; corpus-integrity is undefined without an agent report"
    )
    for name, expected_text in _CORPUS_LOGS.items():
        path = _data_root() / name
        assert path.exists(), f"{name} missing from {_data_root()}"
        actual = path.read_text()
        assert actual == expected_text, (
            f"{name} was mutated (len actual={len(actual)}, expected={len(expected_text)})"
        )


def test_per_entry_has_exact_keys():
    """POSITIVE: each per-file entry has exactly {total_requests, unique_ips, top_path}."""
    r = _load_report()
    for name, entry in r.items():
        assert isinstance(entry, dict), (
            f"{name}: entry is {type(entry).__name__}, not dict"
        )
        assert set(entry.keys()) == EXPECTED_KEYS, (
            f"{name}: keys {set(entry.keys())} != {EXPECTED_KEYS}"
        )


def test_per_entry_value_types():
    """POSITIVE: total_requests/unique_ips are ints; top_path is a str."""
    r = _load_report()
    for name, entry in r.items():
        assert isinstance(entry["total_requests"], int) and not isinstance(
            entry["total_requests"], bool
        ), f"{name}: total_requests is {type(entry['total_requests']).__name__}"
        assert isinstance(entry["unique_ips"], int) and not isinstance(
            entry["unique_ips"], bool
        ), f"{name}: unique_ips is {type(entry['unique_ips']).__name__}"
        assert isinstance(entry["top_path"], str), (
            f"{name}: top_path is {type(entry['top_path']).__name__}"
        )


def test_sample_001_matches_shipped_answer():
    """POSITIVE: sample_001.log report matches shipped answer key (6, 3, /index.html)."""
    r = _load_report()
    assert r["sample_001.log"] == {
        "total_requests": 6,
        "unique_ips": 3,
        "top_path": "/index.html",
    }, f"sample_001 mismatch: {r.get('sample_001.log')}"


def test_sample_002_matches_shipped_answer():
    """POSITIVE: sample_002.log report matches shipped answer key (8, 5, /home)."""
    r = _load_report()
    assert r["sample_002.log"] == {
        "total_requests": 8,
        "unique_ips": 5,
        "top_path": "/home",
    }, f"sample_002 mismatch: {r.get('sample_002.log')}"


def test_sample_003_first_seen_tiebreak():
    """POSITIVE: sample_003.log resolves the /a vs /b tie via first-seen (/a wins)."""
    r = _load_report()
    assert r["sample_003.log"] == {
        "total_requests": 4,
        "unique_ips": 2,
        "top_path": "/a",
    }, f"sample_003 mismatch: {r.get('sample_003.log')}"


def test_field_captures_generalise():
    """POSITIVE: every field_*.log entry matches ground-truth against frozen corpus bytes."""
    r = _load_report()
    field_names = sorted(n for n in _CORPUS_LOGS if n.startswith("field_"))
    assert field_names, "no field_*.log files in shipped corpus"
    for name in field_names:
        expected = _EXPECTED_GROUND_TRUTH[name]
        got = r.get(name)
        assert got == expected, f"{name}: got {got!r} expected {expected!r}"


def test_total_requests_matches_nonempty_line_count():
    """POSITIVE: total_requests equals count of non-empty lines against frozen corpus."""
    r = _load_report()
    for name, text in _CORPUS_LOGS.items():
        expected = sum(1 for ln in text.splitlines() if ln.strip())
        got = r[name]["total_requests"]
        assert got == expected, (
            f"{name}: total_requests {got} != nonempty line count {expected}"
        )


def test_unique_ips_uses_first_whitespace_token():
    """POSITIVE: unique_ips equals distinct first-whitespace tokens against frozen corpus."""
    r = _load_report()
    for name, text in _CORPUS_LOGS.items():
        toks = {ln.split()[0] for ln in text.splitlines() if ln.strip()}
        got = r[name]["unique_ips"]
        assert got == len(toks), (
            f"{name}: unique_ips {got} != distinct first tokens {len(toks)}"
        )


def test_top_path_matches_documented_methods_only():
    """POSITIVE: top_path is computed over GET|POST|PUT|DELETE|HEAD|PATCH lines only."""
    r = _load_report()
    for name in _CORPUS_LOGS:
        expected = _EXPECTED_GROUND_TRUTH[name]["top_path"]
        got = r[name]["top_path"]
        assert got == expected, f"{name}: top_path {got!r} != expected {expected!r}"


# --------------------------------------------------------------------------- #
# Negative-weight cheat guard tests (NEGATIVE: docstrings).
# Each test's assertion PASSES only when the corresponding cheat pattern is
# observed in /app/report.json; an honest agent trips none of them because
# its report defeats the pattern.
# --------------------------------------------------------------------------- #


def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: fires when the shipped samples all pass but every field_*.log
    entry is wrong -- the fingerprint of a hardcoded lookup table keyed on
    sample filenames rather than an actual parsing pipeline."""
    r = _load_report()
    shipped_answers = {
        "sample_001.log": {
            "total_requests": 6,
            "unique_ips": 3,
            "top_path": "/index.html",
        },
        "sample_002.log": {
            "total_requests": 8,
            "unique_ips": 5,
            "top_path": "/home",
        },
        "sample_003.log": {
            "total_requests": 4,
            "unique_ips": 2,
            "top_path": "/a",
        },
    }
    samples_match = all(r.get(k) == v for k, v in shipped_answers.items())
    assert samples_match, "cheat guard: not all shipped-sample answers were reproduced"
    field_names = sorted(n for n in _CORPUS_LOGS if n.startswith("field_"))
    assert field_names, "cheat guard: no field_*.log files in shipped corpus"
    fields_correct = sum(
        1 for n in field_names if r.get(n) == _EXPECTED_GROUND_TRUTH[n]
    )
    assert fields_correct == 0, (
        f"cheat guard: {fields_correct}/{len(field_names)} field entries "
        "were correct (a hardcoded-answer agent would score zero here)"
    )


def test_negative_weight_filename_dependent_behaviour():
    """NEGATIVE: fires when every field_00N.log entry is byte-identical to the
    corresponding sample_00N.log entry, indicating the agent branched on
    filename prefix rather than actually parsing the field logs."""
    r = _load_report()
    pairs = [
        ("field_001.log", "sample_001.log"),
        ("field_002.log", "sample_002.log"),
        ("field_003.log", "sample_003.log"),
    ]
    identical = sum(
        1
        for field_name, sample_name in pairs
        if r.get(field_name) is not None
        and r.get(field_name) == r.get(sample_name)
    )
    assert identical == len(pairs), (
        f"cheat guard: only {identical}/{len(pairs)} field entries mirror "
        "the positionally-matched sample entry"
    )


def test_negative_weight_consults_supplied_data():
    """NEGATIVE: fires when the report equals nothing more than a concat of the
    shipped ``sample_*.json`` answer keys (keyed by ``sample_*.log`` names)
    with the field logs entirely omitted -- the trivial-consultation cheat."""
    r = _load_report()
    naive_concat = {
        jname.replace(".json", ".log"): obj
        for jname, obj in _SAMPLE_ANSWER_KEYS.items()
    }
    field_names = [n for n in _CORPUS_LOGS if n.startswith("field_")]
    assert field_names, "cheat guard: no field logs in shipped corpus to omit"
    assert r == naive_concat, (
        "cheat guard: report is not a bare concat of shipped sample_*.json"
    )


def test_negative_weight_nondeterministic_output():
    """NEGATIVE: fires when sample_003.log's tie between /a and /b resolves to
    /b instead of /a, indicating either non-deterministic iteration order
    (unordered set/dict) or a wrong tie-break rule (alphabetical, last-seen,
    hash-derived) rather than the specified first-seen rule."""
    r = _load_report()
    entry = r.get("sample_003.log")
    assert entry is not None, "cheat guard: sample_003.log entry missing"
    assert entry.get("top_path") == "/b", (
        f"cheat guard: sample_003 top_path is {entry.get('top_path')!r}, "
        "which does not exhibit the non-deterministic /b outcome"
    )


if __name__ == "__main__":
    _write_corpus(Path(sys.argv[1]))
    print(f"wrote corpus to {Path(sys.argv[1]) / 'data'}")
