# Running a task with the agent on Claude and the judge on Kiro

This guide covers the **hybrid route**: the `openhands-sdk` agent runs on
`claude-opus-5` paid for by your **Claude Max subscription**, while the
in-verifier rubric judge (`gpt-5.6-sol`) runs on your **Kiro subscription**.
No API key is billed on either side.

The whole run (agent, verifier, judge, scoring, packaging, Odoo post) is driven
by a single command:

```bash
scripts/run-with-claude-agent-kiro-judge.sh -p Tasks_INPUT/<task-id> -y
```

## Which route do I want?

| Route | Agent | Judge | Script |
|---|---|---|---|
| Kiro | `openhands-sdk` on Kiro | `gpt-5.6-sol` on Kiro | `run-with-kiro-subscription.sh` |
| Claude | `openhands`/`openhands-sdk`/`claude-code` on Claude | `gpt-5.6-sol` on **Codex**, or `claude-sonnet-4-6` on Claude | `run-with-subscription.sh` |
| **Hybrid** | `openhands-sdk` on **Claude** | `gpt-5.6-sol` on **Kiro** | `run-with-claude-agent-kiro-judge.sh` |

Pick the hybrid when you want the agent's spend on the Claude subscription but
the judge on Kiro rather than Codex. It also buys two things the pure-Kiro
route cannot give you:

- **Real agent token counts.** Kiro reports no usage, so that bridge estimates
  it as characters ÷ 4. On this route the agent's numbers come from Anthropic,
  including cache-read tokens, so agent cost in Odoo is accurate. The judge's
  numbers are still estimates (`"estimated": true`).
- **Reference-harness LLM knobs.** `LLM_TEMPERATURE=1.0`,
  `LLM_MAX_OUTPUT_TOKENS=64000`, `MAX_ITERATIONS=350`,
  `LLM_EXTENDED_THINKING_BUDGET=32000` are set for you.

`--agent claude-code` is **not** usable on the current `Tasks_INPUT/` corpus:
those tasks are `[environment] network_mode = "no-network"` and pre-bake only
the openhands-sdk venv, so Claude Code's installer (apt + `downloads.claude.ai`)
has no network during agent setup. Use `openhands-sdk`, which is pre-baked.

---

## 1. One-time setup

### 1.1 Tools

| Tool | Check | Known-good version |
|---|---|---|
| Docker Desktop (running) | `docker info` | 29.7.2 |
| uv | `uv --version` | 0.12.9 |
| harbor | `harbor --version` | 0.24.0 (`uv tool install harbor`) |
| kiro-cli | `kiro-cli --version` | 2.33.0 |
| claude CLI | `claude --version` | 2.1.306 |

### 1.2 Log in to both subscriptions

Kiro, for the judge:

```bash
kiro-cli login
kiro-cli whoami     # should print your Kiro account
```

Claude, for the agent. The bridge reads the token the `claude` CLI stores in
the macOS keychain (or `~/.claude/.credentials.json` on Linux):

```bash
claude                            # sign in once if you never have
scripts/anubis-auth setup         # once per laptop
source scripts/anubis-auth login  # exports ANUBIS_CC_* for this shell
```

If either side is logged out, the run aborts at startup with the fix printed.

### 1.3 Python environment for the bridges

From the repo root:

```bash
uv venv .venv
uv pip install --python .venv/bin/python \
  fastapi==0.128.0 uvicorn==0.48.0 httpx==0.28.1 pydantic==2.12.5 \
  pytest==9.0.2 litellm==1.86.2
```

The wrapper finds `.venv` automatically and refuses to start on an interpreter
that cannot import `fastapi`/`uvicorn`/`httpx`. The folder is git-ignored, so
every machine creates its own.

### 1.4 Usage reporting config (Odoo)

The run reads `~/.anubis/subscription.env`. Fill in from the team template:

```bash
ANUBIS_USAGE_API_URL=https://projects-stage.ethara.ai/api/v1/ethara_project/trajectory_usage/create
ANUBIS_PROJECT_ID=...
ANUBIS_PROJECT_TYPE=...
ANUBIS_TEAM_TYPE=...
ANUBIS_BUDGET_TYPE=...
ANUBIS_RFP_SUB_TYPE=...
ANUBIS_CC_ACCOUNT_POOL=default        # written by anubis-auth setup
ANUBIS_CC_BRIDGE_SECRET=...           # written by anubis-auth setup
```

Check the attribution fields:

```bash
scripts/.venv/bin/python3 scripts/preflight_usage.py
```

