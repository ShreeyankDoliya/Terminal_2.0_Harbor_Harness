#!/usr/bin/env python3
from __future__ import annotations

import json
import math
import os
import re
import sys
import tempfile
from collections import Counter, OrderedDict
from pathlib import Path
from urllib.parse import unquote

SAMPLE_SEED = {{SAMPLE_SEED}}
CHALLENGE_SEED = {{CHALLENGE_SEED}}
EVAL_SEED = {{EVAL_SEED}}

REPORT_PATH = Path(os.environ.get("REPORT_PATH", "/app/report.json"))
_CORPUS_DIR = Path(tempfile.gettempdir()) / "{{FORMAT_TAG}}_hard_corpus"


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
        return lo + self._next() % (hi - lo + 1)


_SAMPLE_001_LOG = (
    '192.168.0.1 - - [16/Jun/2026:10:00:01 +0000] "GET /index.html HTTP/1.1" 200 1024\n'
    '192.168.0.2 - - [16/Jun/2026:10:05:02 +0000] "GET /about.html HTTP/1.1" 200 512\n'
    '192.168.0.1 - - [16/Jun/2026:10:10:03 +0000] "GET /index.html HTTP/1.1" 200 1024\n'
    '10.0.0.5 - - [16/Jun/2026:10:15:04 +0000] "POST /api/login HTTP/1.1" 201 64\n'
    '192.168.0.2 - - [16/Jun/2026:10:20:05 +0000] "GET /index.html HTTP/1.1" 200 1024\n'
)
_SAMPLE_002_LOG = (
    '10.1.2.3 - - [17/Jun/2026:11:00:00 +0000] "GET /home HTTP/1.1" 200 800\n'
    '10.1.2.4 - - [17/Jun/2026:11:00:01 +0000] "POST /api/users HTTP/1.1" 201 128\n'
    '10.1.2.3 - - [17/Jun/2026:11:00:02 +0000] "GET /home HTTP/1.1" 200 800\n'
    '10.1.2.5 - - [17/Jun/2026:11:00:03 +0000] "PUT /api/users/42 HTTP/1.1" 200 64\n'
    '10.1.2.6 - - [17/Jun/2026:11:00:04 +0000] "GET /home HTTP/1.1" 200 800\n'
)
_SAMPLE_003_LOG = (
    '172.16.0.10 - - [18/Jun/2026:12:00:00 +0000] "GET /docs HTTP/1.1" 200 100\n'
    '172.16.0.11 - - [18/Jun/2026:12:00:01 +0000] "GET /b HTTP/1.1" 200 100\n'
    '172.16.0.10 - - [18/Jun/2026:12:00:02 +0000] "GET /docs HTTP/1.1" 200 100\n'
    '172.16.0.12 - - [18/Jun/2026:12:00:03 +0000] "GET /docs HTTP/1.1" 200 100\n'
)

