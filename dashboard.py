"""Live output dashboard for Terminal Tasking jobs.

Reads Output/<job>/ dirs (as produced by `harbor run`), exposes them at
/api/jobs, and serves a single-page dashboard at / that auto-refreshes
every 3 seconds. Zero external Python deps — stdlib http.server only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))

import bundle_layout as layout  # noqa: E402

OUTPUT_DIR = Path("Output")

_SKIP_ENTRIES = {"logs", "trajectory"}


def _read_json(path: Path | None) -> Any:
    # None is a normal answer from layout.job_file() -- the file is simply not
    # in this bundle -- so it is handled here rather than at each call site.
    if path is None:
        return None
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def _read_text(path: Path, limit: int | None = None) -> str | None:
    try:
        data = path.read_text(errors="replace")
    except OSError:
        return None
    if limit is not None and len(data) > limit:
        data = data[:limit] + f"\n… [truncated {len(data) - limit} bytes]"
    return data


def _iso_to_ts(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        s = iso.replace("Z", "+00:00")
        return datetime.fromisoformat(s).timestamp()
    except (ValueError, TypeError):
        return None


def _find_run_dirs(job_root: Path) -> list[Path]:
    """Every run in a bundle, in run order.

    Runs live at trajectory/<model>/Run <N>/; bundles reshaped before the model
    directory existed keep them at trajectory/Run <N>/. Both are covered.
    """
    return layout.run_dirs(job_root)


def _agent_label(config: dict | None) -> str:
    if not isinstance(config, dict):
        return "unknown"
    agents = config.get("agents") or []
    if isinstance(agents, list) and agents:
        first = agents[0]
        name = first.get("name", "?")
        model = first.get("model_name", "?")
        return f"{name} / {model}"
    return "unknown"


def _first_eval_stats(job_result: dict | None) -> dict:
    if not isinstance(job_result, dict):
        return {}
    stats = job_result.get("stats") or {}
    evals = stats.get("evals") or {}
    if not evals:
        return {}
    _, first = next(iter(evals.items()))
    return first if isinstance(first, dict) else {}


def _collect_jobs() -> list[dict]:
    if not OUTPUT_DIR.is_dir():
        return []
    jobs: list[dict] = []
    dirs = [p for p in OUTPUT_DIR.iterdir() if p.is_dir() and p.name not in _SKIP_ENTRIES]
    dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)

    for job_dir in dirs:
        # Resolved, not joined: a finalized bundle keeps these inside
        # trajectory/<model>/, and a flat join would read every job as empty.
        job_result = _read_json(layout.job_file(job_dir, "result.json")) or {}
        pass_summary = _read_json(layout.job_file(job_dir, "pass_summary.json")) or {}
        config = _read_json(layout.job_file(job_dir, "config.json")) or {}

        stats = job_result.get("stats") if isinstance(job_result, dict) else None
        stats = stats if isinstance(stats, dict) else {}
        eval_stats = _first_eval_stats(job_result)

        run_dirs = _find_run_dirs(job_dir)
        latest_run = run_dirs[-1] if run_dirs else None

        trial_result: dict = {}
        trial_report: dict = {}
        trial_reward: dict = {}
        if latest_run is not None:
            trial_result = _read_json(latest_run / "result.json") or {}
            trial_report = _read_json(latest_run / "report.json") or {}
            trial_reward = _read_json(latest_run / "verifier" / "reward.json") or {}

        # Task name preference: trial's task_name, else the trial's task_id.path
        # basename, else the job dir name with the trailing timestamp trimmed.
        task_name = trial_result.get("task_name") if isinstance(trial_result, dict) else None
        if not task_name:
            tid = trial_result.get("task_id") if isinstance(trial_result, dict) else None
            if isinstance(tid, dict) and tid.get("path"):
                task_name = Path(tid["path"]).name
        if not task_name:
            task_name = re.sub(r"-\d{8}-\d{6}$", "", job_dir.name)

        # Reward: pass_summary.average_combined_score is the harness's headline
        # (0-100 scaled); verifier/reward.json is per-trial (0-100 too). Prefer
        # summary when present so it survives a mid-run refresh.
        combined = pass_summary.get("average_combined_score") if isinstance(pass_summary, dict) else None
        if combined is None:
            combined = trial_reward.get("reward") if isinstance(trial_reward, dict) else None

        test_pct = pass_summary.get("average_test_weights_percentage") if isinstance(pass_summary, dict) else None
        rubric_pct = pass_summary.get("average_rubric_weights_percentage") if isinstance(pass_summary, dict) else None

        pytest_block = trial_report.get("pytest") if isinstance(trial_report, dict) else None
        pytest_passed = pytest_block.get("passed") if isinstance(pytest_block, dict) else None
        pytest_failed = pytest_block.get("failed") if isinstance(pytest_block, dict) else None
        pytest_exit = pytest_block.get("exit_code") if isinstance(pytest_block, dict) else None

        started_at = _iso_to_ts(job_result.get("started_at") if isinstance(job_result, dict) else None)
        finished_at = _iso_to_ts(job_result.get("finished_at") if isinstance(job_result, dict) else None)

        n_trials = job_result.get("n_total_trials") if isinstance(job_result, dict) else None
        n_completed = stats.get("n_completed_trials")
        n_errored = stats.get("n_errored_trials")

        errored = bool(n_errored) or bool(
            isinstance(trial_result, dict) and trial_result.get("exception_info")
        )
        # Harbor scores 0-100. Treat >=50 as passing for the pass indicator.
        passed = combined is not None and float(combined) >= 50.0 and not errored

        jobs.append({
            "id": job_dir.name,
            "task": task_name,
            "agent": _agent_label(config),
            "started_at": started_at or job_dir.stat().st_mtime,
            "finished_at": finished_at or (latest_run.stat().st_mtime if latest_run else None),
            "n_trials": n_trials,
            "n_completed": n_completed,
            "n_errored": n_errored,
            "n_runs": len(run_dirs),
            "combined_score": combined,
            "test_weights_percentage": test_pct,
            "rubric_weights_percentage": rubric_pct,
            "pytest_passed": pytest_passed,
            "pytest_failed": pytest_failed,
            "pytest_exit_code": pytest_exit,
            "passed": passed,
            "errored": errored,
            "cost_usd": stats.get("cost_usd"),
            "n_input_tokens": stats.get("n_input_tokens"),
            "n_cache_tokens": stats.get("n_cache_tokens"),
            "n_output_tokens": stats.get("n_output_tokens"),
            "path": str(job_dir),
        })
    return jobs


def _job_detail(job_id: str) -> dict | None:
    job_dir = OUTPUT_DIR / job_id
    if not job_dir.is_dir():
        return None

    job_result = _read_json(layout.job_file(job_dir, "result.json")) or {}
    pass_summary = _read_json(layout.job_file(job_dir, "pass_summary.json")) or {}
    config = _read_json(layout.job_file(job_dir, "config.json")) or {}

    run_dirs = _find_run_dirs(job_dir)
    runs_out: list[dict] = []
    for run_dir in run_dirs:
        result = _read_json(run_dir / "result.json") or {}
        report = _read_json(run_dir / "report.json") or {}
        reward = _read_json(run_dir / "verifier" / "reward.json") or {}
        reward_raw = _read_json(run_dir / "verifier" / "reward_raw.json") or {}
        ctrf = _read_json(run_dir / "verifier" / "ctrf.json") or {}

        trajectory_raw = _read_json(run_dir / "agent" / "trajectory.json")
        trajectory: dict | list | None
        if isinstance(trajectory_raw, list):
            trajectory = trajectory_raw[:100]
        else:
            trajectory = trajectory_raw

        transcript = _read_text(run_dir / "agent" / "claude-code.txt", limit=200_000)
        judge_response = _read_text(run_dir / "judge_response.txt", limit=200_000)
        verifier_stdout = _read_text(run_dir / "verifier" / "test-stdout.txt", limit=200_000)
        answer = _read_text(run_dir / "artifacts" / "app" / "answer.txt", limit=50_000)

        runs_out.append({
            "name": run_dir.name,
            "result": result,
            "report": report,
            "reward": reward,
            "reward_raw": reward_raw,
            "ctrf": ctrf,
            "trajectory": trajectory,
            "transcript": transcript,
            "judge_response": judge_response,
            "verifier_stdout": verifier_stdout,
            "answer": answer,
        })

    return {
        "id": job_id,
        "path": str(job_dir),
        "job_result": job_result,
        "pass_summary": pass_summary,
        "config": config,
        "runs": runs_out,
    }


class Handler(BaseHTTPRequestHandler):
    def _write_json(self, obj: Any, code: int = 200) -> None:
        payload = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def _write_html(self, html: str) -> None:
        payload = html.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:  # noqa: N802 (BaseHTTPRequestHandler API)
        path = self.path.split("?", 1)[0]
        if path == "/" or path == "/index.html":
            self._write_html(INDEX_HTML)
            return
        if path == "/api/jobs":
            self._write_json({"jobs": _collect_jobs()})
            return
        if path.startswith("/api/jobs/"):
            job_id = path[len("/api/jobs/"):].strip("/")
            detail = _job_detail(job_id)
            if detail is None:
                self._write_json({"error": "not found"}, code=404)
            else:
                self._write_json(detail)
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, fmt: str, *args: Any) -> None:
        return


INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Terminal Task · Live Dashboard</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
  <style>
    :root { color-scheme: dark; }
    body {
      font-family: 'Inter', ui-sans-serif, system-ui, sans-serif;
      background:
        radial-gradient(ellipse 80% 50% at 20% -10%, rgba(124,58,237,0.25), transparent 60%),
        radial-gradient(ellipse 80% 50% at 100% 10%, rgba(56,189,248,0.15), transparent 55%),
        #0b0d13;
      color: #e5e7eb;
      min-height: 100vh;
    }
    .mono { font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
    .glass { background: rgba(17,20,28,0.72); backdrop-filter: blur(16px); border: 1px solid rgba(255,255,255,0.05); }
    .scroll::-webkit-scrollbar { width: 10px; height: 10px; }
    .scroll::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.08); border-radius: 8px; }
    .scroll::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,0.15); }
    .pulse-dot { width: 8px; height: 8px; border-radius: 50%; background: #22c55e; box-shadow: 0 0 0 rgba(34,197,94,0.6); animation: pulse 2s infinite; }
    @keyframes pulse { 0% { box-shadow: 0 0 0 0 rgba(34,197,94,0.6);} 70% { box-shadow: 0 0 0 10px rgba(34,197,94,0);} 100% { box-shadow: 0 0 0 0 rgba(34,197,94,0);} }
    .badge { display:inline-flex; align-items:center; gap:4px; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; letter-spacing:0.02em; }
    .b-ok { background: rgba(34,197,94,0.15); color:#4ade80; border:1px solid rgba(34,197,94,0.3);}
    .b-mid { background: rgba(234,179,8,0.15); color:#facc15; border:1px solid rgba(234,179,8,0.3);}
    .b-bad { background: rgba(239,68,68,0.15); color:#fca5a5; border:1px solid rgba(239,68,68,0.3);}
    .b-neutral { background: rgba(148,163,184,0.15); color:#cbd5e1; border:1px solid rgba(148,163,184,0.25);}
    .b-brand { background: rgba(124,58,237,0.2); color:#c4b5fd; border:1px solid rgba(124,58,237,0.35);}
    .tab-active { background: rgba(124,58,237,0.25); color: #ede9fe; }
    .tab-inactive { color:#9ca3af; }
    .row-active { background: linear-gradient(90deg, rgba(124,58,237,0.15), rgba(124,58,237,0.02)); border-left: 2px solid #7c3aed !important; }
    details > summary { cursor: pointer; list-style: none; }
    details > summary::-webkit-details-marker { display: none; }
    .step-arg { max-height: 140px; overflow: auto; }
  </style>
</head>
<body>
  <div class="max-w-[1600px] mx-auto p-6 space-y-6">

    <header class="flex flex-wrap items-center gap-4 justify-between">
      <div class="flex items-center gap-3">
        <div class="w-10 h-10 rounded-xl bg-gradient-to-br from-violet-500 to-fuchsia-500 flex items-center justify-center shadow-lg shadow-violet-500/30">
          <span class="text-lg">⚓</span>
        </div>
        <div>
          <h1 class="text-xl font-bold tracking-tight">Terminal Tasking</h1>
          <p class="text-xs text-slate-400">Live output dashboard · <span class="mono" id="output-dir"></span></p>
        </div>
      </div>
      <div class="flex items-center gap-4">
        <div class="flex items-center gap-2 text-xs text-slate-400">
          <span class="pulse-dot"></span>
          <span>Live · refresh in <span id="refresh-countdown">3</span>s</span>
        </div>
        <input id="filter" type="search" placeholder="Filter tasks…" class="mono text-sm bg-slate-900/70 border border-slate-700 rounded-lg px-3 py-1.5 w-64 focus:outline-none focus:border-violet-500" />
        <button id="refresh-btn" class="text-xs px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700">Refresh</button>
      </div>
    </header>

    <section class="grid grid-cols-2 lg:grid-cols-4 gap-4">
      <div class="glass rounded-2xl p-5">
        <div class="text-xs uppercase tracking-widest text-slate-400 mb-1">Total Jobs</div>
        <div class="text-3xl font-bold mono" id="metric-total">—</div>
      </div>
      <div class="glass rounded-2xl p-5">
        <div class="text-xs uppercase tracking-widest text-slate-400 mb-1">Passed (≥ 50)</div>
        <div class="text-3xl font-bold mono text-emerald-400" id="metric-passed">—</div>
      </div>
      <div class="glass rounded-2xl p-5">
        <div class="text-xs uppercase tracking-widest text-slate-400 mb-1">Avg Combined</div>
        <div class="text-3xl font-bold mono" id="metric-reward">—</div>
      </div>
      <div class="glass rounded-2xl p-5">
        <div class="text-xs uppercase tracking-widest text-slate-400 mb-1">Total Cost</div>
        <div class="text-3xl font-bold mono text-amber-300" id="metric-cost">—</div>
      </div>
    </section>

    <section class="grid grid-cols-1 xl:grid-cols-[440px_minmax(0,1fr)] gap-6">
      <div class="glass rounded-2xl p-4 max-h-[calc(100vh-260px)] overflow-y-auto scroll">
        <div class="flex items-center justify-between mb-3 px-1">
          <h2 class="text-sm font-semibold text-slate-200">Jobs</h2>
          <span class="text-xs text-slate-500 mono" id="job-count">0</span>
        </div>
        <div id="job-list" class="space-y-2"></div>
      </div>

      <div class="glass rounded-2xl overflow-hidden max-h-[calc(100vh-260px)] flex flex-col">
        <div id="detail-header" class="px-6 py-4 border-b border-white/5">
          <p class="text-sm text-slate-400">Select a job to inspect its trajectory</p>
        </div>
        <div class="border-b border-white/5 flex gap-1 px-4 pt-3">
          <button data-tab="overview" class="tab-btn tab-active px-3 py-2 text-xs rounded-t-md">Overview</button>
          <button data-tab="trajectory" class="tab-btn tab-inactive px-3 py-2 text-xs rounded-t-md">Trajectory</button>
          <button data-tab="verifier" class="tab-btn tab-inactive px-3 py-2 text-xs rounded-t-md">Verifier</button>
          <button data-tab="raw" class="tab-btn tab-inactive px-3 py-2 text-xs rounded-t-md">Raw</button>
        </div>
        <div id="detail-body" class="flex-1 overflow-y-auto scroll p-6">
          <p class="text-sm text-slate-500">No job selected.</p>
        </div>
      </div>
    </section>

    <footer class="text-center text-xs text-slate-600 pt-2">
     Terminal Tasking dashboard · auto-refresh 3s · scans <span class="mono" id="footer-dir"></span>
    </footer>
  </div>

<script>
const REFRESH_MS = 3000;
let jobs = [];
let selectedId = null;
let selectedDetail = null;
let currentTab = 'overview';
let countdown = REFRESH_MS / 1000;

function fmtNum(x, digits = 2) {
  if (x === null || x === undefined) return '—';
  const n = Number(x);
  if (Number.isNaN(n)) return '—';
  return n.toFixed(digits);
}
function fmtInt(x) {
  if (x === null || x === undefined) return '—';
  return Number(x).toLocaleString();
}
function fmtCost(x) {
  if (x === null || x === undefined) return '—';
  return '$' + Number(x).toFixed(2);
}
function fmtDate(ts) {
  if (!ts) return '—';
  const d = new Date(ts * 1000);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}
function fmtDuration(a, b) {
  if (!a || !b) return '—';
  const s = Math.max(0, b - a);
  if (s < 60) return s.toFixed(1) + 's';
  const m = Math.floor(s / 60), r = Math.floor(s % 60);
  return `${m}m ${r}s`;
}
function scoreClass(v) {
  if (v === null || v === undefined) return 'b-neutral';
  const n = Number(v);
  if (n >= 75) return 'b-ok';
  if (n >= 40) return 'b-mid';
  return 'b-bad';
}
function esc(s) {
  if (s === null || s === undefined) return '';
  return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

async function fetchJobs() {
  try {
    const r = await fetch('/api/jobs');
    const d = await r.json();
    jobs = d.jobs || [];
    renderJobs();
    renderMetrics();
    if (selectedId && !jobs.find(j => j.id === selectedId)) {
      selectedId = null;
      selectedDetail = null;
      renderDetail();
    } else if (selectedId) {
      // Refresh detail silently in the background.
      fetchDetail(selectedId, /*silent*/ true);
    }
  } catch (e) {
    console.warn('jobs fetch failed', e);
  }
}

async function fetchDetail(id, silent = false) {
  try {
    const r = await fetch('/api/jobs/' + encodeURIComponent(id));
    if (!r.ok) return;
    selectedDetail = await r.json();
    selectedId = id;
    renderDetail();
  } catch (e) {
    if (!silent) console.warn('detail fetch failed', e);
  }
}

function renderMetrics() {
  const filtered = jobs;
  const total = filtered.length;
  const passed = filtered.filter(j => j.passed).length;
  const rewards = filtered.map(j => j.combined_score).filter(v => v !== null && v !== undefined);
  const avg = rewards.length ? rewards.reduce((a,b) => a + Number(b), 0) / rewards.length : null;
  const cost = filtered.reduce((a, j) => a + (Number(j.cost_usd) || 0), 0);
  document.getElementById('metric-total').textContent = total;
  document.getElementById('metric-passed').textContent = passed;
  document.getElementById('metric-reward').textContent = avg === null ? '—' : fmtNum(avg, 1);
  document.getElementById('metric-cost').textContent = cost ? fmtCost(cost) : '—';
}

function renderJobs() {
  const filter = (document.getElementById('filter').value || '').toLowerCase();
  const list = document.getElementById('job-list');
  const visible = jobs.filter(j =>
    !filter ||
    (j.task || '').toLowerCase().includes(filter) ||
    (j.id || '').toLowerCase().includes(filter) ||
    (j.agent || '').toLowerCase().includes(filter)
  );
  document.getElementById('job-count').textContent = visible.length;
  if (!visible.length) {
    list.innerHTML = `<p class="text-xs text-slate-500 px-2 py-8 text-center">No jobs match. Try clearing the filter.</p>`;
    return;
  }
  list.innerHTML = visible.map(j => {
    const reward = j.combined_score;
    const rewardText = reward === null || reward === undefined ? '—' : fmtNum(reward, 1);
    const rewardCls = scoreClass(reward);
    const passBadge = j.errored
      ? '<span class="badge b-bad">error</span>'
      : (j.passed ? '<span class="badge b-ok">pass</span>' : '<span class="badge b-bad">fail</span>');
    const barPct = reward === null || reward === undefined ? 0 : Math.max(0, Math.min(100, Number(reward)));
    return `
      <div class="job-row cursor-pointer rounded-xl border border-white/5 hover:border-violet-500/40 hover:bg-white/[0.02] transition p-3 ${j.id === selectedId ? 'row-active' : ''}"
           data-id="${esc(j.id)}">
        <div class="flex items-start justify-between gap-3 mb-1.5">
          <div class="min-w-0">
            <div class="text-sm font-medium truncate" title="${esc(j.task)}">${esc(j.task)}</div>
            <div class="text-[11px] text-slate-500 mono truncate">${esc(j.agent)}</div>
          </div>
          <div class="flex flex-col items-end gap-1 shrink-0">
            <span class="badge ${rewardCls}">${rewardText}</span>
            ${passBadge}
          </div>
        </div>
        <div class="h-1 rounded-full bg-slate-800 overflow-hidden mb-1.5">
          <div class="h-full rounded-full ${barPct >= 75 ? 'bg-emerald-500' : (barPct >= 40 ? 'bg-amber-400' : 'bg-rose-500')}" style="width:${barPct}%"></div>
        </div>
        <div class="flex items-center justify-between text-[10px] text-slate-500 mono">
          <span>${fmtDate(j.started_at)}</span>
          <span>${j.n_runs || 0} run${(j.n_runs || 0) === 1 ? '' : 's'} · ${fmtCost(j.cost_usd)}</span>
        </div>
      </div>`;
  }).join('');
  list.querySelectorAll('.job-row').forEach(el => {
    el.addEventListener('click', () => {
      selectedId = el.dataset.id;
      renderJobs();
      fetchDetail(selectedId);
    });
  });
}

function renderDetailHeader(job) {
  const el = document.getElementById('detail-header');
  if (!job) {
    el.innerHTML = `<p class="text-sm text-slate-400">Select a job to inspect its trajectory</p>`;
    return;
  }
  const reward = job.combined_score;
  const rewardText = reward === null || reward === undefined ? '—' : fmtNum(reward, 2);
  el.innerHTML = `
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div class="min-w-0">
        <div class="text-[11px] text-slate-500 uppercase tracking-wider">Job · <button id="copy-id" class="mono normal-case text-slate-400 hover:text-slate-200">${esc(job.id)}</button></div>
        <div class="text-lg font-semibold truncate" title="${esc(job.task)}">${esc(job.task)}</div>
        <div class="text-xs text-slate-400 mono truncate">${esc(job.agent)}</div>
      </div>
      <div class="flex flex-wrap items-center gap-2 text-xs">
        <span class="badge ${scoreClass(reward)}">combined ${rewardText}</span>
        ${job.test_weights_percentage != null ? `<span class="badge b-brand">tests ${fmtNum(job.test_weights_percentage, 1)}</span>` : ''}
        ${job.rubric_weights_percentage != null ? `<span class="badge b-brand">rubric ${fmtNum(job.rubric_weights_percentage, 1)}</span>` : ''}
        ${job.errored ? '<span class="badge b-bad">errored</span>' : (job.passed ? '<span class="badge b-ok">pass</span>' : '<span class="badge b-bad">fail</span>')}
      </div>
    </div>`;
  const copy = document.getElementById('copy-id');
  if (copy) copy.addEventListener('click', () => navigator.clipboard.writeText(job.id));
}

function renderTabs() {
  document.querySelectorAll('.tab-btn').forEach(b => {
    if (b.dataset.tab === currentTab) { b.classList.add('tab-active'); b.classList.remove('tab-inactive'); }
    else { b.classList.add('tab-inactive'); b.classList.remove('tab-active'); }
  });
}

function renderOverview(job, detail) {
  const d = detail || {};
  const jr = d.job_result || {};
  const stats = jr.stats || {};
  const runs = d.runs || [];
  const latest = runs.length ? runs[runs.length - 1] : null;
  const trialResult = latest ? (latest.result || {}) : {};
  const agentInfo = trialResult.agent_info || {};
  const agentResult = trialResult.agent_result || {};
  const timing = {
    env: [trialResult.environment_setup?.started_at, trialResult.environment_setup?.finished_at],
    agentSetup: [trialResult.agent_setup?.started_at, trialResult.agent_setup?.finished_at],
    agentExec: [trialResult.agent_execution?.started_at, trialResult.agent_execution?.finished_at],
    verifier: [trialResult.verifier?.started_at, trialResult.verifier?.finished_at],
  };
  const T = (arr) => fmtDuration(arr[0] ? Date.parse(arr[0]) / 1000 : null, arr[1] ? Date.parse(arr[1]) / 1000 : null);
  return `
    <div class="grid md:grid-cols-2 gap-4">
      <div class="glass rounded-xl p-4">
        <h3 class="text-xs uppercase tracking-widest text-slate-400 mb-3">Scores</h3>
        <div class="space-y-2 text-sm">
          <div class="flex justify-between"><span class="text-slate-400">Combined</span><span class="mono">${fmtNum(job.combined_score, 2)}</span></div>
          <div class="flex justify-between"><span class="text-slate-400">Tests %</span><span class="mono">${fmtNum(job.test_weights_percentage, 2)}</span></div>
          <div class="flex justify-between"><span class="text-slate-400">Rubric %</span><span class="mono">${fmtNum(job.rubric_weights_percentage, 2)}</span></div>
          <div class="flex justify-between"><span class="text-slate-400">Trials</span><span class="mono">${job.n_completed ?? '—'} / ${job.n_trials ?? '—'} (errors ${job.n_errored ?? 0})</span></div>
        </div>
      </div>
      <div class="glass rounded-xl p-4">
        <h3 class="text-xs uppercase tracking-widest text-slate-400 mb-3">Agent</h3>
        <div class="space-y-2 text-sm">
          <div class="flex justify-between"><span class="text-slate-400">Name</span><span class="mono">${esc(agentInfo.name || '—')}</span></div>
          <div class="flex justify-between"><span class="text-slate-400">Version</span><span class="mono">${esc(agentInfo.version || '—')}</span></div>
          <div class="flex justify-between"><span class="text-slate-400">Model</span><span class="mono">${esc(agentInfo.model_info?.name || '—')}</span></div>
          <div class="flex justify-between"><span class="text-slate-400">Cost</span><span class="mono">${fmtCost(agentResult.cost_usd ?? stats.cost_usd)}</span></div>
        </div>
      </div>
      <div class="glass rounded-xl p-4">
        <h3 class="text-xs uppercase tracking-widest text-slate-400 mb-3">Tokens</h3>
        <div class="space-y-2 text-sm">
          <div class="flex justify-between"><span class="text-slate-400">Input</span><span class="mono">${fmtInt(agentResult.n_input_tokens ?? stats.n_input_tokens)}</span></div>
          <div class="flex justify-between"><span class="text-slate-400">Cache</span><span class="mono">${fmtInt(agentResult.n_cache_tokens ?? stats.n_cache_tokens)}</span></div>
          <div class="flex justify-between"><span class="text-slate-400">Output</span><span class="mono">${fmtInt(agentResult.n_output_tokens ?? stats.n_output_tokens)}</span></div>
        </div>
      </div>
      <div class="glass rounded-xl p-4">
        <h3 class="text-xs uppercase tracking-widest text-slate-400 mb-3">Timing</h3>
        <div class="space-y-2 text-sm">
          <div class="flex justify-between"><span class="text-slate-400">Env setup</span><span class="mono">${T(timing.env)}</span></div>
          <div class="flex justify-between"><span class="text-slate-400">Agent setup</span><span class="mono">${T(timing.agentSetup)}</span></div>
          <div class="flex justify-between"><span class="text-slate-400">Agent exec</span><span class="mono">${T(timing.agentExec)}</span></div>
          <div class="flex justify-between"><span class="text-slate-400">Verifier</span><span class="mono">${T(timing.verifier)}</span></div>
        </div>
      </div>
    </div>
    ${latest && latest.answer ? `
      <div class="glass rounded-xl p-4 mt-4">
        <h3 class="text-xs uppercase tracking-widest text-slate-400 mb-2">Final answer</h3>
        <pre class="mono text-xs whitespace-pre-wrap text-slate-200 max-h-64 overflow-y-auto scroll">${esc(latest.answer)}</pre>
      </div>` : ''}
    ${latest && latest.judge_response ? `
      <div class="glass rounded-xl p-4 mt-4">
        <h3 class="text-xs uppercase tracking-widest text-slate-400 mb-2">Judge response</h3>
        <pre class="mono text-xs whitespace-pre-wrap text-slate-200 max-h-96 overflow-y-auto scroll">${esc(latest.judge_response)}</pre>
      </div>` : ''}
  `;
}

function renderTrajectoryStep(step, idx) {
  if (step === null || step === undefined) return '';
  if (typeof step !== 'object') return `
    <div class="text-xs mono text-slate-300">${esc(String(step))}</div>`;
  // Try a few common shapes: {role, content}, {tool, arguments, response}, or a generic dict.
  const role = step.role || step.type || step.name || null;
  const content = step.content ?? step.text ?? step.message ?? null;
  const tool = step.tool || step.tool_name || null;
  const args = step.arguments ?? step.args ?? step.input ?? null;
  const resp = step.response ?? step.output ?? step.result ?? null;
  let body = '';
  if (tool) {
    body = `
      <div class="text-xs text-slate-400 mb-1">tool</div>
      <div class="mono text-sm text-violet-300">${esc(tool)}</div>
      ${args !== null && args !== undefined ? `<div class="text-[10px] text-slate-500 mt-2 mb-1">arguments</div><pre class="step-arg mono text-[11px] text-slate-300 whitespace-pre-wrap">${esc(typeof args === 'string' ? args : JSON.stringify(args, null, 2))}</pre>` : ''}
      ${resp !== null && resp !== undefined ? `<div class="text-[10px] text-slate-500 mt-2 mb-1">response</div><pre class="step-arg mono text-[11px] text-slate-300 whitespace-pre-wrap">${esc(typeof resp === 'string' ? resp : JSON.stringify(resp, null, 2))}</pre>` : ''}`;
  } else if (content !== null && content !== undefined) {
    body = `<pre class="step-arg mono text-[11px] text-slate-200 whitespace-pre-wrap">${esc(typeof content === 'string' ? content : JSON.stringify(content, null, 2))}</pre>`;
  } else {
    body = `<pre class="step-arg mono text-[11px] text-slate-300 whitespace-pre-wrap">${esc(JSON.stringify(step, null, 2))}</pre>`;
  }
  return `
    <details class="glass rounded-lg p-3">
      <summary class="flex items-center justify-between gap-3">
        <div class="flex items-center gap-2">
          <span class="text-[10px] mono text-slate-500">#${idx + 1}</span>
          ${role ? `<span class="badge b-brand">${esc(role)}</span>` : ''}
        </div>
        <span class="text-[10px] text-slate-500">click to expand</span>
      </summary>
      <div class="mt-3">${body}</div>
    </details>`;
}

function renderTrajectory(detail) {
  const runs = (detail || {}).runs || [];
  if (!runs.length) return `<p class="text-sm text-slate-500">No trajectory available.</p>`;
  return runs.map((r, ri) => {
    const traj = r.trajectory;
    let stepsHtml = '';
    if (Array.isArray(traj) && traj.length) {
      stepsHtml = traj.map((s, i) => renderTrajectoryStep(s, i)).join('');
    } else if (traj && typeof traj === 'object') {
      stepsHtml = `<pre class="mono text-[11px] text-slate-300 whitespace-pre-wrap glass rounded-lg p-3">${esc(JSON.stringify(traj, null, 2))}</pre>`;
    } else if (r.transcript) {
      stepsHtml = `<pre class="mono text-[11px] text-slate-200 whitespace-pre-wrap glass rounded-lg p-3 max-h-[600px] overflow-y-auto scroll">${esc(r.transcript)}</pre>`;
    } else {
      stepsHtml = `<p class="text-xs text-slate-500">No trajectory data.</p>`;
    }
    return `
      <div class="mb-6">
        <div class="text-xs uppercase tracking-widest text-slate-400 mb-3">${esc(r.name)}</div>
        <div class="space-y-2">${stepsHtml}</div>
      </div>`;
  }).join('');
}

function renderVerifier(detail) {
  const runs = (detail || {}).runs || [];
  if (!runs.length) return `<p class="text-sm text-slate-500">No verifier output.</p>`;
  return runs.map(r => {
    const report = r.report || {};
    const pyt = report.pytest || {};
    const rubric = Array.isArray(report.rubric) ? report.rubric : [];
    const tests = Array.isArray(pyt.tests) ? pyt.tests : [];
    const testRows = tests.map(t => {
      const w = t.weight ?? 0;
      const isGuard = Number(w) < 0;
      const cls = t.passed
        ? (isGuard ? 'b-bad' : 'b-ok')
        : (isGuard ? 'b-ok' : 'b-bad');
      const badge = t.passed ? (isGuard ? 'triggered' : 'passed') : (isGuard ? 'held' : 'failed');
      return `
        <tr class="border-b border-white/5">
          <td class="py-2 mono text-xs text-slate-200">${esc(t.name)}</td>
          <td class="py-2 mono text-xs text-right ${isGuard ? 'text-rose-300' : 'text-slate-300'}">${fmtNum(w, 1)}</td>
          <td class="py-2 text-right"><span class="badge ${cls}">${badge}</span></td>
        </tr>`;
    }).join('');
    const rubricRows = rubric.map(c => {
      const passed = c.passed ?? c.satisfied ?? c.met ?? null;
      const cls = passed === true ? 'b-ok' : (passed === false ? 'b-bad' : 'b-neutral');
      return `
        <tr class="border-b border-white/5 align-top">
          <td class="py-2 mono text-xs text-violet-300 whitespace-nowrap pr-3">${esc(c.number || '')}</td>
          <td class="py-2 text-xs text-slate-200 pr-3">${esc(c.criterion || '')}</td>
          <td class="py-2 mono text-xs text-right text-slate-400 pr-3">${fmtNum(c.score, 0)}</td>
          <td class="py-2 text-right"><span class="badge ${cls}">${passed === true ? 'met' : (passed === false ? 'missed' : '—')}</span></td>
        </tr>`;
    }).join('');
    return `
      <div class="mb-6">
        <div class="text-xs uppercase tracking-widest text-slate-400 mb-3">${esc(r.name)} · verifier</div>
        <div class="glass rounded-xl p-4 mb-4">
          <div class="flex flex-wrap items-center gap-4 text-sm">
            <div class="flex items-center gap-2"><span class="text-slate-400">Reward</span><span class="mono">${fmtNum(r.reward?.reward, 2)}</span></div>
            <div class="flex items-center gap-2"><span class="text-slate-400">Pytest passed</span><span class="mono text-emerald-300">${pyt.passed ?? '—'}</span></div>
            <div class="flex items-center gap-2"><span class="text-slate-400">Failed</span><span class="mono text-rose-300">${pyt.failed ?? '—'}</span></div>
            <div class="flex items-center gap-2"><span class="text-slate-400">Exit</span><span class="mono">${pyt.exit_code ?? '—'}</span></div>
          </div>
        </div>
        ${tests.length ? `
        <div class="glass rounded-xl p-4 mb-4">
          <div class="text-xs uppercase tracking-widest text-slate-400 mb-2">Pytest weights</div>
          <table class="w-full">
            <thead class="text-[10px] uppercase text-slate-500">
              <tr><th class="text-left pb-2">test</th><th class="text-right pb-2">weight</th><th class="text-right pb-2">outcome</th></tr>
            </thead>
            <tbody>${testRows}</tbody>
          </table>
        </div>` : ''}
        ${rubric.length ? `
        <div class="glass rounded-xl p-4 mb-4">
          <div class="text-xs uppercase tracking-widest text-slate-400 mb-2">Rubric</div>
          <table class="w-full">
            <thead class="text-[10px] uppercase text-slate-500">
              <tr><th class="text-left pb-2">#</th><th class="text-left pb-2">criterion</th><th class="text-right pb-2">score</th><th class="text-right pb-2">outcome</th></tr>
            </thead>
            <tbody>${rubricRows}</tbody>
          </table>
        </div>` : ''}
        ${r.verifier_stdout ? `
        <details class="glass rounded-xl p-4">
          <summary class="text-xs uppercase tracking-widest text-slate-400">Verifier stdout</summary>
          <pre class="mono text-[11px] text-slate-300 whitespace-pre-wrap mt-3 max-h-[400px] overflow-y-auto scroll">${esc(r.verifier_stdout)}</pre>
        </details>` : ''}
      </div>`;
  }).join('');
}

function renderRaw(detail) {
  const runs = (detail || {}).runs || [];
  return `
    <div class="space-y-4">
      <details class="glass rounded-xl p-4" open>
        <summary class="text-xs uppercase tracking-widest text-slate-400">job result.json</summary>
        <pre class="mono text-[11px] text-slate-200 whitespace-pre-wrap mt-3 max-h-[400px] overflow-y-auto scroll">${esc(JSON.stringify(detail.job_result || {}, null, 2))}</pre>
      </details>
      <details class="glass rounded-xl p-4">
        <summary class="text-xs uppercase tracking-widest text-slate-400">pass_summary.json</summary>
        <pre class="mono text-[11px] text-slate-200 whitespace-pre-wrap mt-3 max-h-[400px] overflow-y-auto scroll">${esc(JSON.stringify(detail.pass_summary || {}, null, 2))}</pre>
      </details>
      <details class="glass rounded-xl p-4">
        <summary class="text-xs uppercase tracking-widest text-slate-400">config.json</summary>
        <pre class="mono text-[11px] text-slate-200 whitespace-pre-wrap mt-3 max-h-[400px] overflow-y-auto scroll">${esc(JSON.stringify(detail.config || {}, null, 2))}</pre>
      </details>
      ${runs.map(r => `
        <details class="glass rounded-xl p-4">
          <summary class="text-xs uppercase tracking-widest text-slate-400">${esc(r.name)} · report.json</summary>
          <pre class="mono text-[11px] text-slate-200 whitespace-pre-wrap mt-3 max-h-[500px] overflow-y-auto scroll">${esc(JSON.stringify(r.report || {}, null, 2))}</pre>
        </details>
        <details class="glass rounded-xl p-4">
          <summary class="text-xs uppercase tracking-widest text-slate-400">${esc(r.name)} · result.json</summary>
          <pre class="mono text-[11px] text-slate-200 whitespace-pre-wrap mt-3 max-h-[500px] overflow-y-auto scroll">${esc(JSON.stringify(r.result || {}, null, 2))}</pre>
        </details>
      `).join('')}
    </div>`;
}

function renderDetail() {
  const job = jobs.find(j => j.id === selectedId) || null;
  renderDetailHeader(job);
  const body = document.getElementById('detail-body');
  if (!job) {
    body.innerHTML = `<p class="text-sm text-slate-500">No job selected.</p>`;
    return;
  }
  if (!selectedDetail || selectedDetail.id !== selectedId) {
    body.innerHTML = `<p class="text-sm text-slate-500">Loading…</p>`;
    return;
  }
  let html = '';
  if (currentTab === 'overview') html = renderOverview(job, selectedDetail);
  else if (currentTab === 'trajectory') html = renderTrajectory(selectedDetail);
  else if (currentTab === 'verifier') html = renderVerifier(selectedDetail);
  else if (currentTab === 'raw') html = renderRaw(selectedDetail);
  body.innerHTML = html;
}

document.querySelectorAll('.tab-btn').forEach(b => {
  b.addEventListener('click', () => { currentTab = b.dataset.tab; renderTabs(); renderDetail(); });
});
document.getElementById('filter').addEventListener('input', renderJobs);
document.getElementById('refresh-btn').addEventListener('click', () => { countdown = REFRESH_MS / 1000; fetchJobs(); });

setInterval(() => {
  countdown -= 1;
  if (countdown <= 0) { countdown = REFRESH_MS / 1000; fetchJobs(); }
  document.getElementById('refresh-countdown').textContent = countdown;
}, 1000);

fetchJobs();
</script>
</body>
</html>
"""


def main() -> None:
    global OUTPUT_DIR
    parser = argparse.ArgumentParser(description="Live dashboard for Terminal Tasking Output/")
    parser.add_argument("--port", type=int, default=8081, help="TCP port (default 8081)")
    parser.add_argument("--dir", type=str, default="Output", help="Path to Harbor Output dir (default: Output)")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    args = parser.parse_args()

    OUTPUT_DIR = Path(args.dir).resolve()
    if not OUTPUT_DIR.is_dir():
        print(f"[dashboard] warning: {OUTPUT_DIR} does not exist yet — will appear empty until a job lands")

    print(f"[dashboard] serving http://{args.host}:{args.port}  (scanning {OUTPUT_DIR})")
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
