# Harbor Harness — Live Dashboard

A zero-dependency, single-file dashboard for browsing Harbor harness `Output/` in real time. Point it at a directory of `harbor run` jobs and it renders combined scores, pytest weights, rubric outcomes, agent trajectories, cost, tokens, and per-step tool calls with a 3-second auto-refresh.

## Quick start

Two terminals.

**Terminal 1 — run a task** (via `run_task.sh` or `harbor run` directly):

```bash
./run_task.sh Tasks_INPUT/qtm-format-recovery claude-code
```

Bundle lands in `Output/<job_name>/`.

**Terminal 2 — start the dashboard**:

```bash
python3 dashboard.py
```

Open <http://127.0.0.1:8080>. Every 3 seconds the page re-fetches `/api/jobs` and picks up new runs. Selecting a job in the left panel loads its detail (Overview / Trajectory / Verifier / Raw) in the right panel.

## CLI flags

```
python3 dashboard.py [--port 8080] [--dir Output] [--host 127.0.0.1]
```

| Flag     | Default       | Purpose |
|----------|---------------|---------|
| `--port` | `8080`        | TCP port |
| `--dir`  | `Output`      | Harbor jobs directory (relative or absolute) |
| `--host` | `127.0.0.1`   | Bind address (loopback by default — see Security) |

The `--dir` path is resolved once at startup. Change it and restart to point at a different jobs root.

## Directory contract

The dashboard expects each job under `--dir` to follow the layout the harness
writes once a bundle is finalized — the job-level files and the runs together
inside `trajectory/<model_name>/`:

```
Output/<job_name>/
└── trajectory/
    └── claude-opus-4-8/          # the model the run recorded
        ├── result.json           # job-level stats (n_trials, evals[…], cost_usd, tokens)
        ├── pass_summary.json     # average_combined_score, test/rubric percentages
        ├── config.json           # agent + task config
        ├── job.log
        ├── lock.json
        ├── trajectory_usage.json      # one record per run, tagged with its Run N
        ├── trajectory_usage.sent.json
        └── Run N/
            ├── result.json           # trial-level metadata + timings + agent_result
            ├── report.json           # pytest.tests[] weights + rubric criteria
            ├── judge_response.txt    # LLM judge output
            ├── agent/
            │   ├── trajectory.json   # step-by-step agent trace (may be large)
            │   └── claude-code.txt   # transcript fallback
            ├── verifier/
            │   ├── reward.json       # scalar 0-100
            │   ├── reward.txt
            │   ├── ctrf.json
            │   └── test-stdout.txt
            └── artifacts/
                └── app/answer.txt    # optional final agent output
```

Bundles written before this layout — job files at the root, runs at
`trajectory/Run N/` — are still read correctly; every lookup falls back.

Missing files are handled defensively — the dashboard degrades gracefully and shows `—` where data is unavailable.

## HTTP API

Three endpoints, all JSON:

### `GET /api/jobs`

List all jobs sorted by directory mtime (newest first).

```json
{
  "jobs": [
    {
      "id": "governing-coefficient-recovery-20260807-122208",
      "task": "terminal-bench/governing-coefficient-recovery",
      "agent": "claude-code / claude-opus-4-8",
      "started_at": 1786455731.42,
      "finished_at": 1786460798.16,
      "n_trials": 1,
      "n_completed": 1,
      "n_errored": 0,
      "n_runs": 1,
      "combined_score": 22.28,
      "test_weights_percentage": 15.38,
      "rubric_weights_percentage": 29.17,
      "pytest_passed": 2,
      "pytest_failed": 10,
      "pytest_exit_code": 1,
      "passed": false,
      "errored": false,
      "cost_usd": 14.5,
      "n_input_tokens": 8006857,
      "n_cache_tokens": 7593386,
      "n_output_tokens": 302585,
      "path": "/abs/path/to/Output/…"
    }
  ]
}
```

### `GET /api/jobs/<id>`

Detail bundle for one job. Includes `job_result`, `pass_summary`, `config`, and an array `runs[]`. Each run carries `result`, `report`, `reward`, `reward_raw`, `ctrf`, `trajectory` (first 100 steps if list), `transcript` (`agent/claude-code.txt`, capped at 200 KB), `judge_response`, `verifier_stdout`, and `answer` (`artifacts/app/answer.txt`).

### `GET /`

The dashboard HTML. Static, no template engine.

## UI overview