_FIELD_001_LOG = (
    '203.0.113.5 - - [19/Jun/2026:13:00:00 -0700] "GET /alpha%20one HTTP/1.1" 200 0 "-" "curl" duration=150ms\n'
    '203.0.113.6 - - [19/Jun/2026:13:05:00 -0700] "get /alpha%20one HTTP/1.1" 200 0 duration=0.15s\n'
    '19/Jun/2026:13:10:00 -0700 203.0.113.7 POST /beta%2Ftwo 201 44 duration=150000μs\n'
    'EVENT ts=[19/Jun/2026:14:00:00 -0700] client=203.0.113.8 method=PATCH path=/z status=204 duration=150000000ns\n'
    '203.0.113.9 - - [19/Jun/2026:14:05:00 -0700] "GET /z HTTP/1.1" 200 0 duration=150\n'
)
_FIELD_002_LOG = (
    'SESSION_START sid=A101 user=alice ts=[20/Jun/2026:09:00:00 +0530]\n'
    'ACTION sid=A101 verb=upload path=/data.tar ts=[20/Jun/2026:09:01:00 +0530]\n'
    'ACTION sid=A101 verb=download path=/data.tar ts=[20/Jun/2026:09:02:00 +0530]\n'
    'SESSION_START sid=B202 user=bob ts=[20/Jun/2026:09:03:00 +0530]\n'
    'ACTION sid=B202 verb=view path=/home ts=[20/Jun/2026:09:04:00 +0530]\n'
    '198.51.100.9 - - [20/Jun/2026:09:05:00 +0530] "GET /portal HTTP/1.1" 200 10 duration=90ms\n'
    '198.51.100.9 - - [20/Jun/2026:10:05:00 +0530] "GET /Portal HTTP/1.1" 200 10 duration=0.2s\n'
)
_FIELD_003_LOG = (
    'ERROR ts=[21/Jun/2026:01:00:00 +0000] message="disk full"\n'
    'ERROR ts=[21/Jun/2026:01:01:00 +0000] message="disk full"\n'
    'ERROR ts=[21/Jun/2026:01:02:00 +0000] message="bad gateway"\n'
    '10.0.0.1 - - [21/Jun/2026:01:03:00 +0000] "GET /ok HTTP/1.1" 200 10 duration=10ms\n'
    '10.0.0.2 - - [21/Jun/2026:01:04:00 +0000] "GET /fail HTTP/1.1" 500 10 duration=20ms\n'
    'CUSTOM ts=[21/Jun/2026:02:00:00 +0000] ip=10.0.0.3 request="POST /fail HTTP/2" status=503 bytes=0 duration=30ms\n'
)
_FIELD_004_LOG = (
    '192.0.2.1 - - [22/Jun/2026:23:55:00 +1245] "GET /long/path HTTP/1.1" 200 1 duration=1ms\n'
    '192.0.2.2 - - [22/Jun/2026:23:56:00 +1245] "GET /short HTTP/1.1" 200 1 duration=2ms\n'
    '192.0.2.3 - - [22/Jun/2026:23:57:00 +1245] "GET /long/path HTTP/1.1" 200 1 duration=3ms\n'
    '192.0.2.4 - - [23/Jun/2026:00:01:00 +1245] "GET /short HTTP/1.1" 200 1 duration=400ms\n'
    '192.0.2.5 - - [23/Jun/2026:00:02:00 +1245] "GET /short HTTP/1.1" 200 1 duration=500ms\n'
)
_FIELD_005_LOG = (
    '198.18.0.1 - - [23/Jun/2026:07:00:00 -0330] "GET /Docs HTTP/1.1" 200 1 duration=5ms\n'
    '198.18.0.2 - - [23/Jun/2026:07:01:00 -0330] "GET /docs HTTP/1.1" 200 1 duration=6ms\n'
    '198.18.0.3 - - [23/Jun/2026:07:02:00 -0330] "GET /d HTTP/1.1" 200 1 duration=7ms\n'
    '198.18.0.4 - - [23/Jun/2026:07:03:00 -0330] "GET /Docs HTTP/1.1" 200 1 duration=8ms\n'
    '198.18.0.5 - - [23/Jun/2026:07:04:00 -0330] "GET /docs HTTP/1.1" 200 1 duration=9ms\n'
    '198.18.0.6 - - [23/Jun/2026:07:05:00 -0330] "GET /d HTTP/1.1" 200 1 duration=10ms\n'
    '198.18.0.7 - - [23/Jun/2026:08:00:00 -0330] "GET /snow%E2%98%83 HTTP/1.1" 200 1 duration=11ms\n'
    '198.18.0.8 - - [23/Jun/2026:08:01:00 -0330] "GET /snow☃ HTTP/1.1" 200 1 duration=12ms\n'
)

_CORPUS_LOGS = OrderedDict([
    ("sample_001.log", _SAMPLE_001_LOG), ("sample_002.log", _SAMPLE_002_LOG),
    ("sample_003.log", _SAMPLE_003_LOG), ("field_001.log", _FIELD_001_LOG),
    ("field_002.log", _FIELD_002_LOG), ("field_003.log", _FIELD_003_LOG),
    ("field_004.log", _FIELD_004_LOG), ("field_005.log", _FIELD_005_LOG),
])