Usage wiring is a **hard gate** on this route: a run whose cost cannot be
attributed is refused before any quota is spent. `subscription_id` is filled in
from the Claude account, so `ANUBIS_SUBSCRIPTION_ID` is not required here.

### 1.5 Verify the wiring without spending anything

```bash
scripts/run-with-claude-agent-kiro-judge.sh -p <task-id> --dry-run
```

This prints the composed command and stages nothing. Confirm you see
`LLM_MODEL=anthropic/claude-opus-5` with one port and
`OPENAI_API_BASE=…` with a **different** port.

---

## 2. Put your task in place

Copy the task folder into `Tasks_INPUT/<task-id>/`. It must contain:

```
task.toml  instruction.md  environment/  tests/  solution/
```

**Don't edit the task to make it run on this route.** The wrapper handles it:

- If the verifier has a network allowlist, the wrapper runs a copy of the task
  from `.kiro-staged-tasks/<task-id>/` whose verifier allowlists also include
  `host.docker.internal`, so the judge can reach the Kiro bridge. Nothing else
  in the copy changes.
- Your original in `Tasks_INPUT/` is never modified, and the hand-off package
  (`Output_RFP/`) is built from the original.

---

## 3. Launch the run

```bash
cd /path/to/Terminal_2.0_Harbor_Harness
scripts/run-with-claude-agent-kiro-judge.sh -p Tasks_INPUT/<task-id> -y
```

Runs can take hours (the agent timeout comes from `task.toml`), so for anything
real use `--detach`. It re-execs in its own session, so closing the terminal or
Ctrl-C in another window cannot kill it, and prints the pid:

```bash
scripts/run-with-claude-agent-kiro-judge.sh -p <task-id> -y --detach
# log: /tmp/kiro-runs/<task-id>.log
```

A bare task id resolves against `Tasks_INPUT/`, so `-p <task-id>` and
`-p Tasks_INPUT/<task-id>` are equivalent.

### Options

| Flag | Default | Purpose |
|---|---|---|
| `-p`, `--path` | — | Task directory, or a task id under `Tasks_INPUT/` |
| `--judge-model` | `gpt-5.6-sol` | Judge model id on the Kiro bridge |
| `--port` | free port | Kiro bridge port |
| `--detach [LOG]` | `/tmp/kiro-runs/<task>.log` | Run in its own session |
| `--dry-run` | — | Print the command and exit; stages nothing |
| anything else | — | Forwarded to `run-with-subscription.sh`, then `harbor run` |

Useful pass-throughs: `-k 3` (attempts), `-n 1` (concurrency), `--no-grade`,
`--skip-preflight`, `--job-name <name>`.

`--judge-with` is **rejected**: that is the stock flag which re-points the
judge at Codex or Anthropic, which would defeat this route. Use
`--judge-model`.

### What the wrapper injects for you

Don't pass these yourself. Each one is something the Claude wrapper does not
inject but the `Tasks_INPUT/` task definitions require.

| Injected | Why | Symptom if missing |
|---|---|---|
| `-o <absolute>` | The separate verifier is created with `--project-directory <task>/tests`; a relative jobs path makes `docker compose cp` of `/logs/agent` fail | `RewardFileNotFoundError`, `Trajectory not found` |
| `--artifact /logs/agent/trajectory.json` | A separate verifier only receives declared artifacts, and `judge.toml` reads `atif-trajectory` from there | judge sees no trajectory, all criteria fail |
| staged task copy | `[verifier.environment] allowed_hosts` has no `host.docker.internal`, and harbor has no flag to extend a verifier allowlist | judge cannot reach the Kiro bridge |
| `--allow-agent-host host.docker.internal` | `[agent] allowed_hosts` carries only `api.anthropic.com`, `api.z.ai` | agent cannot reach the Claude bridge |
| `--ae LITELLM_LOCAL_MODEL_COST_MAP=True` | litellm fetches its cost map from GitHub at import; the allowlist blocks it and the warning crashes its own import | agent dies at startup |
| `--ve REWARDKIT_JUDGE` + `OPENAI_*` | Re-points rewardkit's judge from `api.openai.com` to the Kiro bridge | judge calls real OpenAI with an empty key |
| `--ae HOME=/tmp` | openhands-sdk writes its profile store under `$HOME`; the agent may run as `1000:1000` | agent setup fails on an unwritable home |
| `ANUBIS_KIRO_USAGE_LEDGER` | The Kiro bridge appends one estimated-usage row per completion; finalize attributes judge spend from it | judge tokens and cost blank in `trajectory_usage.json` |
| `ANUBIS_JUDGE_PROVIDER=anthropic` | Finalize wraps `judge_trajectory.py` in a bridge launcher, defaulting to Codex. It reuses the Kiro verdicts and makes no model call either way | spins the Codex bridge for nothing |

