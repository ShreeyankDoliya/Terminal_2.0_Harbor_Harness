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
| `package_rfp_bundles.py` | Python | Build the delivery-ready `Output_RFP/` task bundle with task files, trajectories, usage and verifier evidence | yes |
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

Every argument is passed straight through to `harbor run`; `--agent openhands`
is supplied automatically. Add `--dry-run` to print a redacted command without
running it. The wrapper also declares `/logs/agent/trajectory.json` as a Harbor
artifact. This copies the ATIF transcript into isolated verifier environments,
where RewardKit expects it, without sharing the agent log mount.

Runs launched through `scripts/anubis-run` are wrapped in `caffeinate -dimsu`
on macOS. The assertion lasts only for the run and prevents host sleep from
severing long-lived Bedrock and judge connections. Non-macOS systems continue
to execute the wrapper directly.

When parallel runs share an output root, pending-bundle finalization sweeps are
serialized with an advisory lock in that root. A concurrent wrapper skips its
sweep while another live process holds the lock; stale locks are reclaimed.
This prevents multiple wrappers from rewriting or judging the same historical
bundle while leaving the actual Harbor runs independent.
Set `ANUBIS_SKIP_PRE_SWEEP=1` for explicitly managed lanes to bypass the
historical catch-up pass. A queue that validates and packages its own task can
also set `ANUBIS_SKIP_POST_SWEEP=1`; this prevents an infrastructure failure
from scanning every preserved historical job before the queue rotates to the
next task. The defaults keep both locked sweeps enabled for standalone runs.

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

Defaults injected unless overridden: `--agent openhands`,
`--model claude-opus-5`. With `--judge-with`, the judge provider defaults to
Codex and the model defaults to `gpt-5.6-sol`.

### Judge routing

Two judges run at different times and they are moved together by one setting:

| | in-container rubric judge | host-side trajectory judge |
|---|---|---|
| runs | inside the verifier, during the trial | on the host, after the job |
| wired by | `run-with-subscription.sh` via `--ve` | `finalize_outputs.sh` step 3 |
| selector | `REWARDKIT_JUDGE` | `judge_trajectory.py --model/--provider` |

`ANUBIS_JUDGE_PROVIDER` picks the provider for both:

| value | model | route |
|---|---|---|
| `codex` *(default)*, `openai` | `$ANUBIS_CODEX_JUDGE_MODEL`, else `gpt-5.6-sol` | Codex bridge → `chatgpt.com/backend-api/codex` |
| `anthropic` | `claude-sonnet-4-6` | Claude OAuth bridge → `api.anthropic.com` |

The Codex route needs a live `codex login` (ChatGPT Pro/Team/Enterprise) writing
`~/.codex/auth.json` with `auth_mode: "chatgpt"`. An API-key file is rejected on
purpose — it would be metered, defeating the point. Without it the bridge
preflight fails in about a second with an actionable message, rather than after a
full transcript has been built for every trial.

The wrapper also adds only the detected local Codex bridge hostname or IP to
Harbor's environment baseline. Before Harbor starts, the launcher proves that a
real Docker container can reach the bridge health endpoint. Separate verifier
environments therefore can reach the host bridge without widening their
external allowlist or risking a paid rollout on a broken bridge route.

**Rollback is one line**: `ANUBIS_JUDGE_PROVIDER=anthropic` in
`$ANUBIS_HOME/subscription.env`, or `--judge-provider anthropic` on
`finalize_outputs.sh`. An explicit flag is never overridden by the config file.

When the agent uses the Claude subscription, the launchers nest — Claude
outermost (the agent's bridge), Codex inside it (the judge's), harbor within
both. Bedrock plus Codex skips the unrelated Claude launcher entirely:

```
claude_oauth.launcher --port <cc>  --
  codex_oauth.launcher --port <codex> --
    [env … for the Z.ai agent route, when active]
      harbor run --ve REWARDKIT_JUDGE=gpt-5.6-sol --ve OPENAI_*=…
```