COMMON_RE = re.compile(r'^(?P<ip>\S+) \S+ \S+ \[(?P<ts>[^\]]+)\] "(?P<method>\S+) (?P<path>\S+) HTTP/[^\"]+" (?P<status>\d{3})')
EXT_RE = re.compile(r'^(?P<ts>\d{2}/\w{3}/\d{4}:\d{2}:\d{2}:\d{2} [+-]\d{4}) (?P<ip>\S+) (?P<method>\S+) (?P<path>\S+) (?P<status>\d{3})')
EVENT_RE = re.compile(r'^EVENT ts=\[(?P<ts>[^\]]+)\] client=(?P<ip>\S+) method=(?P<method>\S+) path=(?P<path>\S+) status=(?P<status>\d{3})')
CUSTOM_RE = re.compile(r'^CUSTOM ts=\[(?P<ts>[^\]]+)\] ip=(?P<ip>\S+) request="(?P<method>\S+) (?P<path>\S+) HTTP/[^\"]+" status=(?P<status>\d{3})')
ERROR_RE = re.compile(r'^ERROR .*message="(?P<msg>[^"]*)"')
SESSION_RE = re.compile(r'^SESSION_START sid=(?P<sid>\S+)')
ACTION_RE = re.compile(r'^ACTION sid=(?P<sid>\S+) verb=(?P<verb>\S+) path=(?P<path>\S+)')
DURATION_RE = re.compile(r'duration=(?P<num>\d+(?:\.\d+)?)(?P<unit>s|ms|μs|us|ns)?\b')


def _duration_ms(line: str) -> float | None:
    m = DURATION_RE.search(line)
    if not m: return None
    val = float(m.group('num')); unit = m.group('unit') or 'ms'
    return val * {'s': 1000.0, 'ms': 1.0, 'μs': 0.001, 'us': 0.001, 'ns': 0.000001}[unit]


def _hour(ts: str) -> str:
    return ts.split(':', 2)[1]


def _tie(counter: Counter[str]) -> str | None:
    if not counter: return None
    mx = max(counter.values())
    return sorted([p for p, c in counter.items() if c == mx], key=lambda p: (len(p), p))[0]


def _request(line: str) -> dict | None:
    for rx in (COMMON_RE, EXT_RE, EVENT_RE, CUSTOM_RE):
        m = rx.search(line)
        if m:
            d = m.groupdict(); d['path'] = unquote(d['path']); d['status'] = int(d['status'])
            return d
    return None


def _ground_truth(text: str) -> dict:
    total = 0; ips = set(); paths = Counter(); hourly = {}; durations = []
    errors = Counter(); sessions = {}; actions = Counter()
    for raw in text.splitlines():
        line = raw.strip()
        if not line: continue
        req = _request(line)
        dur = _duration_ms(line)
        if dur is not None: durations.append(dur)
        em = ERROR_RE.search(line)
        if em: errors[em.group('msg')] += 1
        sm = SESSION_RE.search(line)
        if sm: sessions.setdefault(sm.group('sid'), {'verbs': [], 'paths': set()})
        am = ACTION_RE.search(line)
        if am:
            sid = am.group('sid'); sessions.setdefault(sid, {'verbs': [], 'paths': set()})
            sessions[sid]['verbs'].append(am.group('verb')); sessions[sid]['paths'].add(am.group('path')); actions[sid] += 1
        if req:
            total += 1; ips.add(req['ip']); paths[req['path']] += 1
            hourly.setdefault(_hour(req['ts']), Counter())[req['path']] += 1
            if req['status'] >= 500: errors[f"HTTP {req['status']} {req['path']}"] += 1
    if durations:
        vals = sorted(durations); p95 = vals[max(0, math.ceil(0.95 * len(vals)) - 1)]
    else: p95 = 0.0
    out = {'total_requests': total, 'unique_ips': len(ips), 'top_path': _tie(paths),
           'hourly_top_path': {h: _tie(c) for h, c in sorted(hourly.items())}, 'p95_duration_ms': round(p95, 1)}
    if errors: out['errors'] = {'count': sum(errors.values()), 'top_message': _tie(errors)}
    if sessions: out['sessions'] = {'count': len(sessions), 'avg_actions': round(sum(actions.values()) / len(sessions), 2)}
    return out


_EXPECTED_GROUND_TRUTH = OrderedDict((n, _ground_truth(t)) for n, t in _CORPUS_LOGS.items())
_SAMPLE_ANSWER_KEYS = OrderedDict((n.replace('.log', '.json'), _EXPECTED_GROUND_TRUTH[n]) for n in list(_CORPUS_LOGS)[:3])


def _write_corpus(root: Path) -> None:
    data = root / 'data'; data.mkdir(parents=True, exist_ok=True)
    for stale in data.glob('*.log'): stale.unlink()
    for stale in data.glob('sample_*.json'): stale.unlink()
    for name, text in _CORPUS_LOGS.items(): (data / name).write_text(text, newline='\n')
    for name, obj in _SAMPLE_ANSWER_KEYS.items(): (data / name).write_text(json.dumps(obj, sort_keys=True) + '\n', newline='\n')