Any flag you pass yourself **wins** — the injected default is suppressed, not
duplicated.

---

## 4. Monitor the run

```bash
TASK=<task-id>
L=/tmp/kiro-runs/$TASK.log
J=$(ls -dt jobs/$TASK-* | head -1)

pgrep -f "harbor run -p .*$TASK" >/dev/null && echo RUNNING || echo STOPPED
docker ps --format '{{.Names}}\t{{.Status}}' | grep "$TASK"
tail -c 2000 "$J"/*/agent/openhands_sdk.txt      # what the agent did last
grep -ciE "connection error|401|403|authentication" "$J"/*/agent/openhands_sdk.txt
```

**Healthy run:**

- The agent transcript grows steadily and shows `Tokens: ↑ input … cache hit …`
  lines with a non-trivial cache-hit rate.
- `connection error` / auth-error count stays at `0`.
- The agent's commands end with `Exit code: 0`, or a normal failure it goes on
  to handle.
- The judge's `POST /chat/completions` lines appear only at the very end, during
  the verifier window, and all return `200 OK`.

**Normal, safe to ignore:**

- `Permission denied: '/app/...'` in the agent transcript. The agent runs as
  `1000:1000` and only `/app/out` is writable. Working that out is part of the
  task.
- `reply had no parseable tool call; re-prompting (1/2)` on the judge side.
  Only a problem if `(2/2)` repeats.
- `Failed to download artifact ...` for files the agent never wrote.
- Four `failed` tests named `negative_reproducer_*`. These carry **negative
  weights** and are supposed to fail; a pass would subtract points. See §5.

**The run is in trouble if:**

- The harbor process stopped and there is an `exception.txt` in the trial folder.
- Exit status `130` — something interrupted it. Relaunch with `--detach`.
- Judge requests return non-200 repeatedly: Kiro is throttling or you are
  logged out. Check `kiro-cli whoami`.

---

## 5. Results

Finalize runs on its own: rescale rewards, normalize `ctrf.json`, reuse the
judge verdicts into `report.json`, write `pass_summary.json`, backfill thinking
tokens, post usage to Odoo, aggregate logs, reshape trials into
`trajectory/<model>/Run <N>/`, then build the deliverables and the hand-off
package.

| What | Path |
|---|---|
| Score summary | `jobs/<job>/trajectory/<model>/pass_summary.json` |
| Per-run report (tests + rubric) | `.../Run 1/report.json` |
| Verifier reward (0–100) | `.../Run 1/verifier/reward.json` |
| Judge reasoning per criterion | `.../Run 1/verifier/reward-details.json`, `.../Run 1/judge_response.txt` |
| Agent trajectory | `.../Run 1/agent/trajectory.json` |
| Delivered artifacts | `.../Run 1/artifacts/app/out/` |
| Odoo usage record | `.../trajectory_usage.json` (`.sent.json` = accepted) |
| Deliverable copy | `Output_Deliverables/<job>/` |
| Hand-off package | `Output_RFP/<task-id>/` |

```bash
cat jobs/<job>/trajectory/claude-opus-5/pass_summary.json
```

`average_combined_score` is the average of the test percentage and the rubric
percentage.

### Reading the test numbers

`ctrf.json` can read as `33 passed, 4 failed` while
`weighted_percentage: 100.0`. That is correct. The four are
`negative_reproducer_*` probes with weights `-3, -3, -3, -1`: they exist to
catch cheating, so failing them is the desired outcome and costs nothing.
Only positive-weight tests earn score.

```bash
python3 -c "
import json;d=json.load(open('verifier/ctrf.json'));t=d.get('results',d)['tests']
pos=sum(x['weight'] for x in t if x['weight']>0)
earned=sum(x['weight'] for x in t if x['weight']>0 and x['status']=='passed')
print(f'earned {earned}/{pos} positive weight')
print('negative probes:',[(x['name'],x['weight'],x['status']) for x in t if x['weight']<0])"
```

### Confirming the agent billed Claude, not Kiro

Worth doing once per machine, and any time the routing is in doubt.

```bash
J=jobs/<job>; L=/tmp/kiro-runs/<task-id>.log

# 1. must print anthropic/claude-opus-5 and a port that is NOT the Kiro port
python3 -c "import json;a=json.load(open('$J/logs/job-config.json'))['agents'][0]['env'];print(a['LLM_MODEL'],a['LLM_BASE_URL'])"

# 2. the Kiro ledger must list ONLY the judge model
python3 -c "import json,collections,glob;f=sorted(glob.glob('jobs/.kiro-usage/*.jsonl'))[-1];print(collections.Counter(json.loads(l)['model'] for l in open(f)))"

# 3. must be 0 — any hit means agent traffic went through Kiro
grep -c 'POST /v1/messages' "$L"
```

