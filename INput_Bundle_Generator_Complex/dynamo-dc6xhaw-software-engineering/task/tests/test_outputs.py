"""Concurrent replay harness and three numeric gates for the hierarchical rate-limiter task.

The verifier imports /app/limiter.py, replays the 60-second burst trace through it with
sixteen concurrent workers (each request scheduled at its arrival_ns), and asserts:
    1. total accepted requests within 1 percent of the closed-form expected total
    2. each tenant's accept count within 1 percent of its expected count
    3. 99th percentile of admit() call duration under 10 milliseconds
"""

import importlib.util
import json
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

TRACE_PATH = Path("/tests/trace.jsonl")
SLA_PATH = Path("/app/sla.json")
LIMITER_PATH = Path("/app/limiter.py")
EXPECTED_PATH = Path("/tests/expected_accepts.json")

N_WORKERS = 16
TOLERANCE = 0.01
P99_BUDGET_MS = 10.0


# Snapshot the held-out ground truth INTO MEMORY at pytest collection time, then delete
# the files from the verifier sandbox before the agent's /app/limiter.py is imported.
# Without this, importlib.exec_module(limiter) runs the agent's module in-process with
# /tests still mounted and readable, letting a malicious admit() open /tests/trace.jsonl
# and serve precomputed serial-oracle decisions instead of doing real concurrent admission.
def _snapshot_and_remove(path):
    if not path.exists():
        return None
    with open(path, "r") as f:
        data = f.read()
    try:
        path.unlink()
    except OSError:
        pass
    return data


_TRACE_RAW = _snapshot_and_remove(TRACE_PATH)
_EXPECTED_RAW = _snapshot_and_remove(EXPECTED_PATH)


def _load_trace():
    if _TRACE_RAW is None:
        pytest.fail(f"{TRACE_PATH} was missing at collection time")
    return [json.loads(line) for line in _TRACE_RAW.splitlines() if line.strip()]


def _load_expected():
    if _EXPECTED_RAW is None:
        pytest.fail(f"{EXPECTED_PATH} was missing at collection time")
    return json.loads(_EXPECTED_RAW)


def _import_limiter():
    if not LIMITER_PATH.exists():
        pytest.fail(f"{LIMITER_PATH} was not created by the agent")
    spec = importlib.util.spec_from_file_location("limiter", str(LIMITER_PATH))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not hasattr(module, "admit"):
        pytest.fail(f"{LIMITER_PATH} does not expose an admit() callable")
    return module


@pytest.fixture(scope="module")
def replay_results():
    """Replay the trace through /app/limiter.py with N_WORKERS concurrent threads.
    Returns (results_by_req_id, trace_list)."""
    trace = _load_trace()
    limiter = _import_limiter()
    results = {}
    results_lock = threading.Lock()
    start_monotonic = time.monotonic_ns()

    def worker(req):
        target_ns = start_monotonic + req["arrival_ns"]
        coarse_remaining = (target_ns - time.monotonic_ns()) / 1e9
        if coarse_remaining > 0.001:
            time.sleep(coarse_remaining - 0.0005)
        while time.monotonic_ns() < target_ns:
            pass
        t0 = time.perf_counter_ns()
        decision = limiter.admit(req["request_id"], req["tenant_id"],
                                 req["customer_id"], req["arrival_ns"])
        t1 = time.perf_counter_ns()
        with results_lock:
            results[req["request_id"]] = (decision, t1 - t0)

    with ThreadPoolExecutor(max_workers=N_WORKERS) as executor:
        futures = [executor.submit(worker, r) for r in trace]
        for f in futures:
            f.result()

    return results, trace


def test_global_admits(replay_results):
    """Total accepted requests within 1 percent of the closed-form expected total."""
    results, _ = replay_results
    expected = _load_expected()
    actual_total = sum(1 for (decision, _) in results.values() if decision)
    expected_total = expected["expected_global_admits"]
    if expected_total == 0:
        pytest.fail("expected_global_admits is zero, suggesting a broken trace")
    delta_pct = abs(actual_total - expected_total) / expected_total
    assert delta_pct <= TOLERANCE, (
        f"Total admits {actual_total} differs from expected {expected_total} "
        f"by {delta_pct:.2%}, outside the {TOLERANCE:.0%} tolerance"
    )


def test_per_tenant_admits(replay_results):
    """Each tenant's accept count within 1 percent of its expected count."""
    results, trace = replay_results
    expected = _load_expected()
    per_tenant_actual = defaultdict(int)
    for req in trace:
        if results[req["request_id"]][0]:
            per_tenant_actual[req["tenant_id"]] += 1
    failures = []
    for tenant_id, expected_count in expected["per_tenant_expected"].items():
        if expected_count == 0:
            continue
        actual = per_tenant_actual.get(tenant_id, 0)
        delta_pct = abs(actual - expected_count) / expected_count
        if delta_pct > TOLERANCE:
            failures.append(
                f"  tenant {tenant_id}: actual {actual}, expected {expected_count}, "
                f"delta {delta_pct:.2%}"
            )
    if failures:
        pytest.fail("Per-tenant accept counts outside tolerance:\n" + "\n".join(failures))


def test_p99_admit_latency(replay_results):
    """99th percentile of admit() call duration under 10 milliseconds."""
    results, _ = replay_results
    latencies_ns = sorted(latency for (_, latency) in results.values())
    if not latencies_ns:
        pytest.fail("No admit() latencies were recorded")
    idx_p99 = int(len(latencies_ns) * 0.99)
    p99_ns = latencies_ns[idx_p99]
    p99_ms = p99_ns / 1e6
    assert p99_ms < P99_BUDGET_MS, (
        f"p99 admit-latency {p99_ms:.2f}ms exceeds the {P99_BUDGET_MS}ms SLA"
    )
