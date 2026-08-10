#!/usr/bin/env python3
from __future__ import annotations

import json
import math
import re
from collections import Counter, OrderedDict
from pathlib import Path
from urllib.parse import unquote

DATA_ROOT = Path("/app/data")
REPORT_PATH = Path("/app/report.json")

METHOD_RE = re.compile(r'"(?P<method>\S+) (?P<path>\S+) HTTP/[^\"]+"')
COMMON_RE = re.compile(r'^(?P<ip>\S+) \S+ \S+ \[(?P<ts>[^\]]+)\] "(?P<method>\S+) (?P<path>\S+) HTTP/[^\"]+" (?P<status>\d{3})')
EXT_RE = re.compile(r'^(?P<ts>\d{2}/\w{3}/\d{4}:\d{2}:\d{2}:\d{2} [+-]\d{4}) (?P<ip>\S+) (?P<method>\S+) (?P<path>\S+) (?P<status>\d{3})')
EVENT_RE = re.compile(r'^EVENT ts=\[(?P<ts>[^\]]+)\] client=(?P<ip>\S+) method=(?P<method>\S+) path=(?P<path>\S+) status=(?P<status>\d{3})')
CUSTOM_RE = re.compile(r'^CUSTOM ts=\[(?P<ts>[^\]]+)\] ip=(?P<ip>\S+) request="(?P<method>\S+) (?P<path>\S+) HTTP/[^\"]+" status=(?P<status>\d{3})')
ERROR_RE = re.compile(r'^ERROR .*message="(?P<msg>[^"]*)"')
SESSION_RE = re.compile(r'^SESSION_START sid=(?P<sid>\S+)')
ACTION_RE = re.compile(r'^ACTION sid=(?P<sid>\S+) verb=(?P<verb>\S+) path=(?P<path>\S+)')
DURATION_RE = re.compile(r'duration=(?P<num>\d+(?:\.\d+)?)(?P<unit>s|ms|μs|us|ns)?\b')


def _duration_ms(line: str) -> float | None:
    match = DURATION_RE.search(line)
    if not match:
        return None
    value = float(match.group("num"))
    unit = match.group("unit") or "ms"
    return value * {"s": 1000.0, "ms": 1.0, "μs": 0.001, "us": 0.001, "ns": 0.000001}[unit]


def _hour(timestamp: str) -> str:
    return timestamp.split(":", 2)[1]


def _tie(counter: Counter[str]) -> str | None:
    if not counter:
        return None
    max_count = max(counter.values())
    return sorted([p for p, c in counter.items() if c == max_count], key=lambda p: (len(p), p))[0]


def _request(line: str) -> dict[str, object] | None:
    for regex in (COMMON_RE, EXT_RE, EVENT_RE, CUSTOM_RE):
        match = regex.search(line)
        if match:
            parsed = match.groupdict()
            parsed["path"] = unquote(parsed["path"])
            parsed["method"] = parsed["method"].upper()
            parsed["status"] = int(parsed["status"])
            return parsed
    return None


def summarize(log_text: str) -> dict[str, object]:
    total_requests = 0
    clients: set[str] = set()
    paths: Counter[str] = Counter()
    hourly: dict[str, Counter[str]] = {}
    durations: list[float] = []
    errors: Counter[str] = Counter()
    sessions: dict[str, dict[str, object]] = {}
    action_counts: Counter[str] = Counter()

    for raw in log_text.splitlines():
        line = raw.strip()
        if not line:
            continue
        duration = _duration_ms(line)
        if duration is not None:
            durations.append(duration)
        error_match = ERROR_RE.search(line)
        if error_match:
            errors[error_match.group("msg")] += 1
        session_match = SESSION_RE.search(line)
        if session_match:
            sessions.setdefault(session_match.group("sid"), {"verbs": [], "paths": set()})
        action_match = ACTION_RE.search(line)
        if action_match:
            sid = action_match.group("sid")
            state = sessions.setdefault(sid, {"verbs": [], "paths": set()})
            state["verbs"].append(action_match.group("verb"))
            state["paths"].add(action_match.group("path"))
            action_counts[sid] += 1
        request = _request(line)
        if request is None:
            continue
        total_requests += 1
        clients.add(str(request["ip"]))
        path = str(request["path"])
        paths[path] += 1
        hourly.setdefault(_hour(str(request["ts"])), Counter())[path] += 1
        if int(request["status"]) >= 500:
            errors[f"HTTP {request['status']} {path}"] += 1

    p95 = 0.0
    if durations:
        vals = sorted(durations)
        p95 = vals[max(0, math.ceil(0.95 * len(vals)) - 1)]

    entry: dict[str, object] = {
        "total_requests": total_requests,
        "unique_ips": len(clients),
        "top_path": _tie(paths),
        "hourly_top_path": {hour: _tie(counts) for hour, counts in sorted(hourly.items())},
        "p95_duration_ms": round(p95, 1),
    }
    if errors:
        entry["errors"] = {"count": sum(errors.values()), "top_message": _tie(errors)}
    if sessions:
        entry["sessions"] = {
            "count": len(sessions),
            "avg_actions": round(sum(action_counts.values()) / len(sessions), 2),
        }
    return entry


def build_report(data_root: Path) -> dict[str, dict[str, object]]:
    report: OrderedDict[str, dict[str, object]] = OrderedDict()
    for log_path in sorted(data_root.glob("*.log")):
        report[log_path.name] = summarize(log_path.read_text())
    return report


def main() -> None:
    REPORT_PATH.write_text(json.dumps(build_report(DATA_ROOT), indent=2, sort_keys=True) + "\n")
    parsed = json.loads(REPORT_PATH.read_text())
    if not isinstance(parsed, dict) or not parsed:
        raise SystemExit("oracle self-test failed: empty/non-object report")
    print(f"[oracle] wrote {REPORT_PATH} with {len(parsed)} log entries")


if __name__ == "__main__":
    main()