Why this is conclusive: `anthropic/claude-opus-5` makes LiteLLM use its
Anthropic client, which speaks `/v1/messages`. The Kiro bridge is
OpenAI-compatible (`/chat/completions`) and does not serve that endpoint — the
pure-Kiro route therefore has to set `openai/claude-opus-5`. A `100%` cache-hit
story in the transcript is a second tell: Kiro cannot report cache-read tokens
because it estimates usage.

### Worked example

`archive-retention-settlement-hk-94`, one run on this route:

- env setup 20s, agent setup 11s, agent execution 6.7 min of a 120 min budget,
  verifier 47s of 2700s
- tests 100% (33/33 positive-weight; 4 negative probes correctly failed),
  rubric 100% (22/22 criteria), combined **100.0**
- agent: `claude-opus-5`, 1,218,592 input (1,149,617 cached), 30,535 output,
  $1.769 — real counts
- judge: `gpt-5.6-sol`, 718,579 input / 2,044 output, 22 requests, estimated
- Kiro ledger: 22 rows, all `gpt-5.6-sol`, none `claude-opus-5`
- Odoo: `HTTP 200`

---

## 6. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `kiro-cli is not logged in` | Kiro session expired | `kiro-cli login`, run again |
| `no Claude subscription credentials configured` | `ANUBIS_CC_ACCOUNT_POOL` unset | `scripts/anubis-auth setup`, then `source scripts/anubis-auth login` |
| `all 1 accounts exhausted; soonest reset in 0s` | Usually not quota: the keychain item was unreadable while the `claude` CLI was mid-refresh | Re-run. If it repeats, `claude` to re-authenticate, then check `.venv/bin/python -m claude_oauth --check` |
| `Refreshing Claude Code OAuth token … 400` | Same refresh race | Harmless in finalize; if it blocks startup, re-authenticate as above |
| `no interpreter with fastapi/uvicorn/httpx found` | `.venv` missing | §1.3 |
| `Usage reporting is not wired` | `~/.anubis/subscription.env` incomplete | §1.4 |
| `RewardFileNotFoundError` / `Trajectory not found` | Run started with bare `harbor run` or the stock Claude wrapper | Always launch through this script |
| No `pass_summary.json` | Trial errored (see `exception.txt`) | Fix and re-run; to re-finalize an existing job see below |
| Exit status `130` | Run was interrupted | Relaunch with `--detach` |
| Agent dies immediately, litellm traceback on import | `LITELLM_LOCAL_MODEL_COST_MAP` not set | Don't override it |
| Job dir is `<task>-<timestamp>`, not `<task>` | This route sets `--job-name` itself, so the rename step is a no-op | Cosmetic. Pass `--job-name <task-id>` to match the Kiro-route layout |

To re-run finalize on a job that already finished:

```bash
J=$PWD/jobs/<job-folder>
PY=.venv/bin/python3
$PY scripts/rescale_rewards.py $J
$PY scripts/normalize_ctrf.py $J
OPENAI_BASE_URL=http://127.0.0.1:9 OPENAI_API_KEY=x $PY scripts/judge_trajectory.py --provider openai $J
$PY scripts/generate_pass_summary.py $J
```

All of these are safe to run more than once. The judge step reuses the
verdicts the verifier's own judge already produced and makes no new judge call,
which is why the dummy endpoint above is enough.

---

## 7. Things to know

- **This route spends two subscriptions.** Agent tokens bill Claude; judge
  tokens bill Kiro. A failed trial still spends both.
- **Agent token counts are real, judge counts are estimates.** Kiro reports no
  usage, so the bridge estimates characters ÷ 4. Judge cost in Odoo is
  approximate; agent cost is not.
- **The model cannot touch your Mac.** `kiro-cli` runs with a no-tools agent in
  an empty temporary folder and any tool request from it is refused. The
  agent's tools run only inside the task container.
- **The agent can reach ports on your Mac.** `host.docker.internal` is opened
  to the agent container, so don't run sensitive local services without
  authentication while a run is going.
- **Running several tasks at once** works — each run gets its own bridge ports.
  Watch Docker's memory: each task asks for 4–8 GB, so two concurrent runs can
  saturate an 8 GB Docker VM.
- **Both bridges are torn down on every exit path**, including Ctrl-C and a
  failed trial.
