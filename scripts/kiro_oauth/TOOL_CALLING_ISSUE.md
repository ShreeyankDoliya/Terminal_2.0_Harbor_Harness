# Kiro bridge: OpenAI tool calling is not supported (and kiro-cli tools run on the host)

Status: **fixed 2026-10-19** (options A + B below). Found the same day while
checking `run-with-kiro-subscription.sh` for trajectory runs.

What changed:
- `translate.py`: client `tools` / `tool_choice` are written into the system
  section with a `<tool_call>{"name", "arguments"}</tool_call>` protocol. Past
  assistant `tool_calls` and `tool` results are replayed in that format (with
  `tool_call_id`). Model output is parsed back into OpenAI `tool_calls` +
  `finish_reason: "tool_calls"`, for both streaming and non-streaming replies.
  When tools are present, streaming is buffered until the end of the turn.
- `bridge.py`: each request runs in a fresh temp dir containing a no-tools
  kiro-cli agent (`anubis-bridge`), without `--trust-all-tools`. The dir is
  removed afterwards.
- `acp_session.py`: kiro-cli is spawned in that dir, and any
  `session/request_permission` is answered `cancelled`.
- `run-with-kiro-subscription.sh`: `LITELLM_LOCAL_MODEL_COST_MAP=True` for the
  agent (litellm's import crashed when the allowlist blocked its GitHub fetch).
  Tasks with an agent allowlist also need `--allow-agent-host host.docker.internal`.
- Tests: `scripts/tests/test_kiro_translate.py`.

The secondary issues listed below (estimated token usage, no session reuse,
ignored sampling params, 300 s per-turn timeout) are still open.

## Summary

The Kiro bridge (`scripts/kiro_oauth/`) works as a plain text chat proxy. It
does **not** work as the model backend for a tool-using agent such as
`openhands-sdk`:

1. **Tool definitions are dropped.** The OpenAI `tools` / `tool_choice` fields
   in a request are never forwarded to kiro-cli, and no `tool_calls` ever come
   back. The agent's model can't see the agent's tools, so it can't drive the
   task container.
2. **kiro-cli's own tools are live and auto-approved on the host.** Each
   request starts `kiro-cli acp --trust-all-tools` on the host machine, with the
   working directory set to the repo root. The model has kiro-cli's built-in
   shell, file write, AWS and web tools, and they run without any approval
   prompt. If the model uses them during a trajectory, the commands run on the
   **host**, not in the task container.

Result: Kiro trajectories are either inert (the agent never acts) or wrong (the
work happens on the host and the container stays untouched). Either way the
graded result is meaningless. Case 2 can also change or delete files on the
developer's machine.

## What works (verified)

| Check | Result |
|---|---|
| `python -m kiro_oauth --check` | `credentials OK (kiro-cli session: aditya.patelint17@ethara.ai)` |
| `GET /healthz` | `{"status":"healthy"}` |
| Request without the bridge secret | `401` |
| Non-streaming `claude-opus-5`, "Reply with exactly: PONG" | `PONG`, `finish_reason: stop` |
| Streaming `claude-opus-5` | SSE chunks then `data: [DONE]` |
| Non-streaming `gpt-5.6-sol` (judge model) | `PONG` |
| `curl` from a Docker container to `host.docker.internal:<port>/healthz` | `{"status":"healthy"}` |

So the transport, auth, container reachability and the host-side judge path
are all fine. The problem is limited to tool calling and host tool execution.

## Reproduction

```bash
cd scripts
../.venv/bin/python3 -m kiro_oauth.launcher --port 18767 --secret s -- bash -c '
curl -s -X POST $ANUBIS_KIRO_BRIDGE_URL/v1/chat/completions \
  -H "Authorization: Bearer s" -H "content-type: application/json" \
  -d "{\"model\":\"openai/claude-opus-5\",
       \"tools\":[{\"type\":\"function\",\"function\":{\"name\":\"get_time\",
         \"description\":\"Get current time\",
         \"parameters\":{\"type\":\"object\",\"properties\":{}}}}],
       \"messages\":[{\"role\":\"user\",\"content\":\"Call the get_time tool. Do not answer in text.\"}]}"'
```

Expected (OpenAI semantics): `finish_reason: "tool_calls"` and a
`message.tool_calls[0].function.name == "get_time"`.

Actual:

```json
{"choices":[{"message":{"role":"assistant","content":
  "There's no `get_time` tool available to me. My tools are file read/write,
   shell, code search, grep/glob, web search/fetch, knowledge, subagent,
   todo_list, use_aws, introspect, and goal. ... If you want it from the system
   directly, I can run `date` via the shell — say the word."},
  "finish_reason":"stop"}]}
```

The model never saw `get_time`, and it offered to use kiro-cli's own shell
instead. That shell would have run on the host.

## Root cause in the code

### Request side: `tools` never leave the bridge

[`bridge.py` `chat_completions`](bridge.py) reads only `messages`, `model` and
`stream` from the request body. `tools`, `tool_choice`, `temperature`,
`max_tokens` and `stop` are ignored.

[`translate.py` `chat_messages_to_acp_text`](translate.py) (lines 13–47)
flattens the conversation into a single text prompt:

- `assistant` messages keep only `content`. Any `tool_calls` on them are
  dropped, so the model loses the record of the calls it made earlier.
- `tool` messages become `Tool: <content>` with no `tool_call_id` and no tool
  name, so a result can't be matched to the call that produced it.
- Tool schemas are never written into the prompt.

`session/new` is sent with `"mcpServers": []`
([`acp_session.py`](acp_session.py) line 124), so the agent's tools aren't
exposed through MCP either.

### Response side: tool events are discarded

- `acp_chunks_to_openai_stream` (translate.py line 103):
  `# thought / tool_call / unknown - skipped in OpenAI stream for now`.
- `collect_acp_chunks` (lines 122–133) keeps only `text` and `stop`.
- `build_chat_completion` (lines 136–164) never builds `message.tool_calls`.
- `_FINISH_REASON_MAP` maps `tool_use` to `tool_calls`, but nothing in the
  response carries a call to go with it.

### Host execution: kiro-cli's tools are fully trusted

- `ACPSession.__init__` defaults to `trust_all_tools=True`
  ([`acp_session.py`](acp_session.py) line 63), and `start()` appends
  `--trust-all-tools` (lines 89–91).
- The bridge passes `cwd=os.getcwd()`. `run-with-kiro-subscription.sh` runs
  `cd "$_script_dir/.."` before it starts the launcher, so that working
  directory is the **repo root**.
- `_dispatch` (around line 320) notes that permission requests aren't expected
  "with --trust-all-tools". So nothing ever stops a tool call for approval.

kiro-cli's tool use happens inside the `kiro-cli acp` process on the host. The
bridge only sees `tool_call` session updates, and it throws them away. So the
host-side actions are also **invisible** in the trajectory.

## Impact on a trajectory run

`run-with-kiro-subscription.sh` starts `openhands-sdk` with
`LLM_MODEL=openai/claude-opus-5` and `LLM_BASE_URL=<bridge>`. OpenHands sends
its tools (terminal, file editor, finish, …) as OpenAI function tools and
expects `tool_calls` back. One of three things then happens:

| Outcome | When | Effect |
|---|---|---|
| Agent stalls | Model answers in text and OpenHands sees no tool call | No actions in the container; tests fail; looks like a weak model |
| Host side effects | Model uses kiro-cli's shell or file tools | Commands run in the host repo root; the container is untouched; host files may change |
| Partial function | OpenHands falls back to prompt-based tool calling and parses text | Unverified. Depends on OpenHands treating this model as non-native-tool-calling, and the model following that text format |

There is also no clean failure: the bridge returns `200` with
`finish_reason: stop` in every case, so the run looks healthy.

## Secondary issues found in the same code

These don't block on their own but affect correctness or the cost records:

- **Token usage is estimated.** `build_chat_completion` reports
  `len(text) // 4` for prompt and completion tokens, because ACP returns no
  usage. The streaming path reports no usage at all. Trajectory metrics and
  the `trajectory_usage` record posted to Odoo will be approximations.
- **No conversation state.** Each request starts a new `kiro-cli acp` process
  (about 3–4 s startup each time) and replays the whole flattened conversation
  as one user turn. Long agent runs re-send everything on every step, and the
  role structure is reduced to `User:` / `Assistant:` / `Tool:` labels.
- **Sampling parameters are ignored.** `temperature`, `max_tokens`, `stop` and
  `tool_choice` have no effect.
- **Per-prompt timeout is 300 s** (`ACPSession.prompt`, line 169). A long
  model turn fails with a timeout rather than streaming.
- **Hard-coded kiro-cli path.** `ACPSession` defaulted to
  `/opt/homebrew/bin/kiro-cli`. This is **fixed**: `bridge.py` now passes
  `credential_provider.kiro_cli_path`, which honours `KIRO_CLI_PATH`, `PATH`
  and the common install locations.

## Fix options

### A. Safety first (small, do this before any run)

Stop kiro-cli from acting on the host:

- start `kiro-cli acp` **without** `--trust-all-tools` (set
  `trust_all_tools=False` in `bridge.py`), and answer any
  `session/request_permission` with a reject in `_dispatch`;
- or point `--agent` at a kiro-cli agent config with an empty tool list;
- and use a throwaway empty working directory (`tempfile.mkdtemp()`) instead
  of `os.getcwd()`.

This stops host side effects. It does **not** make the agent work.

### B. Make tool calling work (larger)

Emulate OpenAI function calling on top of a text-only model turn:

1. When a request has `tools`, add a system block to the prompt that lists
   each tool's name, description and JSON schema, and tells the model to reply
   with a strict format (for example a fenced `tool_call` JSON block with
   `name` and `arguments`) when it wants to call a tool.
2. In `chat_messages_to_acp_text`, render earlier assistant `tool_calls` and
   `tool` results in that same format, with `tool_call_id` and the tool name,
   so the history makes sense to the model.
3. Parse the model's output. If it contains a tool-call block, return
   `message.tool_calls` (with a generated `id` and the arguments as a JSON
   string) and `finish_reason: "tool_calls"`. Do the same in the streaming path
   (emit `delta.tool_calls`).
4. Keep option A in place, so kiro-cli's built-in tools stay disabled.
5. Add unit tests in `scripts/tests/` for the round trip: tools in → prompt
   text; model text → `tool_calls`; history with tool results → prompt text.

Alternative to B: expose the agent's tools to kiro-cli through
`session/new.mcpServers` with a small MCP server in the bridge that hands each
call back to the HTTP client. This is closer to native, but much harder to
match with OpenAI's stateless request/response model.

### C. Check the OpenHands fallback (cheap, after A)

Run one short task with A applied and see whether `openhands-sdk` falls back to
prompt-based tool calling for this model. If it does, B may be unnecessary for
OpenHands, though other agents would still need it.

## Until this is fixed

Don't use `run-with-kiro-subscription.sh` for trajectories that will be graded
or submitted. Use the Claude subscription path
(`scripts/run-with-subscription.sh` / `scripts/anubis-run`), which proxies the
Anthropic API directly and keeps native tool calling.
