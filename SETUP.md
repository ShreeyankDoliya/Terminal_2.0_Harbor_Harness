# Setup — from a fresh clone to usage showing up in Odoo

For a colleague setting this harness up on their own machine. Following this
end to end gets you: runs that execute locally under **your own** Claude Max
subscription, graded output bundles on disk, and each run's token/cost record
posted to the Odoo usage endpoint.

Everything here is per-person. Credentials are never shared — you log in with
your own Claude account and the harness spends your subscription, not someone
else's.

---

## 0. Prerequisites

| Need | Check | Install |
|---|---|---|
| Docker, running | `docker info` | Docker Desktop (macOS/Windows) or Docker Engine (Linux) |
| `uv` | `uv --version` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| Python 3.11+ | `python3 --version` | system package / `uv python install 3.13` |
| A Claude Max subscription | you can run `claude` and it's logged in | — |
| `git` | `git --version` | — |

Docker must be **running**, not just installed — the harness builds and runs a
container per trial.

---

## 1. Clone and install

```bash
git clone <repo>
cd <repo-dir>

uv tool install harbor        # the run engine; puts `harbor` on PATH
uv sync --extra headroom      # project deps + context compression
```

Verify:

```bash
harbor --version              # expect 0.20.0 or newer
which harbor                  # expect ~/.local/bin/harbor
```

---

## 2. Put the config in place — **order matters**

The config template is sent to you separately (Slack) — it is not always in
the clone, because `.gitignore` excludes `.env.*` files. Save it wherever you
like, then copy it into place:

```bash
mkdir -p ~/.anubis

# the template ships in the repo:
cp scripts/subscription.env.template ~/.anubis/subscription.env

# if you were sent it on Slack, use wherever you saved it:
cp ~/Downloads/subscription.env.template ~/.anubis/subscription.env
```

Confirm it landed before continuing — the rest of the setup depends on it:

```bash
grep ANUBIS_PROJECT_ID ~/.anubis/subscription.env    # expect: ANUBIS_PROJECT_ID=ANUBIS
```

Do this **before** step 3. `anubis-auth setup` appends your credentials to
that same file — if you copy the template afterwards you wipe them out and
have to run setup again.

Then open `~/.anubis/subscription.env` and confirm the attribution block
matches what Odoo expects:

```bash
ANUBIS_PROJECT_ID=ANUBIS        # must match the Odoo project record exactly, including case
ANUBIS_PROJECT_TYPE=technical
ANUBIS_TEAM_TYPE=projects
ANUBIS_BUDGET_TYPE=rfp
ANUBIS_RFP_SUB_TYPE=testing
```

These are validated before every run. `scripts/preflight_usage.py` checks that
each field is present and holds a value Odoo accepts, and that the endpoint
answers; `run-with-subscription.sh` refuses to start a trajectory if it does
not pass. There is no bypass flag — a run whose cost cannot be attributed is
not worth the quota it would spend.

To check the wiring on its own, without starting anything:

```bash
scripts/preflight_usage.py            # full check, contacts the endpoint
scripts/preflight_usage.py --no-probe # configuration only, works offline
```

A `--dry-run` reports the same result but does not block, so it is also a safe
way to inspect the wiring.

---

## 3. Authenticate and build the bridge venv

```bash
scripts/anubis-auth setup
```

This one command does four things:

1. reads your Claude OAuth token from your OS credential store (macOS Keychain:
   `Claude Code-credentials`) and writes it to `~/.anubis/oauth_pool/account_a.json`
   (chmod 600),
2. generates a local `ANUBIS_CC_BRIDGE_SECRET` — only clients holding it can
   spend your subscription through the bridge,
3. creates **`scripts/.venv`** and installs `fastapi`, `uvicorn`, `httpx`,
   `pydantic` — the local OAuth bridge needs these,
4. leaves any values already in `subscription.env` untouched.

**`scripts/.venv` is per-clone, not per-machine.** If you clone the repo a
second time somewhere else, run `setup` again in the new clone or every run
will abort with `the bridge needs fastapi/uvicorn/httpx`.

You do **not** need to run `source scripts/anubis-auth login` — `anubis-run`
sources it internally.

Verify everything at once:

```bash
scripts/anubis-auth doctor
```

Expect all green: python version, bridge deps present, docker daemon reachable,
harbor found, config found, credential pool loaded, `doctor: all checks passed`.

---

## 4. Run a task

```bash
scripts/anubis-run --list                    # what's runnable
scripts/anubis-run telemetry-codec-recovery  # pass@1
scripts/anubis-run telemetry-codec-recovery 2   # pass@2
```

Watch live from another terminal with `scripts/tail_run.sh`.

Expect **30–60 minutes** for a hard task. The startup sequence, in order:
quota pre-flight → bridge starts → image build → claude-code installs in the
container (~8 min, which is why the setup budget is 3×360s) → agent runs →
verifier → rubric judge → finalize → deliverables.

---

## 5. What you get