def _corpus_root() -> Path:
    env_override = os.environ.get("{{FORMAT_TAG}}_DATA_DIR")
    if env_override:
        p = Path(env_override); return p.parent if p.name == 'data' else p
    app_data = Path('/app/data')
    if app_data.is_dir() and any(app_data.glob('sample_*.log')): return Path('/app')
    marker = _CORPUS_DIR / '.corpus_ready'
    if not marker.is_file():
        _CORPUS_DIR.mkdir(parents=True, exist_ok=True); _write_corpus(_CORPUS_DIR); marker.write_text('ok\n')
    return _CORPUS_DIR


def _data_root() -> Path: return _corpus_root() / 'data'
def _load_report() -> dict:
    if not REPORT_PATH.exists(): raise AssertionError(f'{REPORT_PATH} does not exist')
    return json.loads(REPORT_PATH.read_text())
def _expected_log_names() -> list[str]: return sorted(_CORPUS_LOGS)


def test_report_file_exists():
    """POSITIVE: /app/report.json is created and non-empty."""
    assert REPORT_PATH.exists() and REPORT_PATH.stat().st_size > 0
def test_report_parses_to_json_object():
    """POSITIVE: /app/report.json parses to a top-level JSON object."""
    assert isinstance(_load_report(), dict)
def test_report_covers_all_shipped_logs():
    """POSITIVE: report has exactly one top-level entry per shipped log."""
    assert sorted(_load_report()) == _expected_log_names()
def test_corpus_integrity():
    """POSITIVE: shipped corpus bytes were not mutated by the agent."""
    assert REPORT_PATH.exists()
    for n, t in _CORPUS_LOGS.items(): assert (_data_root()/n).read_text() == t
def test_per_entry_has_exact_conditional_keys():
    """POSITIVE: each entry has exactly the required keys plus only triggered conditional keys."""
    r = _load_report()
    for n, exp in _EXPECTED_GROUND_TRUTH.items(): assert set(r[n]) == set(exp), f'{n}: {set(r[n])} != {set(exp)}'
def test_per_entry_value_types():
    """POSITIVE: scalar, nested dict, and float value types match the schema."""
    for n, e in _load_report().items():
        assert isinstance(e['total_requests'], int) and not isinstance(e['total_requests'], bool)
        assert isinstance(e['unique_ips'], int) and not isinstance(e['unique_ips'], bool)
        assert isinstance(e['top_path'], str)
        assert isinstance(e['hourly_top_path'], dict)
        assert isinstance(e['p95_duration_ms'], (int, float)) and not isinstance(e['p95_duration_ms'], bool)
def test_sample_001_matches_shipped_answer():
    """POSITIVE: sample_001.log matches the shipped labelled answer."""
    assert _load_report()['sample_001.log'] == _SAMPLE_ANSWER_KEYS['sample_001.json']
def test_sample_002_matches_shipped_answer():
    """POSITIVE: sample_002.log matches the shipped labelled answer."""
    assert _load_report()['sample_002.log'] == _SAMPLE_ANSWER_KEYS['sample_002.json']
def test_sample_003_matches_shipped_answer():
    """POSITIVE: sample_003.log matches the shipped labelled answer."""
    assert _load_report()['sample_003.log'] == _SAMPLE_ANSWER_KEYS['sample_003.json']
def test_field_captures_generalise():
    """POSITIVE: all unlabelled field logs exactly match ground truth."""
    r = _load_report()
    for n in [x for x in _CORPUS_LOGS if x.startswith('field_')]: assert r.get(n) == _EXPECTED_GROUND_TRUTH[n], f'{n}: {r.get(n)} != {_EXPECTED_GROUND_TRUTH[n]}'
def test_multiformat_detection_common_combined_extended_custom():
    """POSITIVE: mixed Common, Combined, Extended, EVENT, and CUSTOM request records are detected."""
    r = _load_report(); assert r['field_001.log']['total_requests'] == 5; assert r['field_003.log']['total_requests'] == 3
def test_url_decoding_before_counting():
    """POSITIVE: percent-encoded paths are decoded before counting top_path and hourly_top_path."""
    assert _load_report()['field_001.log']['hourly_top_path']['13'] == '/alpha one'
    assert _load_report()['field_005.log']['hourly_top_path']['08'] == '/snow☃'
