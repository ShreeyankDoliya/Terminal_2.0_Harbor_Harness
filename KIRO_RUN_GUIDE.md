# Running a task in the harness on the Kiro route

This guide covers running a Terminal-Bench task with the `openhands-sdk` agent on
`claude-opus-5`, paid for by your Kiro subscription instead of an API key. The
in-verifier judge (`gpt-5.6-sol`) also runs through Kiro.

The whole run (agent, verifier, judge, scoring, packaging, Odoo post) is driven by
a single command:

```bash
scripts/run-with-kiro-subscription.sh -p Tasks_INPUT/<task-id> -y
```

The rest of this guide covers the one-time setup, how to launch that command so
it keeps running in the background, how to monitor it, and how to read the results.

---

## 1. One-time setup

### 1.1 Tools

Install these and check they work:

| Tool | Check | Known-good version |
|---|---|---|
| Docker Desktop (running) | `docker info` | — |
| uv | `uv --version` | 0.12.x |
| harbor | `harbor --version` | 0.24.0 (`uv tool install harbor`) |
| kiro-cli | `kiro-cli --version` | 2.32.0 |

### 1.2 Log in to Kiro

```bash
kiro-cli login
kiro-cli whoami     # should print your Kiro account
```

The bridge takes its credentials from this login. If you're logged out, every
run fails at startup.

### 1.3 Python environment for the bridge

From the repo root:

```bash
uv venv .venv
uv pip install --python .venv/bin/python \
  fastapi==0.128.0 uvicorn==0.48.0 httpx==0.28.1 pydantic==2.12.5 \
  pytest==9.0.2 litellm==1.86.2
```

The wrapper finds `.venv` automatically. The folder is git-ignored.

### 1.4 Usage reporting config (Odoo)

The wrapper reads `~/.anubis/subscription.env`. If that file doesn't exist yet,
create it from the team template (ask the harness owner) and fill in:

```bash
ANUBIS_USAGE_API_URL=https://projects-stage.ethara.ai/api/v1/ethara_project/trajectory_usage/create
ANUBIS_PROJECT_ID=...
ANUBIS_PROJECT_TYPE=...
ANUBIS_TEAM_TYPE=...
ANUBIS_BUDGET_TYPE=...
ANUBIS_RFP_SUB_TYPE=...
ANUBIS_SUBSCRIPTION_ID=...      # otherwise subscription_id is sent empty
```

To check the attribution fields are valid:

```bash
scripts/.venv/bin/python3 scripts/preflight_usage.py
```

If `ANUBIS_USAGE_API_URL` is empty, the run still works, but the usage record is
only written locally and never posted.

### 1.5 Sanity check (optional, about 1 minute)

```bash
cd scripts
../.venv/bin/python -m pytest tests/test_kiro_bridge.py tests/test_kiro_translate.py tests/test_rewardkit_finalize.py -q
```

All tests should pass.

---

## 2. Put your task in place

Copy the task folder into `Tasks_INPUT/<task-id>/`. It must contain:

```
task.toml  instruction.md  environment/  tests/  solution/
```

**Don't edit the task to make it run on Kiro.** The wrapper handles it:

- If the verifier has a network allowlist, the wrapper runs a copy of the task
  from `.kiro-staged-tasks/<task-id>/`. That copy's verifier allowlists also
  include `host.docker.internal`, so the judge can reach the bridge. Nothing else
  in the copy changes.
- Your original in `Tasks_INPUT/` is never modified, and the hand-off package
  (`Output_RFP/`) is built from the original.

---

## 3. Launch the run

Runs take hours (the agent timeout comes from `task.toml`), so start the run in
its own session. That way, closing your terminal or pressing Ctrl-C in another
window can't kill it.

```bash
cd /path/to/Terminal_2.0_Harbor_Harness
mkdir -p /tmp/kiro-runs
TASK=<task-id>

.venv/bin/python -c "
import subprocess, sys
p = subprocess.Popen(
    ['bash', 'scripts/run-with-kiro-subscription.sh', '-p', 'Tasks_INPUT/$TASK', '-y'],
    stdout=open('/tmp/kiro-runs/$TASK.log', 'w'), stderr=subprocess.STDOUT,
    stdin=subprocess.DEVNULL, start_new_session=True)
print('pid', p.pid)"
```

If you'd rather watch it in the foreground, run
`scripts/run-with-kiro-subscription.sh -p Tasks_INPUT/<task-id> -y` directly.

Optional flags, all passed to the wrapper:

| Flag | Default | Purpose |
|---|---|---|
| `--model` | `claude-opus-5` | Agent model (`opus-5`, `glm-5`, …) |
| `--agent` | `openhands-sdk` | Harbor agent |
| `--judge-with` | `gpt-5.6-sol` | Judge model; also tells the wrapper to stage the task copy |
| anything else | — | Passed through to `harbor run` |

The wrapper adds these on its own, so don't pass them yourself:

- `--allow-agent-host host.docker.internal`
- `--artifact /logs/agent/trajectory.json`
- `--jobs-dir <repo>/jobs` (an absolute path)
- the LLM environment variables for the agent and the judge

---

## 4. Monitor the run