⚠️ Two things to know before trusting a Codex-judged run:

- `gpt-5.6-sol` is **not confirmed against a live account**. A wrong id returns a
  400 the bridge classifies as `BAD_REQUEST` — fatal, never retried. Override with
  `ANUBIS_CODEX_JUDGE_MODEL` without touching code.
- **Prompt caching does not apply.** The Anthropic path splits the judge prompt
  into two `cache_control` blocks; OpenAI has no equivalent, so the transcript is
  re-sent in full per trial. Expect higher judge cost.

`--judge-with MODEL` only affects the Anthropic route; on the Codex route the
model comes from `ANUBIS_CODEX_JUDGE_MODEL` and the wrapper warns if you passed one.

### Model routing

`-m/--model` resolves an alias into a literal model string plus a provider
route. Only the wrapper knows aliases exist; harbor, the pre-flight probe and
the trajectory metadata all see the resolved string.

| `-m` value | resolves to | route |
|---|---|---|
| *(omitted)* | `claude-opus-5` | subscription |
| `opus-5`, `opus5` | `claude-opus-5` | subscription |
| `claude-*`, `anthropic/*` | literal | subscription |
| `glm`, `glm-5.3`, `glm5.3` | `$ANUBIS_GLM_MODEL`, else `glm-5.3` | Z.ai |
| `glm-*`, `zai/*` | literal | Z.ai |
| `bedrock`, `glm/bedrock`, `glm-5.3/bedrock` | `glm-5.3` metadata; `$ANUBIS_BEDROCK_MODEL_ARN` at runtime | AWS Bedrock |
| anything else | — | rejected, exit 2 |

On the Z.ai route the agent reaches `https://api.z.ai/api/anthropic` directly
instead of the subscription bridge, via an `env` wrapper around `harbor` that
also does `env -u CLAUDE_CODE_OAUTH_TOKEN` — a Claude subscription bearer must
never be transmitted to a third party. The bridge still starts, because **the
judge route is independent of the agent route**. With `--judge-with`, Codex is
the default; setting `ANUBIS_JUDGE_PROVIDER=anthropic` sends the rubric judge
through the Claude subscription bridge instead.

The key is resolved from `ANUBIS_ZAI_API_KEY` → `$ANUBIS_HOME/subscription.env`
→ `~/.zai_api_key` (written by `glm login` from the standalone zai-bridge), so a
laptop already set up for that bridge needs no extra configuration. Without a
key the run exits 5 before harbor is invoked.

Pre-flight probes Z.ai first (bad key → exit 4, unserved model string → exit 4,
quota → exit 4) and reports which model actually answered, since Z.ai maps
Claude model names to GLM models server-side. It then probes the *judge* model
against the subscription rather than the GLM string, because the agent never
touches the subscription on this route.

⚠️ `glm-5.3` is unverified against a live Z.ai account — their published Claude
Code docs still list `glm-4.x`. If it is wrong, set `ANUBIS_GLM_MODEL`; the
pre-flight probe turns a wrong string into a one-second error rather than a run
that dies inside the first trial.

#### AWS Bedrock GLM route

The Bedrock aliases are intentionally distinct from `glm`: existing GLM aliases
continue to use Z.ai. Configure the Bedrock route in the machine-local
`~/.anubis/subscription.env` (mode `0600`):

```dotenv
ANUBIS_BEDROCK_API_KEY=<Bedrock API key>
ANUBIS_BEDROCK_MODEL_ARN=arn:aws:bedrock:ap-south-1:<account-id>:application-inference-profile/<profile-id>
ANUBIS_BEDROCK_REGION=ap-south-1
```

