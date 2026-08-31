# Anubis Scripts

This directory contains automation scripts for the Anubis dataset and
evaluation pipeline. Scripts here are invoked by playbooks, CI workflows,
and the scribe pipeline. They are not part of the harness itself (that lives
in `EtharaOrion/anubis-harness`).

## Script Index

| File | Language | Purpose | Present |
|------|----------|---------|---------|
| `anubis-auth` | Bash | Manage this machine's Claude Max subscription credentials (setup/login/logout/status/doctor) | yes |
| `run-with-subscription.sh` | Bash | Run a Harbor pilot with trajectory generation billed to the subscription instead of an API key | yes |
| `claude_oauth/` | Python | The OAuth bridge itself: an Anthropic-compatible proxy that fronts `api.anthropic.com` with the subscription token | yes |
| `bundle_layout.py` | Python | Where the pieces of a job bundle live: resolves runs and job-level files under `trajectory/<model>/`, falling back to older layouts | yes |
| `build_deliverables.py` | Python | Assemble `Output_Deliverables/`: the authored task from `Tasks_INPUT/` nested under `data/`, plus the graded run from `Output/` — no logs at any level, `pass_summary.json` hoisted to `trajectory/` | yes |
| `validate-task.sh` | Bash | Validate a task directory against the data-spec schema before submission | planned |
| `build-task-image.sh` | Bash | Build and smoke-test a task Dockerfile locally | planned |
| `run-calibration.sh` | Bash | Invoke the harness for a calibration trial batch and write results to paper/data/ | planned |
| `render-diagrams.sh` | Bash | Render all Mermaid sources in diagrams/ to paper/figures/ | planned |
| `check-canary.sh` | Bash | Verify canary byte presence in tasks marked canary_present: true | planned |
| `lint-yaml.sh` | Bash | Lint all task.yaml files against the data-spec schema | planned |

Files are added as scripts are written and tested. Do not add placeholder
scripts that do not yet execute correctly.

## Claude Max subscription pathway

Pilot rollouts (`PIPELINE.md`: pass@8 against the pinned solver cohort) normally
bill a metered `ANTHROPIC_API_KEY`. The `claude_oauth/` bridge lets them bill a
**Claude Code Max/Pro subscription** instead.

### How it works

```text
host                                      container (Harbor docker env)
────                                      ─────────────────────────────
run-with-subscription.sh
  └─ python -m claude_oauth.launcher
       ├─ reads the OAuth token from the      harbor run --agent claude-code
       │  macOS Keychain / ~/.claude/          └─ ANTHROPIC_BASE_URL=http://host.docker.internal:<port>
       │  .credentials.json                       ANTHROPIC_API_KEY=<bridge secret>
       ├─ starts the bridge on a free port           │
       │                                             ▼
       │   bridge  ──swaps stub key for OAuth bearer,
       │            adds `anthropic-beta: oauth-2025-04-20`
       │            and the "You are Claude Code" system prefix──▶ api.anthropic.com
       └─ tears the bridge down on exit (including Ctrl-C)
```

The agent is the stock Harbor `claude-code` agent — no harness changes. It picks
the bridge up purely from `ANTHROPIC_BASE_URL` / `ANTHROPIC_API_KEY`, so
trajectories, metrics, and ATIF output are byte-identical in shape to an
API-key run.

### Setup (once per laptop)

```bash
claude                              # sign in with the Max subscription first
scripts/anubis-auth setup           # extract token, generate a bridge secret, install deps
source scripts/anubis-auth login    # load the vars into this shell
scripts/anubis-auth doctor          # verify every prerequisite
```

Credentials live in `~/.anubis/` (chmod 600), never in the repo.

### Running a pilot

```bash
scripts/run-with-subscription.sh \
    --dataset terminal-bench@2.0 \
    --model anthropic/claude-opus-4-1 \
    --n-concurrent 4
```

Every argument is passed straight through to `harbor run`; `--agent claude-code`
is supplied automatically. Add `--dry-run` to print the command without running it.

### Rubric judging on the subscription

For tasks whose verifier runs [`rewardkit`](../packages/rewardkit/),
`--judge-with` routes the LLM judge through the same bridge, so the judge bills
the subscription too:

```bash
scripts/run-with-subscription.sh \
    -p samples/dataset/<task> \
    --judge-with                       # defaults to claude-sonnet-4-6
    # or: --judge-with claude-sonnet-5
```

The wrapper picks the bridge port itself (rather than letting the launcher
choose), then injects three verifier env vars via Harbor's `--ve`:

| Injected | Purpose |
|---|---|
| `REWARDKIT_JUDGE` | Overrides every rubric's `[judge]` field, so one flag re-points all of them |
| `ANTHROPIC_API_BASE` | litellm reads this itself — no harness patch needed |
| `ANTHROPIC_API_KEY` | The bridge secret, so the verifier can authenticate |

Defaults injected unless overridden: `--agent claude-code`,
`--model opus-5` (`claude-opus-5`). Judge default: `claude-sonnet-4-6`.

Two models are selectable by alias, and they take different routes:

| `--model` | Resolves to | Route |
|---|---|---|
| `opus-5` (default) | `claude-opus-5` | Claude OAuth subscription bridge |
| `glm-5.3` | `$ANUBIS_GLM_MODEL` (default `glm-5.3`) | Z.ai Anthropic-compatible endpoint |
| `claude-<x>` | itself | subscription bridge, as before |

GLM is Zhipu, not Anthropic, so it cannot use the OAuth bridge. On that route the
agent talks to Z.ai directly using `ANUBIS_ZAI_API_KEY`, while the bridge stays up
for the judge — which remains on `claude-sonnet-4-6` over the subscription for
both models, so scores stay comparable. Set `ANUBIS_ZAI_API_KEY` in
`~/.anubis/subscription.env`; the run fails fast if it is missing.

`ANUBIS_GLM_MODEL` exists because Z.ai's published Claude Code docs still list
`glm-4.7` — if `glm-5.3` is not the string your account accepts, correct it in
config rather than in the script.

Caveats:

- **Only affects rubric tasks.** A task graded by pytest or a hash ignores the
  flag entirely — none of the current `samples/dataset/` tasks carry rubrics.
- **The verifier needs egress.** `rewardkit` is fetched with `uvx` and the judge
  call goes out over HTTP, so the task needs `network_mode = "public"` under
  `[verifier.environment]`.
- **Do not set `REWARDKIT_FORCE_OAUTH`.** It makes rewardkit send a raw OAuth
  token instead of the bridge secret, which the bridge rejects — every criterion
  would score zero. The wrapper unsets it and warns.
- **Model ids must exist.** `claude-sonnet-4-7` does not (verified 404 against
  the live API); the Sonnet line went 4.5 → 4.6 → 5. Only Opus has a 4.7.

### Multiple accounts

The bridge rotates across a pool when one account hits its cap, which is what
makes sustained pass@8 batches viable:

```bash
scripts/anubis-auth add account_b   # after signing in as the second account
```

### Operational notes

- **Bridge secret.** The bridge refuses any request that does not present it
  (`x-api-key`, `Authorization: Bearer`, or `x-anubis-bridge-secret`). Without
  it, any local process could spend the subscription.
- **Linux hosts.** `host.docker.internal` is not populated by Harbor's compose
  files, so the launcher binds `0.0.0.0` and resolves the Docker bridge gateway
  instead. If a trial cannot connect, set `ANUBIS_CC_BRIDGE_HOST_ALIAS` to a host
  IP reachable from containers.
- **Network policy.** A task pinned to `network_mode: none` cannot reach the
  bridge. Such tasks must run on the API-key path.
- **Judges are opt-in.** Agent trajectories always route through the
  subscription; rewardkit judges keep their existing Bedrock/API-key routing
  unless you pass `--judge-with` (see above).
- **Not ported from WildClawBench:** `recovery.py` (dead code there — the bridge
  already retries 429/529 inline and rotates accounts) and the containerized
  `cc-bridge` image (Harbor manages its own compose project, so the bridge runs
  on the host).

### Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `ANUBIS_CC_ACCOUNT_POOL` | — | Colon-separated credential files the bridge rotates across |
| `ANUBIS_CC_BRIDGE_SECRET` | generated per run | Shared secret every client must present |
| `ANUBIS_CC_BRIDGE_BIND` | `127.0.0.1` (macOS), `0.0.0.0` (Linux) | Bridge bind address |
| `ANUBIS_CC_BRIDGE_PORT` | free port | Pin the bridge port |
| `ANUBIS_CC_BRIDGE_HOST_ALIAS` | auto-detected | Hostname containers use to reach the bridge |
| `ANUBIS_CC_UPSTREAM` | `https://api.anthropic.com` | Upstream endpoint |
| `ANUBIS_HOME` | `~/.anubis` | Where credentials and config live |
| `HARBOR_BIN` | auto-detected | Path to the `harbor` executable |

### Tests

```bash
cd scripts && python -m pytest        # 98 passed, 1 skipped — no network or subscription needed
```

The skipped one is `tests/test_harbor_integration.py`, which asserts that
Harbor's stock `claude-code` agent really does forward `ANTHROPIC_BASE_URL` /
`ANTHROPIC_API_KEY` into the task container — the single contract this pathway
depends on. It needs Harbor importable, so run it from the harness project:

```bash
cd harness && PYTHONPATH=../scripts .venv/bin/python -m pytest \
    ../scripts/tests/test_harbor_integration.py -q
```

## Requirements

- All scripts must be POSIX-compatible Bash (shebang `#!/usr/bin/env bash`).
  The one exception is `claude_oauth/`, a Python package: the bridge is an HTTP
  proxy and cannot reasonably be Bash. It is invoked only through the two Bash
  entry points above.
- All scripts must exit 0 on success and non-zero on any failure.
- All scripts must be idempotent where possible.
- No script may write to `requirements/`, `research/`, `memory/`, `trinity/`,
  or `.agents/`. Those directories are protected.
- No script may commit, push, or modify git history.

## Usage

Scripts are designed to be run from the repository root:

```bash
bash scripts/validate-task.sh path/to/task-directory
bash scripts/build-task-image.sh path/to/task-directory
bash scripts/lint-yaml.sh
```

## Ownership

Scripts are owned by `@Ethara-Ai/engineering`. Changes require review from
that team. See `.github/CODEOWNERS`.