```
Output/<task-name>/                                  # renamed from <task>-pass1 when it finishes
├── logs/                                            # flat mirror for grep/archiving
│   ├── INDEX.md  finalize.log  job.log  wrapper.log
│   └── job-config.json  job-lock.json  job-result.json  pass-summary.json
└── trajectory/<model>/
    ├── pass_summary.json                            # the headline scores
    ├── config.json  lock.json  result.json  job.log
    ├── trajectory_usage.json                        # the Odoo record
    ├── trajectory_usage.sent.json                   # written only after a 200
    └── Run N/
        ├── report.json                              # per-test + per-rubric detail
        ├── judge_response.txt                       # raw rubric judgement
        ├── trial.log  config.json  lock.json  result.json
        ├── agent/  claude-code.txt, trajectory.json, sessions/
        ├── artifacts/  manifest.json + the files the agent produced
        └── verifier/  ctrf.json, reward.json, reward_raw.json, test-stdout.txt

Output_RFP/<task-name>/trajectories/<model>/          # delivery-ready task + run evidence
```

Scores live in `pass_summary.json`. Each run's combined score is 90% of its
test percentage plus 10% of its rubric percentage:

```json
{
  "average_test_weights_percentage": 41.94,
  "average_rubric_weights_percentage": 100.0,
  "average_combined_score": 47.75
}
```

Tests are deterministic — the same artifacts always score the same. The rubric
is judged by an LLM. Two runs of the same task legitimately differ because the
agent writes different code each time.

---

## 6. Confirm Odoo received it

Reporting is automatic and gated on exactly one variable:

```bash
# finalize_outputs.sh:179
if [ -n "${ANUBIS_USAGE_API_URL:-}" ]; then _USAGE_ARGS+=(--post)
```

Set → every finished run POSTs. Empty → the record is still written to
`trajectory_usage.json`, just not sent, and you can submit it later.

Success looks like this at the end of a run:

```
[build_trajectory_usage] POST https://.../trajectory_usage/create "HTTP/1.1 200 OK"
[build_trajectory_usage] <trial>: accepted (HTTP 200)
```

and a `trajectory_usage.sent.json` receipt appears in the bundle. **No receipt
file = it did not land.**

Check or retry without burning another run:

```bash
# show exactly what would be sent, credential redacted, sends nothing
scripts/build_trajectory_usage.py Output/<task-name> --dry-run-post

# actually send it
scripts/build_trajectory_usage.py Output/<task-name> --post
```

`--post` is safe to re-run over old bundles: anything already accepted is
skipped via the receipt file. Avoid `--resend` unless you know the endpoint is
idempotent — it bypasses that guard and duplicates records.

---

## 7. Troubleshooting

Every one of these was hit during real setup.

**`the bridge needs fastapi/uvicorn/httpx, which are not importable`**
`scripts/.venv` is missing in this clone. Run `scripts/anubis-auth setup`.

**`FileExistsError: Job directory ... already exists and cannot be resumed`**
A previous attempt left the directory behind. Harbor will not reuse it. Move it
aside and relaunch:
```bash
mv Output/<task>-pass1 Output/.failed-<task>-$(date +%H%M%S)
```

**`API Error: 529 Overloaded`, trial errors out**
Transient Anthropic overload, not your setup. The bundle will say
`INTEGRITY: 1 trial(s) errored and recorded a bogus 0.0` — that score is not
real. Move the job dir aside and re-run.

**`network_mode='no-network' is not supported by EnvironmentType.DOCKER`**
Tasks with `allow_internet = false` need Docker to enforce network isolation,
which Harbor probes for by running a small Alpine container. If that probe
image has not been pulled yet, the probe fails and the task is rejected.
Re-running after the image is cached clears it. If it persists on macOS, the
Docker Desktop kernel lacks the required nftables support — run on Linux.

**`400 ... 'task_id' cannot be empty`**
The trial errored before producing a trajectory, so the record is blank. Fix
the underlying trial failure; the usage record is a symptom, not the cause.

**`400 ... column "phase_number" ... does not exist`**
Server-side, not yours. The Odoo module was deployed with a new field but
without a module upgrade, so the ORM's INSERT references a column the table
lacks. Fix on the Odoo host:
```bash
odoo-bin -c <config> -d <database> -u ethara_project --stop-after-init
# then restart the service
```
Until that is done, every run ends in `1 record(s) failed to send`. **Grading is
unaffected** — finalize says so explicitly. Re-send afterwards with `--post`.

**`0 deliverable(s) written`**
The run did not finalize (no `pass_summary.json`), usually because the trial
errored. Deliverables are only built from complete bundles.

---

## 8. Security notes

- **Never share `~/.anubis/subscription.env`.** It holds
  `ANUBIS_CC_ACCOUNT_POOL` and `ANUBIS_CC_BRIDGE_SECRET`, which carry
  `sk-ant-oat01-...` OAuth credentials. Anyone holding them can spend your
  subscription. Share `subscription.env.template` instead.
- The file lives in `$HOME`, not the repo, so it can never be committed by
  accident. It is also shared across every clone on the machine — configure
  once, and only `scripts/.venv` needs repeating per clone.
- `ANUBIS_USAGE_AUTH_VALUE` is currently empty because the staging endpoint
  accepts unauthenticated writes. That is a property of staging, not a design
  choice — set a credential as soon as the endpoint requires one.
- `ANUBIS_USAGE_API_URL` points at **staging**. Do not point it at production
  without checking with whoever owns the endpoint.