Then select it with `-m bedrock` (equivalently `-m glm/bedrock` or
`-m glm-5.3/bedrock`). The wrapper validates the ARN and region before Harbor,
records the durable model label as `glm-5.3`, sets LiteLLM's runtime model to
`bedrock/<ARN>`, forwards the Bedrock bearer only to the agent container, and
adds the exact regional runtime hostname to the task's agent allowlist. It also
forces LiteLLM to use its bundled model-cost map, avoiding import-time network
retries in egress-restricted agent containers. It does not set an
Anthropic-compatible base URL. A no-cost DNS
preflight checks the runtime hostname before a real run; the first actual model
call remains the proof that the profile serves GLM 5.3 through Bedrock Converse
and that the AWS principal has invoke permission.

The route supports `openhands` and `openhands-sdk`. It deliberately rejects
`claude-code` rather than risking provider auto-detection or credential leakage.
`--judge-with` remains independent and uses the configured Codex/Anthropic judge.
Dry runs redact every key, token, and secret assignment.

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
- **Docker Desktop hosts.** The Codex launcher tests
  `host.docker.internal` from a local Harbor sidecar container. If this Docker
  Desktop installation does not publish that DNS name, it uses the Desktop host
  proxy `192.168.65.254`, binds `0.0.0.0`, and verifies `/healthz` from a
  container before Harbor starts. `ANUBIS_CODEX_BRIDGE_HOST_ALIAS` and
  `ANUBIS_CODEX_BRIDGE_BIND` remain explicit overrides.
- **Long judge calls.** After committing early response headers, the Codex
  bridge sends a whitespace keepalive every 5 seconds so Harbor's roughly
  15-second GOST idle timeout cannot reset a slow unary judge response. Override
  the interval with `ANUBIS_CODEX_KEEPALIVE_SEC`; values at or above the proxy
  timeout are unsafe.
- **Network policy.** A task pinned to `network_mode: none` cannot reach the
  bridge. Such tasks must run on the API-key path.
- **Judges are opt-in.** Agent trajectories follow the selected model route
  (subscription, Z.ai, or Bedrock); rewardkit judges keep their existing
  provider routing unless you pass `--judge-with` (see above).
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
| `ANUBIS_ZAI_API_KEY` | `~/.zai_api_key` | Z.ai Coding Plan key for the GLM route |
| `ANUBIS_ZAI_BASE_URL` | `https://api.z.ai/api/anthropic` | Z.ai Anthropic-compatible endpoint |
| `ANUBIS_GLM_MODEL` | `glm-5.3` | Model string the `glm` alias resolves to |
| `ANUBIS_BEDROCK_API_KEY` | — | Bedrock API key for the `bedrock` route (secret) |
| `ANUBIS_BEDROCK_MODEL_ARN` | — | Bedrock application inference-profile ARN |
| `ANUBIS_BEDROCK_REGION` | `ap-south-1` | Region for the profile and runtime endpoint |
| `ANUBIS_JUDGE_PROVIDER` | `codex` | Judge provider: `codex`/`openai` or `anthropic` |
| `ANUBIS_CODEX_JUDGE_MODEL` | `gpt-5.6-sol` | Judge model on the Codex route |
| `ANUBIS_CODEX_BRIDGE_SECRET` | generated per run | Shared secret for the Codex bridge |
| `ANUBIS_CODEX_BRIDGE_PORT` | free port | Pin the Codex bridge port |
| `ANUBIS_CODEX_BRIDGE_HOST_ALIAS` | container-tested | Hostname or IP containers use to reach the Codex bridge |
| `ANUBIS_CODEX_BRIDGE_BIND` | route-dependent | Codex bridge bind address; defaults to `0.0.0.0` when the route uses a host IP |
| `ANUBIS_CODEX_KEEPALIVE_SEC` | `5` | Seconds between response-body keepalives while a slow Codex judge call is pending |
| `ANUBIS_SKIP_PRE_SWEEP` | `0` | Set to `1` only when an external queue manages historical pre-run finalization |
| `ANUBIS_SKIP_POST_SWEEP` | `0` | Set to `1` only when an external queue validates and packages the current task itself |

### Tests

```bash
cd scripts && python -m pytest        # unit tests require no network or subscription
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