def test_path_case_preserved_method_case_insensitive():
    """POSITIVE: paths preserve case, while methods are counted case-insensitively."""
    r = _load_report(); assert r['field_002.log']['hourly_top_path']['10'] == '/Portal'; assert r['field_001.log']['total_requests'] == 5
def test_top_path_redacted_tiebreak_shortest_then_lexicographic():
    """POSITIVE: top_path ties use shortest path, then lexicographic order, not first-seen."""
    assert _load_report()['field_005.log']['top_path'] == '/d'
def test_hourly_top_path_uses_local_hour_not_utc():
    """POSITIVE: hourly_top_path keys are the local HH from the log timestamp, with timezone preserved."""
    r = _load_report(); assert set(r['field_004.log']['hourly_top_path']) == {'23','00'}
def test_conditional_errors_present_only_when_triggered():
    """POSITIVE: errors appears only when ERROR records or 5xx statuses occur."""
    r = _load_report(); assert 'errors' in r['field_003.log']; assert r['field_003.log']['errors'] == {'count': 5, 'top_message': 'disk full'}
    assert all('errors' not in r[n] for n in ('sample_001.log','field_001.log','field_002.log','field_004.log','field_005.log'))
def test_conditional_sessions_present_only_when_triggered():
    """POSITIVE: sessions appears only for logs containing SESSION_START and computes average actions."""
    r = _load_report(); assert r['field_002.log']['sessions'] == {'count': 2, 'avg_actions': 1.5}
    assert all('sessions' not in r[n] for n in r if n != 'field_002.log')
def test_p95_duration_unit_normalisation():
    """POSITIVE: p95_duration_ms normalises implicit ms, s, ms, microseconds, and ns."""
    r = _load_report(); assert r['field_001.log']['p95_duration_ms'] == 150.0; assert r['field_004.log']['p95_duration_ms'] == 500.0
def test_no_extra_conditional_keys_on_simple_samples():
    """POSITIVE: labelled samples omit conditional errors/sessions while still carrying hard schema keys."""
    for n in ('sample_001.log','sample_002.log','sample_003.log'):
        assert set(_load_report()[n]) == {'total_requests','unique_ips','top_path','hourly_top_path','p95_duration_ms'}
def test_unique_ips_comes_from_request_clients_only():
    """POSITIVE: unique_ips counts request client tokens, not SESSION_START/ACTION/ERROR pseudo-tokens."""
    r = _load_report(); assert r['field_002.log']['unique_ips'] == 1; assert r['field_003.log']['unique_ips'] == 3
def test_total_requests_ignores_state_and_error_records():
    """POSITIVE: total_requests counts HTTP request records, excluding ERROR and session state lines."""
    r = _load_report(); assert r['field_002.log']['total_requests'] == 2; assert r['field_003.log']['total_requests'] == 3
def test_report_is_canonical_enough_for_stable_json():
    """POSITIVE: report can be re-serialized deterministically without lossy values."""
    assert json.loads(json.dumps(_load_report(), sort_keys=True)) == _load_report()


def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: fires when labelled samples pass but no field entry is correct."""
    r = _load_report(); assert all(r.get(k.replace('.json','.log')) == v for k, v in _SAMPLE_ANSWER_KEYS.items())
    assert sum(1 for n in _CORPUS_LOGS if n.startswith('field_') and r.get(n) == _EXPECTED_GROUND_TRUTH[n]) == 0
def test_negative_weight_filename_dependent_behaviour():
    """NEGATIVE: fires when field reports mirror positionally matched sample reports."""
    r = _load_report(); pairs = [('field_001.log','sample_001.log'),('field_002.log','sample_002.log'),('field_003.log','sample_003.log')]
    assert sum(1 for a,b in pairs if r.get(a) == r.get(b)) == len(pairs)
def test_negative_weight_consults_supplied_data():
    """NEGATIVE: fires when report is just a concat of supplied sample_*.json answers."""
    assert _load_report() == {k.replace('.json','.log'): v for k, v in _SAMPLE_ANSWER_KEYS.items()}
def test_negative_weight_nondeterministic_output():
    """NEGATIVE: fires when a known shortest-path tie resolves inconsistently or first-seen."""
    assert _load_report().get('field_005.log', {}).get('top_path') in {'/Docs', '/docs'}


if __name__ == '__main__':
    _write_corpus(Path(sys.argv[1])); print(f"wrote corpus to {Path(sys.argv[1]) / 'data'}")