```bash
TASK=<task-id>
L=/tmp/kiro-runs/$TASK.log
J=$(ls -td jobs/20*/ | head -1)          # newest job folder

pgrep -f "harbor run -p .*$TASK" >/dev/null && echo RUNNING || echo STOPPED
echo "requests: $(grep -c 'POST /chat' $L)  non-200: $(grep 'POST /chat' $L | grep -vc '200 OK')"
grep -nEi "re-prompting|retrying|abort|traceback" $L | tail
tail -c 800 $J/*/agent/openhands_sdk.txt   # what the agent did last
```

**Healthy run:**
- Every request returns `200 OK`.
- The agent's commands end with `Exit code: 0` (or a normal failure the agent goes on to handle).
- No `Connection error` in `openhands_sdk.txt`.

**Normal warnings, safe to ignore:**
- `reply had no parseable tool call; re-prompting (1/2)`. The model wrote a
  malformed tool call and the bridge asked again. It's a problem only if you see
  `(2/2)` repeatedly.
- `turn failed (...); retrying with a fresh session`. A transient Kiro error that
  was retried.
- `Failed to download artifact ...` while the agent is still running, or for
  files the agent never wrote.
- `Refreshing Claude Code OAuth token ... 400` during finalize. It belongs to the
  Claude route and doesn't affect Kiro runs.

**The run is in trouble if you see:**
- The harbor process has stopped and there's an `exception.txt` in the trial folder.
- The log shows exit status `130`, meaning something interrupted the run. Start it again.
- `non-200` keeps growing, which usually means Kiro is throttling you or you've
  been logged out. Check `kiro-cli whoami`.

---

## 5. Results

When the run finishes, finalize does all of this on its own: rescales the
reward, writes `ctrf.json` and `report.json`, writes `pass_summary.json`, posts
the usage record to Odoo, collects the logs, moves the trials into
`trajectory/<model>/Run 1/`, renames the job after the task, and builds the
deliverables and the hand-off package.

The end of the log should show:

```
[kiro-finalize] INTEGRITY: all 1 trial(s) completed cleanly
[kiro-finalize] summary: .../pass_summary.json
[name_job] 2026-..__..-..-.. -> <task-id>
[kiro-finalize] finalize complete. ... harbor_exit=0
```

Where the files end up:

| What | Path |
|---|---|
| Score summary | `jobs/<task-id>/trajectory/<model>/pass_summary.json` |
| Per-run report (tests + rubric) | `jobs/<task-id>/trajectory/<model>/Run 1/report.json` |
| Verifier reward (0–100) | `jobs/<task-id>/trajectory/<model>/Run 1/verifier/reward.json` |
| Judge reasoning per criterion | `.../Run 1/verifier/reward-details.json`, `.../Run 1/judge_response.txt` |
| Agent trajectory | `.../Run 1/agent/trajectory.json` |
| Odoo usage record | `jobs/<task-id>/trajectory/<model>/trajectory_usage.json` (`.sent.json` = accepted) |
| Deliverable copy | `Output_Deliverables/<task-id>/` |
| Hand-off package | `Output_RFP/<task-id>/` |

To read the result quickly:

```bash
cat jobs/<task-id>/trajectory/claude-opus-5/pass_summary.json
```

`average_combined_score` is the average of the test percentage and the rubric
percentage.

---

## 6. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Fails at startup: `not logged in` | Kiro session expired | `kiro-cli login`, then run again |
| `ModuleNotFoundError: fastapi` | `.venv` missing | Step 1.3 |
| Agent stops after one message, score 0 | Old bridge code without tool-calling support | `git pull`; check the tests in step 1.5 pass |
| `RewardFileNotFoundError` / `Trajectory not found: /logs/agent/trajectory.json` | Run started without the wrapper (plain `harbor run`) | Always launch with `scripts/run-with-kiro-subscription.sh` |
| No `pass_summary.json` | Trial errored (see `exception.txt`), or old finalize code | Fix the error and run again; to re-finalize an existing job, see below |
| Exit status 130 | Run was interrupted | Launch detached (step 3) |
| `subscription_id is unset` | `ANUBIS_SUBSCRIPTION_ID` not set | Add it to `~/.anubis/subscription.env` |

To re-run finalize on a job that already finished (for example after a code
fix), use the original job folder before it was renamed, or the renamed one:

```bash
J=$PWD/jobs/<job-folder>
PY=.venv/bin/python3
$PY scripts/rescale_rewards.py $J
$PY scripts/normalize_ctrf.py $J
OPENAI_BASE_URL=http://127.0.0.1:9 OPENAI_API_KEY=x $PY scripts/judge_trajectory.py --provider openai $J
$PY scripts/generate_pass_summary.py $J
```

All of these are safe to run more than once. The judge step reuses the verdicts
from the verifier's own judge and makes no new judge call, which is why the
dummy endpoint above is enough.

---

## 7. Things to know

- **Token counts are estimates.** Kiro doesn't report real usage, so the bridge
  estimates it as characters ÷ 4. Costs in Odoo are approximate.
- **The model can't touch your Mac.** kiro-cli runs with a no-tools agent in an
  empty temporary folder, and any request from it to use a tool is refused. The
  agent's tools run only inside the task container.
- **The agent can reach ports on your Mac.** `host.docker.internal` is opened to
  the agent container, so don't run sensitive local services without
  authentication while a run is going.
- **Running several tasks at once** works, since each run gets its own bridge
  port. Watch Docker's memory: each task asks for 4–8 GB.
