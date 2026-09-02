#!/usr/bin/env python3
"""LLM-judge Harbor trial trajectories against task rubrics.

For each trial under ``<jobs_dir>/``, calls the judge model (default
``claude-sonnet-4-6``) via the OAuth bridge (reads ``ANTHROPIC_BASE_URL`` and
``ANTHROPIC_API_KEY`` from env) with a prompt built from the task's
``instruction.md``, ``tests/rubric.json``, and the trial's
``agent/trajectory.json`` and ``verifier/ctrf.json``. Writes ``report.json``
into each trial dir matching the schema at
``Alejandro_Rios_01_GPT_5_6_Input/trajectories/glassy_lagoon/run_1/report.json``.

Skips trials that already have a ``report.json`` unless ``--force`` is passed.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import httpx


JUDGE_SYSTEM_PROMPT = (
    "You are a thorough language model serving as a grader of another language model. "
    "You will be given a task description, the agent's full conversation log, any output "
    "files the agent produced, and a rubric for grading.\n\n"
    "Review the task description enclosed between <question> and </question> tags. "
    "Review the agent's conversation log enclosed between <agent_conversation> and "
    "</agent_conversation> tags. It shows every tool call the agent made and the responses "
    "it received, plus the agent's own reasoning and messages. The conversation ends with "
    "either [FINAL ASSISTANT MESSAGE] or [SUBMIT TOOL OUTPUT]. Tool call arguments appear "
    "in [Tool Call: ...] entries.\n\n"
    "Review the output files enclosed between <output_files> and </output_files> tags. "
    "These are files the agent's decoder or script wrote.\n\n"
    "For each rubric criterion, determine what type of evidence is needed and check it:\n"
    "  * Action criteria (e.g., 'the agent probed the field captures') -- verify via "
    "presence of a matching tool call plus a successful response.\n"
    "  * File content criteria -- check the output_files section.\n"
    "  * Response criteria -- check the FINAL ASSISTANT MESSAGE.\n\n"
    "Be thorough. Cite specific evidence (line numbers, tool names, file names) when "
    "writing your rationale.\n\n"
    "The only possible judgments are 'Yes' and 'No'; 'N/A' or other judgments are not "
    "allowed. Even if the criterion is ambiguous, unintelligible or does not apply, the "
    "default judgment should be 'No' instead of 'N/A'.\n\n"
    "Note: if the rubric item is negatively-phrased, like 'The agent sent duplicate "
    "messages', then Satisfied should be Yes if the agent sent duplicate messages, and No "
    "if the agent did not.\n\n"
    "Your answer must be a numbered list enclosed between <judgment> and </judgment> tags. "
    "There must be exactly one verdict per rubric criterion. Each verdict has the exact "
    "form:\n\n"
    "  N. <verbatim criterion text> [[RATIONALE: <one to three sentences>]] "
    "[[SATISFIED: Yes|No]] [[TRUNCATION_AFFECTED: Yes|No]]\n\n"
    "TRUNCATION_AFFECTED should be Yes only when you had to truncate the transcript and "
    "that truncation made you uncertain of the verdict."
)


# The user turn is split so Anthropic prompt caching has a stable prefix.
#
# WHY THE RUBRIC MOVED AHEAD OF THE TRANSCRIPT
# --------------------------------------------
# Caching only applies to a prefix, and only the leading blocks that are byte
# identical across calls can be cached. Across the K trials of a pass@K run the
# task description and rubric are identical; the transcript and output files
# are not. With the transcript second (the original order) the rubric sat
# *behind* the one varying block, so the largest reusable chunk — ~1.1K tokens
# — could never be cached, and what remained in front of it was the ~0.5K
# system prompt, under Anthropic's 1024-token minimum. The result was a
# permanently uncacheable judge call: cache_creation and cache_read both zero.
#
# Reordered, the cacheable prefix is system + question + rubric (~1.7K tokens),
# which clears the minimum. Run 1 pays a cache write at 1.25x; every later run
# in the same job reads it at 0.1x, seconds later and well inside the 5-minute
# TTL, since judge_trajectory grades all trials in one process.
#
# The two halves concatenate to the same content the single template produced —
# only the order changed.
JUDGE_USER_STATIC_TEMPLATE = (
    "<question>\n{task_description}\n</question>\n\n"
    "RUBRIC ({n_criteria} criteria -- produce one verdict per item, in this order):\n"
    "{rubrics_block}"
)

JUDGE_USER_VARIABLE_TEMPLATE = (
    "\n\n<agent_conversation>\n{transcript}\n</agent_conversation>\n\n"
    "<output_files>\n{output_files}\n</output_files>\n\n"
    "Now produce the <judgment>...</judgment> block with exactly {n_criteria} verdicts in "
    "the format specified by the system prompt."
)

#: Retained so anything reading the whole prompt (or diffing it) still can.
#: The request itself is built from the two halves above.
JUDGE_USER_TEMPLATE = JUDGE_USER_STATIC_TEMPLATE + JUDGE_USER_VARIABLE_TEMPLATE


def build_judge_user_blocks(
    *,
    task_description: str,
    transcript: str,
    output_files: str,
    n_criteria: int,
    rubrics_block: str,
) -> list[dict[str, Any]]:
    """The judge's user turn as two content blocks, the first cacheable.

    Block 1 (question + rubric) is identical for every trial of a task, so it
    carries the ``cache_control`` breakpoint. Anthropic caches the whole prefix
    up to and including it — the system prompt too — and block 2 (transcript +
    output files) stays outside the cache because it differs per trial.

    A prefix under Anthropic's 1024-token minimum is simply not cached; the
    marker is ignored and the call proceeds normally. So a task with a short
    instruction and rubric costs nothing extra, it just reports zero cache
    tokens, exactly as before this change.
    """
    return [
        {
            "type": "text",
            "text": JUDGE_USER_STATIC_TEMPLATE.format(
                task_description=task_description,
                n_criteria=n_criteria,
                rubrics_block=rubrics_block,
            ),
            "cache_control": {"type": "ephemeral"},
        },
        {
            "type": "text",
            "text": JUDGE_USER_VARIABLE_TEMPLATE.format(
                transcript=transcript,
                output_files=output_files,
                n_criteria=n_criteria,
            ),
            # Second breakpoint, covering this trial's own transcript.
            #
            # With only the first breakpoint, a later trial reports
            # cache_read > 0 but cache_creation == 0: it reuses the shared
            # prefix and writes nothing, because its transcript sits outside
            # any cached region. Marking this block too means every call after
            # the first both READS the shared prefix and WRITES its own
            # transcript, so neither cache column is zero.
            #
            # COST: a trial's transcript is unique, so this write is billed at
            # 1.25x and no later request ever reads it back — roughly +0.25x on
            # ~800 tokens per trial (a fraction of a cent). Accepted
            # deliberately for complete cache accounting on every row.
            #
            # Two breakpoints total, against Anthropic's limit of four.
            "cache_control": {"type": "ephemeral"},
        },
    ]


VERDICT_RE = re.compile(
    r"^\s*(\d+)\.\s+(.+?)\s*"
    r"\[\[RATIONALE:\s*(.*?)\]\]\s*"
    r"\[\[SATISFIED:\s*(Yes|No)\]\]\s*"
    r"\[\[TRUNCATION_AFFECTED:\s*(Yes|No)\]\]",
    re.IGNORECASE | re.DOTALL,
)



RESERVED_DIRS = {"trajectory", "logs", ".sources"}


def _discover_trials(job_dir, matches):
    """Find trial dirs in BOTH layouts a bundle can be in.

    reshape_trajectories.py relocates <job>/<task>__<hash>/ into
    <job>/trajectory/Run <N>/ after the first finalize pass, so any re-run of
    finalize must search both or it silently grades nothing.
    """
    found = []
    seen = set()

    def _add(p):
        if not p.is_dir() or not matches(p):
            return
        resolved = p.resolve()
        if resolved in seen:
            return
        seen.add(resolved)
        found.append(p)

    for p in sorted(job_dir.iterdir()):
        if p.name not in RESERVED_DIRS:
            _add(p)

    trajectory = job_dir / "trajectory"
    if trajectory.is_dir():
        for p in sorted(trajectory.iterdir()):
            # Two shapes: the older trajectory/Run <N>/, and the current
            # trajectory/<model>/Run <N>/. Descending one extra level covers
            # both, and _add() ignores anything that is not a trial.
            _add(p)
            if p.is_dir():
                for q in sorted(p.iterdir()):
                    _add(q)

    return found

def _clip(text: str, cap: int) -> str:
    """Clip to ``cap`` chars keeping both ends.

    Tool output puts its conclusion last -- ``echo IDEMPOTENT``, a final
    ``match: True`` -- so head-only truncation keeps the setup and discards
    the answer the rubric asks about. Splitting the budget across both ends
    preserves the command that ran and the verdict it produced.
    """
    if len(text) <= cap:
        return text
    head = cap // 2
    tail = cap - head
    return f"{text[:head]}\n...[{len(text) - cap} chars elided]...\n{text[-tail:]}"


def _render_steps(steps: list, last_agent_idx: int, item_cap: int) -> list[str]:
    """One pass over the trajectory at a fixed per-item budget.

    Emits, per step: the agent's prose, then each tool call paired with its
    own result. Pairing is by ``tool_call_id`` -> ``observation.results[]
    .source_call_id`` rather than by position, so a step issuing several
    calls attributes each result to the call that produced it.
    """
    lines: list[str] = []
    for i, step in enumerate(steps):
        source = step.get("source", "?")
        message = step.get("message", "") or ""
        extra = step.get("extra") or {}

        # isinstance, not `or {}`: a non-dict observation (a bare string in a
        # malformed trajectory) passes the truthiness guard and then raises
        # AttributeError on .get, crashing grading mid-run. Grading must degrade
        # on bad input, never abort the job.
        _observation = step.get("observation")
        results = {
            r.get("source_call_id"): r
            for r in ((_observation.get("results") or []) if isinstance(_observation, dict) else [])
            if isinstance(r, dict)
        }

        # A legacy "tool" step carries its payload in `message`; the branch
        # below renders it as a result. Emitting it here too would duplicate
        # every legacy tool result in the transcript.
        if message and source != "tool":
            prefix = source.upper()
            if i == last_agent_idx and source == "agent":
                prefix = "FINAL ASSISTANT MESSAGE"
            lines.append(f"[{prefix}] {message}")

        # Pre-ATIF-v1.7 shapes. No trajectory on disk still uses either, but
        # they cost nothing to keep and this reader has already been wrong
        # once about which shape it would be handed.
        if source == "agent" and extra.get("kind") == "tool_use":
            args_str = json.dumps(extra.get("tool_args", {}), default=str)
            lines.append(
                f"[Tool Call: {extra.get('tool_name', '?')}] {_clip(args_str, item_cap)}"
            )
        elif source == "tool" and message:
            lines.append(f"[Tool Result] {_clip(message, item_cap)}")

        for call in step.get("tool_calls") or []:
            if not isinstance(call, dict):
                continue
            args_str = json.dumps(call.get("arguments", {}), default=str)
            lines.append(
                f"[Tool Call: {call.get('function_name', '?')}] {_clip(args_str, item_cap)}"
            )
            result = results.get(call.get("tool_call_id"))
            if result is None:
                continue
            content = result.get("content")
            if not isinstance(content, str):
                content = json.dumps(content, default=str)
            lines.append(f"[Tool Result] {_clip(content, item_cap)}")

    return lines


#: Bounded by default; unlimited is opt-in.
#:
#: These defaulted to unlimited on the reasoning that clipping is silent: the
#: judge is promised "every tool call the agent made and the responses it
#: received" and told to answer ``No`` when evidence is absent, so a clipped
#: item yields a confident wrong verdict rather than a warning, and a forgotten
#: export could quietly change what a score means.
#:
#: That reasoning holds for what clipping costs. What it missed is what an
#: unbounded request costs: the body grows with the run -- artifact-heavy trials
#: were measured at ~15.7M characters, roughly 3.9M tokens -- and the API
#: rate-limits it. The judge then fails outright after ``max_retries``, so
#: report.json and pass_summary.json are never written and the trial has no
#: rubric score at all. An unusable score is worse than a clipped one, and it
#: fails at finalize, long after the agent phase has been paid for.
#:
#: The values below are the ones every historical score was produced under, so
#: bounding is the comparable baseline rather than a deviation from it. They
#: are defaults, not policy: export any of the three to widen or narrow a run,
#: and ``ANUBIS_JUDGE_*=1000000000`` restores fully unlimited behaviour.
#:
#: Lowering ``ANUBIS_JUDGE_MAX_CHARS`` alone is the trap: the open rung then
#: overflows and the ladder falls through to 1500, which clips harder than the
#: 2000 default does. Move the two together.
_NO_LIMIT = 1_000_000_000

#: Restored defaults. See the note above before changing one in isolation.
_DEFAULT_ITEM_CAP = 2000
_DEFAULT_MAX_CHARS = 200_000
_DEFAULT_FILE_BYTES = 32_000

_ITEM_CAP_OPEN = int(os.environ.get("ANUBIS_JUDGE_ITEM_CAP", _DEFAULT_ITEM_CAP))
_MAX_CHARS = int(os.environ.get("ANUBIS_JUDGE_MAX_CHARS", _DEFAULT_MAX_CHARS))
_FILE_BYTES = int(os.environ.get("ANUBIS_JUDGE_FILE_BYTES", _DEFAULT_FILE_BYTES))

#: Per-item budgets tried in order. The first that fits ``max_chars`` wins.
_ITEM_CAPS = (_ITEM_CAP_OPEN, 1500, 1200, 900, 700, 500, 350, 200)


def build_transcript(trajectory: dict, max_chars: int | None = None) -> str:
    """Render a trajectory as the ``<agent_conversation>`` block for the judge.

    The judge's system prompt promises it "every tool call the agent made and
    the responses it received", and instructs it to answer ``No`` when the
    evidence for a criterion is absent. So anything dropped here does not
    surface as a warning -- it surfaces as a wrong verdict that costs the
    criterion its full weight.

    That makes *which* material is dropped under pressure the important
    decision. Rather than let an over-budget transcript take a single cut
    through its middle -- which removes whole calls, and removes them from
    one arbitrary region of the run -- the per-item budget is tightened until
    the whole thing fits. Every call and every result stays present; long
    ones simply get terser. The blunt cut remains only as a floor, for a
    trajectory that will not fit even at the tightest setting.
    """
    steps = trajectory.get("steps") or []
    if not isinstance(steps, list):
        return ""

    last_agent_idx = -1
    for i, step in enumerate(steps):
        if isinstance(step, dict) and step.get("source") == "agent":
            last_agent_idx = i
    steps = [s for s in steps if isinstance(s, dict)]

    if max_chars is None:
        max_chars = _MAX_CHARS

    text = ""
    for item_cap in _ITEM_CAPS:
        text = "\n\n".join(_render_steps(steps, last_agent_idx, item_cap))
        if len(text) <= max_chars:
            return text

    head = max_chars // 2 - 200
    return text[:head] + "\n\n... [transcript truncated] ...\n\n" + text[-head:]


def collect_output_files(trial_dir: Path, max_bytes: int | None = None) -> str:
    if max_bytes is None:
        max_bytes = _FILE_BYTES
    artifacts_dir = trial_dir / "artifacts"
    if not artifacts_dir.exists():
        return "(no artifacts)"
    parts: list[str] = []
    for path in sorted(artifacts_dir.rglob("*")):
        if not path.is_file() or path.name == "manifest.json":
            continue
        try:
            content = path.read_text(errors="replace")
        except Exception:
            continue
        rel = path.relative_to(artifacts_dir)
        if len(content) > max_bytes:
            content = content[:max_bytes] + "\n... [file truncated] ..."
        parts.append(f"--- {rel} ---\n{content}")
    return "\n\n".join(parts) if parts else "(no readable artifacts)"


def build_rubrics_block(rubrics: list[dict]) -> str:
    lines: list[str] = []
    for r in rubrics:
        polarity = (
            "POSITIVE"
            if r.get("is_positive", True)
            else "NEGATIVE (SATISFIED=Yes means the bad behavior happened)"
        )
        lines.append(
            f"{r['number']}. [{r.get('importance', '?')}, weight={r.get('score', '?')}, {polarity}]\n"
            f"    {r['criterion']}"
        )
    return "\n\n".join(lines)


def parse_verdicts(response_text: str, rubrics: list[dict]) -> list[dict]:
    m = re.search(r"<judgment>\s*(.*?)\s*</judgment>", response_text, re.DOTALL | re.IGNORECASE)
    body = m.group(1) if m else response_text

    chunks: list[str] = []
    current = ""
    for line in body.splitlines():
        if re.match(r"^\s*\d+\.\s+", line):
            if current.strip():
                chunks.append(current)
            current = line
        else:
            current += "\n" + line
    if current.strip():
        chunks.append(current)

    verdicts: list[dict] = []
    for chunk in chunks:
        vm = VERDICT_RE.search(chunk)
        if not vm:
            continue
        verdicts.append(
            {
                "number_in_response": int(vm.group(1)),
                "criterion_verbatim": vm.group(2).strip(),
                "rationale": vm.group(3).strip(),
                "satisfied": vm.group(4).capitalize() == "Yes",
                "truncation_affected": vm.group(5).capitalize() == "Yes",
            }
        )

    if len(verdicts) != len(rubrics):
        raise RuntimeError(
            f"Judge returned {len(verdicts)} verdicts but rubric has {len(rubrics)} items. "
            f"Raw response saved to judge_response.txt for inspection."
        )
    return verdicts


def _blocks_to_text(user_prompt: Any) -> str:
    """Flatten Anthropic content blocks to plain text for an OpenAI-shaped call.

    ``build_judge_user_blocks`` returns a list of blocks so the Anthropic path can
    place a cache breakpoint. OpenAI's chat/completions takes a single string, so
    the blocks are concatenated. Non-text blocks are skipped rather than
    stringified -- a repr of an image block is noise to a judge, not evidence.
    """
    if isinstance(user_prompt, str):
        return user_prompt
    if not isinstance(user_prompt, list):
        return str(user_prompt)
    parts: list[str] = []
    for block in user_prompt:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type") == "text":
            parts.append(block.get("text", ""))
    return "\n".join(p for p in parts if p)


def _openai_usage_to_anthropic(u: dict) -> dict:
    """Normalise OpenAI usage into the key names the rest of the harness reads.

    ``build_trajectory_usage.build_judge_lines`` reads input_tokens /
    output_tokens / cache_read_input_tokens / cache_creation_input_tokens. Emitting
    OpenAI's own names instead would silently produce a judge line of nulls in the
    Odoo usage record, so the mapping happens here rather than at every reader.
    OpenAI reports cache *reads* only; there is no write counter, so that slot is
    0 rather than a fabricated number.
    """
    if not isinstance(u, dict):
        return {}
    details = u.get("prompt_tokens_details")
    cached = 0
    if isinstance(details, dict):
        cached = int(details.get("cached_tokens") or 0)
    return {
        "input_tokens": int(u.get("prompt_tokens") or 0),
        "output_tokens": int(u.get("completion_tokens") or 0),
        "cache_read_input_tokens": cached,
        "cache_creation_input_tokens": 0,
    }


#: HTTP statuses worth waiting out rather than failing on: 429 (rate limited)
#: and 529 (overloaded). Both are transient and both are answered by waiting.
_RETRYABLE_STATUS = frozenset({429, 529})

#: Rate-limit windows are per MINUTE, so the old 2s/4s backoff could never
#: outlast one -- three attempts spent ~6s against a 60s window and gave up,
#: losing report.json and pass_summary.json for a run whose agent phase had
#: already succeeded. Rate-limited attempts get their own, larger budget.
_RATE_LIMIT_ATTEMPTS = 6
_RATE_LIMIT_BACKOFF = (20, 45, 60, 60, 90)
#: Never sleep longer than this even if the server asks for more; a judge that
#: hangs for an hour is worse than one that fails and can be re-run.
_RETRY_AFTER_CAP = 120.0


def _retry_delay(exc: Exception, rate_limited_seen: int, attempt: int) -> float | None:
    """How long to wait before retrying, or None to give up now.

    Honours the server's ``retry-after`` when present -- guessing shorter than
    the value the API explicitly asked for is what turns a survivable 429 into
    a failed grading run.
    """
    status = None
    response = getattr(exc, "response", None)
    if response is not None:
        status = getattr(response, "status_code", None)

    if status in _RETRYABLE_STATUS:
        if rate_limited_seen >= _RATE_LIMIT_ATTEMPTS:
            return None
        header = ""
        try:
            header = (response.headers or {}).get("retry-after", "") or ""
        except Exception:  # noqa: BLE001 - header access must never mask the 429
            header = ""
        try:
            if header.strip():
                return min(float(header.strip()), _RETRY_AFTER_CAP)
        except (TypeError, ValueError):
            pass
        idx = min(rate_limited_seen, len(_RATE_LIMIT_BACKOFF) - 1)
        return float(_RATE_LIMIT_BACKOFF[idx])

    # Everything else keeps the original short exponential backoff.
    return float(2 ** attempt)


def call_judge_api(
    system_prompt: str,
    user_prompt: str,
    model: str,
    base_url: str,
    api_key: str,
    max_retries: int = 3,
    provider: str = "anthropic",
) -> tuple[str, dict]:
    """Return ``(text, usage)`` -- the response's own token counts, or ``{}``.

    ``provider`` selects the wire format. "anthropic" (default) is the original
    path and is byte-for-byte unchanged. "openai" speaks chat/completions, which
    is what the Codex bridge exposes (it translates to the Responses API that
    chatgpt.com/backend-api/codex actually speaks). Both return the same
    ``(text, usage)`` contract so no caller needs to know which ran.
    """
    if provider == "openai":
        return _call_judge_openai(
            system_prompt, user_prompt, model, base_url, api_key, max_retries
        )
    url = base_url.rstrip("/") + "/v1/messages"
    # ``user_prompt`` is a list of content blocks on the real path (see
    # build_judge_user_blocks) and a plain string for callers that pass one.
    # The Messages API accepts both, so neither needs special-casing here.
    #
    # ``system`` deliberately stays a bare string: the OAuth bridge rewrites it
    # (inject_system_prefix) and, while it handles block form too, leaving the
    # shape alone keeps this change confined to the user turn. The cache
    # breakpoint lives on the first user block, and Anthropic caches everything
    # preceding it — system included — so nothing is lost by not marking it.
    body = {
        "model": model,
        "system": system_prompt,
        "messages": [{"role": "user", "content": user_prompt}],
        "max_tokens": 16384,
    }
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    last_err: Exception | None = None
    # Rate-limited attempts are counted separately and do NOT consume the
    # ordinary retry budget: a 429 says "wait", not "this request is bad", and
    # spending the same three fast attempts on it just guarantees failure.
    rate_limited_seen = 0
    attempt = 0
    while True:
        attempt += 1
        try:
            with httpx.Client(timeout=600.0) as client:
                resp = client.post(url, headers=headers, json=body)
                resp.raise_for_status()
                data = resp.json()
                # Keep the usage block: judge spend is otherwise unaccountable
                # after the fact. {} when the response omits it.
                usage = data.get("usage")
                usage = usage if isinstance(usage, dict) else {}
                for block in data.get("content", []):
                    if block.get("type") == "text":
                        return block.get("text", ""), usage
                raise RuntimeError("No text block in judge response")
        except Exception as e:  # noqa: BLE001
            last_err = e
            status = getattr(getattr(e, "response", None), "status_code", None)
            is_rate_limited = status in _RETRYABLE_STATUS
            if is_rate_limited:
                rate_limited_seen += 1
            elif attempt >= max_retries:
                break

            delay = _retry_delay(e, rate_limited_seen - 1 if is_rate_limited else 0, attempt)
            if delay is None:
                break
            if is_rate_limited:
                logging.getLogger("judge_trajectory").warning(
                    "judge got HTTP %s (attempt %d); waiting %.0fs before retrying",
                    status, rate_limited_seen, delay,
                )
            time.sleep(delay)
    raise RuntimeError(f"Judge API failed after {attempt} attempts: {last_err}")


def _call_judge_openai(
    system_prompt: str,
    user_prompt: str,
    model: str,
    base_url: str,
    api_key: str,
    max_retries: int = 3,
) -> tuple[str, dict]:
    """OpenAI chat/completions transport, for judging through the Codex bridge.

    Same retry policy and same ``(text, usage)`` contract as the Anthropic path
    above, so ``judge_one_trial`` needs no branching.

    Two deliberate omissions, both because the ChatGPT/Codex backend rejects them
    (the bridge strips them anyway; not sending them keeps the 400 from ever
    depending on bridge behaviour):
      * no ``temperature``/``top_p`` -- rejected on a reasoning model.
      * no ``max_tokens``/``max_completion_tokens`` -- the Codex backend rejects
        ``max_output_tokens``. The judge's reply is a bounded verdict, not an
        essay, so an explicit ceiling buys nothing here.
    """
    url = base_url.rstrip("/") + "/v1/chat/completions"
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": _blocks_to_text(user_prompt)},
        ],
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "content-type": "application/json",
    }
    last_err: Exception | None = None
    rate_limited_seen = 0
    attempt = 0
    while True:
        attempt += 1
        try:
            with httpx.Client(timeout=600.0) as client:
                resp = client.post(url, headers=headers, json=body)
                resp.raise_for_status()
                data = resp.json()
                usage = _openai_usage_to_anthropic(data.get("usage") or {})
                choices = data.get("choices") or []
                if not choices:
                    raise RuntimeError("No choices in judge response")
                content = (choices[0].get("message") or {}).get("content")
                if not isinstance(content, str) or not content.strip():
                    raise RuntimeError("Empty content in judge response")
                return content, usage
        except Exception as e:  # noqa: BLE001
            last_err = e
            # Same rate-limit handling as the Anthropic transport above: a 429
            # needs a per-minute wait and its own budget, not three fast tries.
            status = getattr(getattr(e, "response", None), "status_code", None)
            is_rate_limited = status in _RETRYABLE_STATUS
            if is_rate_limited:
                rate_limited_seen += 1
            elif attempt >= max_retries:
                break
            delay = _retry_delay(e, rate_limited_seen - 1 if is_rate_limited else 0, attempt)
            if delay is None:
                break
            if is_rate_limited:
                logging.getLogger("judge_trajectory").warning(
                    "judge got HTTP %s (attempt %d); waiting %.0fs before retrying",
                    status, rate_limited_seen, delay,
                )
            time.sleep(delay)
    raise RuntimeError(f"Judge API failed after {attempt} attempts: {last_err}")


def build_pytest_section(ctrf: dict, test_weights: dict) -> dict:
    summary = ctrf.get("results", {}).get("summary", {})
    tests_list: list[dict] = []
    positive_total = 0.0
    raw = 0.0
    for t in ctrf.get("results", {}).get("tests", []):
        name = t.get("name", "")
        weight = float(test_weights.get(name, 0))
        passed = t.get("status") == "passed"
        tests_list.append({"name": name, "weight": weight, "passed": passed})
        if weight > 0:
            positive_total += weight
        if passed:
            raw += weight
    reward = round(raw / positive_total, 4) if positive_total > 0 else 0.0
    return {
        "passed": summary.get("passed", 0),
        "failed": summary.get("failed", 0),
        "exit_code": 0 if summary.get("failed", 0) == 0 else 1,
        "reward": reward,
        "tests": tests_list,
    }


def build_rubric_section(rubrics: list[dict], verdicts: list[dict]) -> list[dict]:
    out: list[dict] = []
    for r, v in zip(rubrics, verdicts):
        is_pos = r.get("is_positive", True)
        satisfied = v["satisfied"]
        passed = satisfied if is_pos else not satisfied
        item = {
            "number": r["number"],
            "criterion": r["criterion"],
            "type": r["type"],
            "evaluation_target": r["evaluation_target"],
            "importance": r["importance"],
            "score": r["score"],
            "is_positive": is_pos,
            "passed": passed,
        }
        if not passed:
            item["justification"] = v["rationale"]
        # Recorded only when set, following ``justification`` above. A
        # criterion the judge answered while telling us it was missing
        # evidence still costs its full weight -- the scoring below does not
        # consult this -- so the flag is the only trace that the verdict was
        # reached blind, and it is worth keeping beside the verdict it
        # qualifies. ``build_deliverables`` strips it: this is an internal
        # audit signal, not something a recipient should have to interpret.
        if v.get("truncation_affected"):
            item["truncation_affected"] = True
        out.append(item)
    return out


def compute_test_percentage(pytest_section: dict, test_weights: dict) -> float:
    positive_total = sum(w for w in (float(v) for v in test_weights.values()) if w > 0)
    if positive_total <= 0:
        return 0.0
    raw = sum(t["weight"] for t in pytest_section["tests"] if t["passed"])
    return round(raw / positive_total * 100.0, 2)


def compute_rubric_percentage(rubric_section: list[dict]) -> float:
    positive_total = sum(r["score"] for r in rubric_section if r["is_positive"])
    if positive_total <= 0:
        return 0.0
    numer = 0.0
    for r in rubric_section:
        if r["is_positive"] and r["passed"]:
            numer += r["score"]
        elif not r["is_positive"] and not r["passed"]:
            numer += r["score"]
    return round(numer / positive_total * 100.0, 2)


def judge_one_trial(
    trial_dir: Path,
    task_dir: Path,
    model: str,
    base_url: str,
    api_key: str,
    run_index: int,
    include_multimodal: bool,
    model_label: str,
    logger: logging.Logger,
    provider: str = "anthropic",
) -> Path:
    trajectory = json.loads((trial_dir / "agent/trajectory.json").read_text())
    ctrf = json.loads((trial_dir / "verifier/ctrf.json").read_text())
    rubrics = json.loads((task_dir / "tests/rubric.json").read_text())
    test_weights = json.loads((task_dir / "tests/test_weights.json").read_text())
    instruction = (task_dir / "instruction.md").read_text()

    transcript = build_transcript(trajectory)

    # A transcript that renders no tool calls for a trajectory that contains
    # them is the signature of this reader drifting from the trajectory
    # schema again. The judge cannot detect it -- it grades a silent gap as
    # absent evidence -- so it has to be caught on this side.
    recorded_calls = sum(
        len(s.get("tool_calls") or [])
        for s in (trajectory.get("steps") or [])
        if isinstance(s, dict)
    )
    if recorded_calls and "[Tool Call:" not in transcript:
        logger.error(
            "%s: trajectory records %d tool call(s) but the transcript shows "
            "none -- the judge will grade trajectory criteria blind. Check "
            "build_transcript() against the trajectory schema.",
            trial_dir.name,
            recorded_calls,
        )
    output_files = collect_output_files(trial_dir)
    rubrics_block = build_rubrics_block(rubrics)

    user_prompt = build_judge_user_blocks(
        task_description=instruction,
        transcript=transcript,
        output_files=output_files,
        n_criteria=len(rubrics),
        rubrics_block=rubrics_block,
    )

    logger.info(
        "%s: calling %s (rubric=%d items, transcript=%d chars, artifacts=%d chars)",
        trial_dir.name,
        model,
        len(rubrics),
        len(transcript),
        len(output_files),
    )
    response_text, judge_usage = call_judge_api(
        JUDGE_SYSTEM_PROMPT, user_prompt, model, base_url, api_key, provider=provider
    )
    (trial_dir / "judge_response.txt").write_text(response_text)

    verdicts = parse_verdicts(response_text, rubrics)
    pytest_section = build_pytest_section(ctrf, test_weights)
    rubric_section = build_rubric_section(rubrics, verdicts)

    test_pct = compute_test_percentage(pytest_section, test_weights)
    rubric_pct = compute_rubric_percentage(rubric_section)
    final = round((test_pct + rubric_pct) / 2.0, 2)

    report = {
        "model": model_label,
        "run_index": run_index,
        "include_multimodal": include_multimodal,
        "pytest": pytest_section,
        "rubric": rubric_section,
        "final_reward": final,
        "test_weights_percentage": test_pct,
        "rubric_weights_percentage": rubric_pct,
        # Judge spend, attributed to the trial it graded. `model` above is the
        # display label; `judge_model` is what was actually billed.
        "judge_model": model,
        "judge_usage": judge_usage,
    }
    out_path = trial_dir / "report.json"
    out_path.write_text(json.dumps(report, indent=2) + "\n")
    # Surfaced per run because nothing downstream acts on it: a failed
    # criterion the judge flagged is a score it told us not to trust, and the
    # only place that is visible is here and in the stored flag.
    blind = [
        item
        for item in rubric_section
        if item.get("truncation_affected") and not item.get("passed")
    ]
    if blind:
        logger.warning(
            "%s: %d of %d rubric criteria failed with the judge reporting "
            "missing evidence (criteria %s) -- these verdicts cost full "
            "weight but were reached without what they asked for.",
            trial_dir.name,
            len(blind),
            len(rubric_section),
            ", ".join(str(item.get("number")) for item in blind),
        )

    logger.info(
        "%s: report.json written | test=%.2f%% rubric=%.2f%% final=%.2f",
        trial_dir.name,
        test_pct,
        rubric_pct,
        final,
    )
    return out_path


def _is_task_dir(path: Path) -> bool:
    return (path / "tests" / "rubric.json").is_file()


def _relocated_task_dir(recorded: Path) -> Path | None:
    """Search for a task bundle that was moved or renamed after the run.

    config.json pins an absolute task.path at launch time. Reorganising
    Tasks_INPUT afterwards (e.g. wrapping each bundle in <name>-bundles/
    <name>-input/) leaves every finished trial pointing at a dead path, so the
    judge cannot find rubric.json. Recover by scanning ancestors for a
    directory whose name starts with the original basename and which carries
    tests/rubric.json.
    """
    basename = recorded.name
    for root in list(recorded.parents)[:3]:
        if not root.is_dir():
            continue
        candidates = [
            p
            for p in root.rglob("*")
            if p.is_dir() and p.name.startswith(basename) and _is_task_dir(p)
        ]
        if candidates:
            return min(candidates, key=lambda p: (len(p.name), len(str(p))))
    return None


def _find_task_dir(trial_dir: Path) -> Path:
    cfg = json.loads((trial_dir / "config.json").read_text())
    task_path = cfg.get("task", {}).get("path")
    if not task_path:
        raise RuntimeError(f"trial {trial_dir.name}: config.json has no task.path")

    recorded = Path(task_path).resolve()
    if _is_task_dir(recorded):
        return recorded

    relocated = _relocated_task_dir(recorded)
    if relocated is None:
        raise RuntimeError(
            f"trial {trial_dir.name}: task dir {recorded} has no tests/rubric.json "
            f"and no relocated bundle named {recorded.name}* was found nearby"
        )
    print(f"[judge_trajectory] {trial_dir.name}: task dir relocated -> {relocated}")
    return relocated


def _load_run_model_label(trial_dir: Path, fallback: str) -> str:
    try:
        result = json.loads((trial_dir / "result.json").read_text())
        model_info = result.get("agent_info", {}).get("model_info", {})
        name = model_info.get("name")
        if name:
            return name
    except Exception:  # noqa: BLE001
        pass
    return fallback


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jobs_dir", type=Path, help="Job dir (contains trial subdirs)")
    parser.add_argument("--model", default="claude-sonnet-4-6", help="Judge model")
    parser.add_argument("--include-multimodal", action="store_true")
    parser.add_argument("--force", action="store_true", help="Regenerate report.json even if it exists")
    parser.add_argument(
        "--include-errored",
        action="store_true",
        help=(
            "Also grade trials that raised (exception.txt present). Their 0.0 "
            "reflects an infra failure, not the agent, so they are excluded by default."
        ),
    )
    parser.add_argument(
        "--provider",
        choices=("anthropic", "openai"),
        default=os.environ.get("ANUBIS_JUDGE_PROVIDER", "anthropic").strip() or "anthropic",
        help=(
            "Judge wire format. 'anthropic' (default) reads ANTHROPIC_BASE_URL/"
            "ANTHROPIC_API_KEY and speaks /v1/messages. 'openai' reads "
            "OPENAI_BASE_URL/OPENAI_API_KEY and speaks /v1/chat/completions -- "
            "which is what the Codex bridge exposes."
        ),
    )
    parser.add_argument("--quiet", "-q", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.WARNING if args.quiet else logging.INFO,
        format="[judge_trajectory] %(message)s",
    )
    logger = logging.getLogger("judge_trajectory")

    # Credentials are read from the pair that matches the chosen wire format, so
    # an openai-provider run never silently picks up a Claude bridge URL (which
    # would 404 on /v1/chat/completions after a full transcript had been built).
    if args.provider == "openai":
        base_url = os.environ.get("OPENAI_BASE_URL", "").strip()
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not base_url or not api_key:
            logger.error(
                "OPENAI_BASE_URL / OPENAI_API_KEY not set. Run under the Codex "
                "bridge launcher (scripts/codex_oauth), or export them yourself."
            )
            return 2
    else:
        base_url = os.environ.get("ANTHROPIC_BASE_URL", "").strip()
        api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        if not base_url or not api_key:
            logger.error("ANTHROPIC_BASE_URL / ANTHROPIC_API_KEY not set. Run under the OAuth launcher.")
            return 2

    jobs_dir: Path = args.jobs_dir.resolve()
    if not jobs_dir.is_dir():
        logger.error("not a directory: %s", jobs_dir)
        return 2

    # Both layouts a bundle can be in: trials sit directly under the job dir
    # while a run is in flight, and reshape_trajectories.py later moves them
    # into `trajectory/` as "Run N". _discover_trials searches both and
    # deduplicates by resolved path, so a re-run of finalize still finds them.
    candidates = _discover_trials(
        jobs_dir,
        lambda p: (p / "agent/trajectory.json").exists()
        and (p / "verifier/ctrf.json").exists(),
    )

    # A trial killed mid-run (auth 401, timeout) still leaves a ctrf.json --
    # full of failures, because the agent never wrote its artifacts. Its 0.0 is
    # an infrastructure failure, indistinguishable from genuine incapability
    # once it lands in pass_summary.json. Exclude by default so the difficulty
    # signal stays honest; --include-errored grades them anyway.
    trial_dirs = []
    for p in candidates:
        if (p / "exception.txt").exists() and not args.include_errored:
            logger.warning(
                "%s: skipping -- trial errored (exception.txt present); its 0.0 "
                "is an infra failure, not a score. Use --include-errored to grade it.",
                p.name,
            )
            continue
        trial_dirs.append(p)

    if not trial_dirs:
        logger.warning("no gradable trials found under %s", jobs_dir)
        return 0

    ok = 0
    failed = 0
    for idx, trial in enumerate(trial_dirs, start=1):
        report_path = trial / "report.json"
        if report_path.exists() and not args.force:
            logger.info("%s: report.json exists, skipping (use --force to regenerate)", trial.name)
            ok += 1
            continue
        try:
            task_dir = _find_task_dir(trial)
            model_label = _load_run_model_label(trial, args.model)
            judge_one_trial(
                trial_dir=trial,
                task_dir=task_dir,
                model=args.model,
                base_url=base_url,
                api_key=api_key,
                run_index=idx,
                include_multimodal=args.include_multimodal,
                model_label=model_label,
                logger=logger,
                provider=args.provider,
            )
            ok += 1
        except Exception as e:  # noqa: BLE001
            logger.exception("%s: judge failed: %s", trial.name, e)
            failed += 1

    logger.info("done: %d ok, %d failed", ok, failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