- **Header** — logo, live pulse, refresh countdown, search box (filters tasks by name, id, or agent), manual refresh.
- **Metrics row** — Total Jobs / Passed (≥ 50) / Avg Combined / Total Cost.
- **Left panel** — job cards with combined-score badge, pass/fail/error status, timestamp, run count, per-job cost.
- **Right panel — Overview**: score breakdown, agent identity + version, token accounting, wall-clock per phase (env setup, agent setup, agent exec, verifier), the trial's final `answer.txt`, and the judge response.
- **Right panel — Trajectory**: collapsible per-step cards; auto-detects `{tool, arguments, response}`, `{role, content}`, or falls back to a JSON blob / transcript.
- **Right panel — Verifier**: pytest weights table (guard tests color-flipped so "triggered" is bad), rubric criteria with met/missed, and the verifier stdout drawer.
- **Right panel — Raw**: pretty-printed `result.json`, `pass_summary.json`, `config.json`, and per-run `report.json` / `result.json`.

Selection is preserved across the auto-refresh so a job you're inspecting doesn't jump when a new one lands.

## Passing convention

Harbor rewards are on a 0-100 scale (unlike some sibling harnesses that use 0-1). The dashboard treats `combined_score >= 50` as `passed`. Jobs with `n_errored > 0` or a trial `exception_info` render as `errored` regardless of score.

## Backgrounding recipes

**nohup / background**:

```bash
nohup python3 dashboard.py > /tmp/harbor_dashboard.log 2>&1 &
echo $! > /tmp/harbor_dashboard.pid
```

**systemd user unit** (`~/.config/systemd/user/harbor-dashboard.service`):

```ini
[Unit]
Description=Harbor Harness dashboard

[Service]
WorkingDirectory=%h/Documents/Terminal_2.0_Harbor_Harness
ExecStart=/usr/bin/python3 dashboard.py --port 8080 --dir Output
Restart=on-failure

[Install]
WantedBy=default.target
```

Then `systemctl --user enable --now harbor-dashboard`.

**Docker** (side-load into an existing image, or minimal image):

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY dashboard.py .
EXPOSE 8080
CMD ["python3", "dashboard.py", "--host", "0.0.0.0", "--dir", "/data"]
```

`docker run -d -p 8080:8080 -v $(pwd)/Output:/data:ro harbor-dashboard`.

## Security caveats

- Binds `127.0.0.1` by default. Only expose beyond loopback if you understand the tradeoffs.
- No authentication. Anyone who can reach the port can read every trial's transcript, judge response, artifacts, and config (including API-key-shaped strings the agent may have logged).
- Reads only, no writes. There is no way to trigger a job from the dashboard.
- Serves inline HTML with a Tailwind CDN `<script>`. If your environment forbids third-party CDNs, mirror `https://cdn.tailwindcss.com` locally and swap the URL in `INDEX_HTML`.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `— will appear empty until a job lands` | `Output/` doesn't exist yet | run `./run_task.sh …` first, or point `--dir` at an existing jobs root |
| Dashboard shows `Loading…` and never resolves | job dir is malformed (no run directory) | dashboard still lists it, but the detail pane needs at least one run dir |
| Scores are all `—` on a fresh run | `pass_summary.json` not written yet — Harbor writes it after the verifier phase | wait for the trial to complete, then refresh |
| Trajectory tab shows only a JSON blob | `agent/trajectory.json` isn't a plain list — the dashboard shows the raw dict + falls back to `claude-code.txt` transcript if present | expected for non-list trajectories; use the transcript for step-by-step reading |
| Port 8080 already in use | another process | `python3 dashboard.py --port 8090` |

## Field mapping (Harbor → dashboard)

| Dashboard field           | Source file                                | Key                                              |
|---------------------------|--------------------------------------------|--------------------------------------------------|
| `task`                    | `trajectory/<model>/Run 1/result.json`             | `task_name` (fallback: `task_id.path` basename)  |
| `agent`                   | `config.json`                              | `agents[0].name` + `.model_name`                 |
| `combined_score`          | `pass_summary.json`                        | `average_combined_score`                         |
| `test_weights_percentage` | `pass_summary.json`                        | `average_test_weights_percentage`                |
| `rubric_weights_percentage` | `pass_summary.json`                      | `average_rubric_weights_percentage`              |
| `pytest_passed`/`_failed` | `trajectory/<model>/Run N/report.json`             | `pytest.passed` / `pytest.failed`                |
| `cost_usd`, tokens        | `result.json`                              | `stats.cost_usd`, `stats.n_input_tokens`, etc.   |
| trial timing              | `trajectory/<model>/Run N/result.json`             | `environment_setup`/`agent_setup`/`agent_execution`/`verifier` |
| trajectory steps          | `trajectory/<model>/Run N/agent/trajectory.json`   | (first 100 items if list, else raw)              |
| judge response            | `trajectory/<model>/Run N/judge_response.txt`      | first 200 KB                                     |
| verifier reward           | `trajectory/Run N/verifier/reward.json`    | `reward`                                         |

## Files

- `dashboard.py` — the dashboard (single file, stdlib only).
- `DASHBOARD.md` — this document.
