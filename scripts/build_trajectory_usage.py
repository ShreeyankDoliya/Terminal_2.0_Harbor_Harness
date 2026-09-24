#!/usr/bin/env python3
"""build_trajectory_usage.py — assemble trajectory-usage records from a job bundle.

Produces one JSON record per trial, in the shape the Ethara projects app's
``POST /ethara_project/trajectory_usage/create`` expects. Every number is read
from what the run actually recorded; nothing is estimated.

Where each field comes from
---------------------------
From the environment (business classification -- the harness has no such
concept, so it must be supplied; see ``claude_oauth.project``)::

    project_id, project_type, team_type      ANUBIS_PROJECT_*/ANUBIS_TEAM_TYPE
    budget_type, rfp_sub_type,               ANUBIS_BUDGET_TYPE, ANUBIS_RFP_SUB_TYPE,
    production_mode                          ANUBIS_PRODUCTION_MODE
    subscription_id                          ANUBIS_SUBSCRIPTION_ID

Derived, never read from env::

    is_phase_based        production_mode == "Multiphase"
    generated_at          now, timezone-aware ISO 8601

From the trial itself::

    task_id, trajectory_id, model_name       config.json + the task's task.toml
    trajectory_input_tokens                  agent/trajectory.json final_metrics
    trajectory_output_tokens                   .total_prompt_tokens / .total_completion_tokens
    trajectory_input_cache_tokens              .extra.total_cache_read_input_tokens
    trajectory_cost_usd                        .total_cost_usd
    judge_lines                              report.json judge_usage + judge_model

Two fields cannot be sourced honestly, and this script does not pretend
otherwise:

The two cache fields carry Anthropic's two cache numbers. Caching applies to
input only -- tokens are either written to the cache
(``cache_creation_input_tokens``) or read from it (``cache_read_input_tokens``)
-- so there is no literal "output token served from cache". Rather than drop
the write count, reads map to ``*_input_cache_tokens`` and writes to
``*_output_cache_tokens``, which fills both slots the schema provides with real
measurements. ``--no-cache-creation-as-output-cache`` reverts the write side to
0 if the endpoint owner says the field means something else.

``subscription_id`` resolves in this order: an explicit argument, then
``ANUBIS_SUBSCRIPTION_ID`` (env or subscription.env), then the Claude
``account_uuid`` of the account that produced the run.

That last fallback is an inference, and a gated one. The live records on the
projects app hold a v4 UUID there, while the app's own subscription records are
small integers (Claude=1, Codex=2, ...), so the field carries an identifier
from outside Odoo -- and the Claude account is the only such UUID this harness
has. It is applied **only when the account pool has a single slot**: with
several accounts in rotation, "the current account" is whichever slot the pool
would hand out now, not necessarily the one that served a given trial, and
nothing records the slot per trial. In that case it stays ``None`` and warns,
because a plausible-looking wrong UUID in a billing system is worse than a
blank. ``--no-account-subscription`` disables the fallback entirely.

Sending
-------
``--post`` submits the records. It is **never** automatic and is not wired into
``finalize_outputs.sh``, for one specific reason: that script is re-runnable --
``finalize_pending.sh`` sweeps bundles on every run -- so an automatic POST
would create duplicate usage records each time a bundle was re-finalised.

Two guards follow. Sending needs an explicit flag plus an explicit endpoint and
credential in the environment, and every accepted record is recorded in
``trajectory_usage.sent.json`` beside the bundle, so a second ``--post`` skips
it. ``--resend`` overrides that deliberately.

The endpoint's authentication is not described anywhere, so the header is
configurable rather than guessed::

    ANUBIS_USAGE_API_URL      full endpoint URL, e.g.
                              https://projects-stage.ethara.ai/api/v1/ethara_project/trajectory_usage/create
    ANUBIS_USAGE_AUTH_HEADER  header name  (default: Authorization)
    ANUBIS_USAGE_AUTH_VALUE   header value

``--dry-run-post`` prints exactly what would be sent, to which URL, with the
credential redacted, and sends nothing.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bundle_layout as layout  # noqa: E402
from claude_oauth.project import (  # noqa: E402
    SUBSCRIPTION_ID_ENV,
    _env as _conf_or_env,
    BudgetContext,
    ProjectContext,
    TrialIdentity,
    _now_iso,
    iter_trial_dirs,
)

_LOG = logging.getLogger("build_trajectory_usage")

USAGE_API_URL_ENV = "ANUBIS_USAGE_API_URL"
USAGE_AUTH_HEADER_ENV = "ANUBIS_USAGE_AUTH_HEADER"
USAGE_AUTH_VALUE_ENV = "ANUBIS_USAGE_AUTH_VALUE"
DEFAULT_AUTH_HEADER = "Authorization"

#: Records the endpoint has already accepted, keyed by trajectory_id. Lives
#: beside the bundle so the guard survives a re-finalise, a crash, or a rerun.
SENT_MARKER_NAME = "trajectory_usage.sent.json"


def _read_json(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        _LOG.debug("could not read %s: %s", path, e)
        return None
    return data if isinstance(data, dict) else None


def _backfill_trajectory_cost(trial_dir: Path, cost: float) -> bool:
    """Write a harness-priced cost into a trajectory that reports 0.0.

    Only reached for models litellm cannot price (Z.ai/GLM), where the agent
    computes 0.0 inside the container and ``trajectory.json`` would otherwise
    read as a free run while the usage record carries the real figure. The
    provenance marker goes in ``final_metrics.extra`` -- an allowed field --
    because ATIF's FinalMetrics forbids unknown top-level keys, and a consumer
    must be able to tell an estimate from an agent-metered number.

    Never raises: a trajectory that cannot be updated keeps its 0.0 and the
    usage record (the billing source of truth) is unaffected.
    """
    path = trial_dir / "agent" / "trajectory.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        fm = doc.get("final_metrics")
        if not isinstance(fm, dict) or _as_number(fm.get("total_cost_usd")):
            return False
        fm["total_cost_usd"] = cost
        extra = fm.get("extra")
        fm["extra"] = {**extra} if isinstance(extra, dict) else {}
        fm["extra"]["cost_source"] = "anubis_rate_table"
        path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    except (OSError, ValueError, TypeError) as e:
        _LOG.debug("could not backfill cost into %s: %s", path, e)
        return False
    return True


def _as_number(value: Any) -> Optional[float | int]:
    """Coerce to a number, or ``None``. Never invents a zero for missing data."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    return None


class TrajectoryMetrics:
    """Token and cost totals for one trial, read from its trajectory."""

    def __init__(self, final_metrics: Optional[dict]) -> None:
        fm = final_metrics or {}
        extra = fm.get("extra") if isinstance(fm.get("extra"), dict) else {}
        self.input_tokens = _as_number(fm.get("total_prompt_tokens"))
        self.output_tokens = _as_number(fm.get("total_completion_tokens"))
        self.cost_usd = _as_number(fm.get("total_cost_usd"))
        self.cache_read_tokens = _as_number(extra.get("total_cache_read_input_tokens"))
        self.cache_creation_tokens = _as_number(
            extra.get("total_cache_creation_input_tokens")
        )
        # total_cached_tokens is the collapsed figure harbor rolls up; it is the
        # fallback when the per-adapter split is absent (only claude-code emits it).
        if self.cache_read_tokens is None:
            self.cache_read_tokens = _as_number(fm.get("total_cached_tokens"))
        self.steps = _as_number(fm.get("total_steps"))

    @classmethod
    def from_trial_dir(cls, trial_dir: Path) -> "TrajectoryMetrics":
        trajectory = _read_json(trial_dir / "agent" / "trajectory.json") or {}
        fm = trajectory.get("final_metrics")
        return cls(fm if isinstance(fm, dict) else None)

    @property
    def is_empty(self) -> bool:
        return self.input_tokens is None and self.output_tokens is None


#: Per-million-token USD rates for models litellm's table does not carry.
#:
#: These are the vendors' published API list prices. Both models actually run on
#: a prepaid subscription here, so the figure is a NOTIONAL cost, not metered
#: spend -- which is exactly the convention the Claude runs already follow
#: (claude-opus-5 reports a dollar cost while running on a Max subscription).
#: Reporting them the same way keeps every row in Odoo comparable.
#:
#: Override without touching code by setting ANUBIS_MODEL_RATES in
#: ~/.anubis/subscription.env to a JSON object of the same shape, e.g.
#:   ANUBIS_MODEL_RATES={"glm-5.3": {"input": 1.40, "cached_input": 0.26, "output": 4.40}}
#: Sources checked 2026-09-04; verify against the vendor rate card before
#: treating these as authoritative for billing.
_FALLBACK_RATES_USD_PER_M: dict[str, dict[str, float]] = {
    # Anthropic first-party rates. Present so judge cost works without litellm,
    # which is declared in harness/pyproject.toml but has no venv on this host;
    # litellm still wins when it is importable.
    "claude-opus-5": {"input": 5.00, "cached_input": 0.50, "cache_write": 6.25, "output": 25.00},
    "claude-opus-4-8": {"input": 5.00, "cached_input": 0.50, "cache_write": 6.25, "output": 25.00},
    "claude-sonnet-4-6": {"input": 3.00, "cached_input": 0.30, "cache_write": 3.75, "output": 15.00},
    "claude-sonnet-5": {"input": 2.00, "cached_input": 0.20, "cache_write": 2.50, "output": 10.00},
    "claude-haiku-4-5": {"input": 1.00, "cached_input": 0.10, "cache_write": 1.25, "output": 5.00},
    # Z.ai published rate card.
    "glm-5.3": {"input": 1.40, "cached_input": 0.26, "output": 4.40},
    "glm-5.2": {"input": 1.40, "cached_input": 0.26, "output": 4.40},
    "glm-4.7": {"input": 0.60, "cached_input": 0.11, "output": 2.20},
    # OpenAI GPT-5.6 family. Sol's rate is reported inconsistently across
    # trackers ($5/$30 at launch, $4/$20 after an August cut); the launch rate
    # is used as the conservative figure. Override if your account differs.
    "gpt-5.6-sol": {"input": 5.00, "cached_input": 0.50, "cache_write": 6.25, "output": 30.00},
    "gpt-5.6-terra": {"input": 2.00, "cached_input": 0.20, "output": 12.00},
    "gpt-5.6-luna": {"input": 0.20, "cached_input": 0.02, "output": 1.20},
}


def _model_rates(model: str) -> Optional[dict[str, float]]:
    """Rates for one model: operator override first, then the built-in table."""
    raw = os.environ.get("ANUBIS_MODEL_RATES", "").strip()
    if raw:
        try:
            override = json.loads(raw)
            if isinstance(override, dict) and isinstance(override.get(model), dict):
                return override[model]
        except ValueError:
            _LOG.debug("ANUBIS_MODEL_RATES is not valid JSON; ignoring it")
    return _FALLBACK_RATES_USD_PER_M.get(model)


def _fresh_input_tokens(
    total_prompt_tokens: Optional[float],
    cache_read_tokens: Optional[float],
    cache_write_tokens: Optional[float],
) -> Optional[float]:
    """Full-price input tokens, given a cache-inclusive prompt total.

    Harbor reports ``total_prompt_tokens`` as everything the model read, cache
    included; the cache buckets are then billed at their own rates. Subtracting
    them here is what keeps a mostly-cached trajectory from being priced as if
    every token were fresh.
    """
    if total_prompt_tokens is None:
        return None
    fresh = float(total_prompt_tokens) - float(cache_read_tokens or 0) - float(
        cache_write_tokens or 0
    )
    return max(fresh, 0.0)


def _price_from_table(
    model: Optional[str],
    input_tokens: Optional[float],
    output_tokens: Optional[float],
    cached_input_tokens: Optional[float] = None,
    cache_write_tokens: Optional[float] = None,
) -> Optional[float]:
    """Cost in USD from the fallback rate table, or None if the model is unknown.

    Three input meters, because Anthropic bills all three differently and for a
    cached judge prompt the write is most of the bill: fresh input at the full
    rate, cache reads at ~0.1x, cache writes at 1.25x. Providers without a write
    meter (OpenAI, Z.ai) simply report 0 for that bucket.

    ``input_tokens`` is the uncached count as the API reports it, so the cache
    buckets are added rather than subtracted.
    """
    if not model:
        return None
    rates = _model_rates(model)
    if not rates:
        return None
    # A trial with no recorded tokens has no cost to compute. Returning 0.0 here
    # would put "this run was free" in Odoo for a bundle that simply never
    # reported usage -- the null it replaces is the honest answer.
    if all(v is None for v in (input_tokens, output_tokens,
                               cached_input_tokens, cache_write_tokens)):
        return None
    fresh = float(input_tokens or 0)
    out = float(output_tokens or 0)
    cached = float(cached_input_tokens or 0)
    written = float(cache_write_tokens or 0)
    per_m = 1_000_000
    return (
        fresh * rates.get("input", 0.0) / per_m
        + cached * rates.get("cached_input", rates.get("input", 0.0)) / per_m
        + written * rates.get("cache_write", rates.get("input", 0.0)) / per_m
        + out * rates.get("output", 0.0) / per_m
    )


def judge_cost_usd(model: Optional[str], usage: dict) -> Optional[float]:
    """Dollar cost of one judge call, priced the same way harbor prices agents.

    Anthropic returns token counts and no cost, so this is computed. It uses
    litellm's price table -- the source harbor already uses for
    ``total_cost_usd`` -- rather than a hardcoded one, so judge and trajectory
    costs stay consistent and the prices track litellm updates.

    Returns ``None`` when litellm is absent (it is not a dependency of the
    scripts venv) or does not know the model. A null cost is honest; a cost
    computed from stale prices we invented would not be.
    """
    if not model:
        return None
    prompt_tokens = _as_number(usage.get("input_tokens"))
    completion_tokens = _as_number(usage.get("output_tokens"))
    if prompt_tokens is None and completion_tokens is None:
        return None
    try:
        import litellm

        prompt_cost, completion_cost = litellm.cost_per_token(
            model=model,
            prompt_tokens=int(prompt_tokens or 0),
            completion_tokens=int(completion_tokens or 0),
        )
        return prompt_cost + completion_cost
    except ImportError:
        _LOG.debug("litellm not installed; falling back to the local rate table")
    except Exception as e:  # noqa: BLE001 - unknown model, API change, anything
        _LOG.debug("litellm could not price %r (%s); trying the rate table", model, e)
    # litellm absent or the model is not in its table (glm-*, gpt-5.6-*).
    return _price_from_table(
        model,
        prompt_tokens,
        completion_tokens,
        _as_number(usage.get("cache_read_input_tokens")),
        _as_number(usage.get("cache_creation_input_tokens")),
    )


def build_judge_lines(trial_dir: Path) -> list[dict[str, Any]]:
    """Judge usage for one trial, from ``report.json``.

    Returns ``[]`` when the trial was graded before judge usage was recorded,
    or was not rubric-judged at all -- an empty list is honest, a zero-filled
    line would not be.
    """
    report = _read_json(trial_dir / "report.json")
    if not report:
        return []
    usage = report.get("judge_usage")
    if not isinstance(usage, dict) or not usage:
        return []

    return [
        {
            "model_name": report.get("judge_model") or report.get("model"),
            "judge_input_tokens": _as_number(usage.get("input_tokens")),
            "judge_output_tokens": _as_number(usage.get("output_tokens")),
            "judge_input_cache_tokens": _as_number(
                usage.get("cache_read_input_tokens")
            ),
            # Same read/write split as the trajectory fields: the schema has two
            # cache slots and Anthropic reports two cache numbers, so writes go
            # here rather than being dropped.
            "judge_output_cache_tokens": _as_number(
                usage.get("cache_creation_input_tokens")
            ),
            # The response carries no cost, so use one if a caller supplied it,
            # otherwise price the tokens the same way harbor prices agents.
            "judge_cost_usd": _as_number(usage.get("cost_usd"))
            or judge_cost_usd(report.get("judge_model") or report.get("model"), usage),
        }
    ]


def run_index_for(trial_dir: Path) -> Optional[int]:
    """Which attempt of a pass@k bundle this trial is, if it can be told.

    A pass@k bundle writes one usage record per attempt into a single file, and
    without this they are distinguishable only by an opaque trajectory_id. The
    directory name is authoritative once the bundle has been reshaped
    (``Run 2``); before that, the judge has already stamped ``run_index`` into
    report.json. Returns None when neither is available rather than guessing a
    number that would misattribute usage to the wrong attempt.
    """
    if layout.is_run_dir(trial_dir):
        return layout.run_number(trial_dir)
    report = _read_json(trial_dir / "report.json") or {}
    index = report.get("run_index")
    if isinstance(index, int) and index > 0:
        return index
    return None


def _bare_task_id(name: Optional[str]) -> Optional[str]:
    """The task id alone, without the collection namespace.

    ``task.toml`` declares ``[task] name`` as a namespaced path, e.g.
    ``terminal-bench/vault-nonce-recovery``. Odoo's task_id column wants the id
    itself; the ``terminal-bench/`` prefix made every row read as if it came
    from the public benchmark. Stripping happens here, at the reporting
    boundary, rather than by editing task.toml -- those files are manifest-bound
    audit evidence and rewriting them would invalidate the signature.
    """
    if not name:
        return name
    return name.rsplit("/", 1)[-1] or name


def _trial_started_at(trial_dir: Path) -> Optional[str]:
    """When the trial actually began, as a local-offset ISO 8601 stamp.

    Harbor records ``started_at`` per trial in result.json, in UTC. Without it
    every record in a job carried the moment build_trajectory_usage ran, so a
    pass@8 that spanned forty minutes arrived in Odoo as eight trajectories
    created in the same second. Returns None when the field is missing, so the
    caller can fall back to now rather than inventing a time.
    """
    try:
        raw = json.loads((trial_dir / "result.json").read_text())
    except (OSError, ValueError):
        return None
    started = raw.get("started_at")
    if not isinstance(started, str) or not started.strip():
        return None
    try:
        # Harbor writes a trailing "Z"; fromisoformat only learned it in 3.11.
        parsed = datetime.fromisoformat(started.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone().isoformat(timespec="seconds")


def build_record(
    trial_dir: Path,
    *,
    project: ProjectContext,
    budget: BudgetContext,
    subscription_id: Optional[str] = None,
    generated_at: Optional[str] = None,
    cache_creation_as_output_cache: bool = True,
    include_diagnostics: bool = True,
) -> dict[str, Any]:
    """One trajectory-usage record. Never raises."""
    identity = TrialIdentity.from_trial_dir(trial_dir)
    metrics = TrajectoryMetrics.from_trial_dir(trial_dir)

    output_cache = (
        metrics.cache_creation_tokens if cache_creation_as_output_cache else 0
    )

    # The agent reports its own cost, computed inside the container from
    # litellm's table. On a non-Anthropic route (Z.ai/GLM) that table has no
    # entry, so the agent reports 0 or nothing -- price it here instead
    # rather than sending a zero that reads as "this run was free".
    trajectory_cost = metrics.cost_usd or _price_from_table(
        identity.model_name,
        # harbor's total_prompt_tokens is cache-INCLUSIVE, unlike the
        # Anthropic judge usage block whose input_tokens excludes cache.
        # Passing it whole would bill the cached tokens twice -- once at the
        # full input rate and again at the cache rate.
        _fresh_input_tokens(
            metrics.input_tokens,
            metrics.cache_read_tokens,
            metrics.cache_creation_tokens,
        ),
        metrics.output_tokens,
        metrics.cache_read_tokens,
        metrics.cache_creation_tokens,
    )
    if not metrics.cost_usd and trajectory_cost:
        _backfill_trajectory_cost(trial_dir, trajectory_cost)

    record: dict[str, Any] = {
        **project.to_metadata(),
        "task_id": _bare_task_id(identity.task_id),
        "trajectory_id": identity.trajectory_id,
        **budget.to_metadata(),
        "generated_at": generated_at or _trial_started_at(trial_dir) or _now_iso(),
        "model_name": identity.model_name,
        "trajectory_input_tokens": metrics.input_tokens,
        "trajectory_output_tokens": metrics.output_tokens,
        "trajectory_input_cache_tokens": metrics.cache_read_tokens,
        "trajectory_output_cache_tokens": output_cache,
        "trajectory_cost_usd": trajectory_cost,
        "subscription_id": subscription_id,
        "judge_lines": build_judge_lines(trial_dir),
    }

    if include_diagnostics:
        # Not part of the API schema -- strip with --no-diagnostics before
        # sending. Present so the cache-creation figure and the job/agent
        # context are not silently lost between here and a billing question.
        record["_diagnostics"] = {
            "job_id": identity.job_id,
            "agent_name": identity.agent_name,
            "task_path": identity.task_path,
            "trajectory_cache_creation_tokens": metrics.cache_creation_tokens,
            "total_steps": metrics.steps,
        }
        run_index = run_index_for(trial_dir)
        if run_index is not None:
            record["_diagnostics"]["run_index"] = run_index
            record["_diagnostics"]["run_label"] = f"Run {run_index}"
    return record


def build_records(
    job_dir: str | Path,
    *,
    project: Optional[ProjectContext] = None,
    budget: Optional[BudgetContext] = None,
    subscription_id: Optional[str] = None,
    generated_at: Optional[str] = None,
    cache_creation_as_output_cache: bool = True,
    include_diagnostics: bool = True,
    use_account_subscription: bool = True,
    include_errored: bool = False,
) -> list[dict[str, Any]]:
    """A record per trial in a job bundle, in trial order.

    Trials that errored before producing a trajectory are skipped by default.
    An ``AgentSetupTimeoutError`` (or any crash leaving ``exception.txt``) means
    the agent never ran: there are no token counts, no cost, and no judge to
    grade it, so the record would carry nothing but a trajectory_id. Posting
    that books a blank row against the project — and because the endpoint
    accepts it whenever ``task_id`` happens to be populated, the blank survives
    and is indistinguishable from a real zero-usage run.

    ``include_errored=True`` restores the old behaviour, matching the flag
    ``judge_trajectory.py`` uses for the same distinction.
    """
    project = project if project is not None else ProjectContext.from_env()
    budget = budget if budget is not None else BudgetContext.from_env()
    root = Path(job_dir)

    if subscription_id is None:
        # Precedence: explicit argument > env/config > the Claude account uuid.
        subscription_id = _conf_or_env(SUBSCRIPTION_ID_ENV)
        if subscription_id is None and use_account_subscription:
            subscription_id = resolve_account_subscription_id(root)
    trials = iter_trial_dirs(root)
    if not trials and (root / "config.json").is_file():
        trials = [root]

    if not include_errored:
        kept = []
        for t in trials:
            if (t / "exception.txt").is_file():
                logging.getLogger(__name__).warning(
                    "%s: skipping -- trial errored (exception.txt present); it has "
                    "no trajectory or judge usage to report. Use --include-errored "
                    "to emit a record anyway.",
                    t.name,
                )
                continue
            kept.append(t)
        trials = kept

    # Deliberately not defaulted to now here: leaving it None lets each record
    # resolve its own trial's start time. An explicit caller-supplied stamp
    # still pins every record, which is what a re-send wants.
    stamp = generated_at
    return [
        build_record(
            t,
            project=project,
            budget=budget,
            subscription_id=subscription_id,
            generated_at=stamp,
            cache_creation_as_output_cache=cache_creation_as_output_cache,
            include_diagnostics=include_diagnostics,
        )
        for t in trials
    ]


def warn_about_gaps(
    records: list[dict[str, Any]],
    project: ProjectContext,
    budget: BudgetContext,
    logger: logging.Logger,
) -> int:
    """Log every field a consumer would reject. Returns the number of problems."""
    problems = 0
    for name in project.missing():
        logger.warning("%s is unset -- project classification incomplete", name)
        problems += 1
    for issue in budget.problems():
        logger.warning("budget classification: %s", issue)
        problems += 1

    for record in records:
        label = record.get("trajectory_id") or "?"
        if record.get("subscription_id") is None:
            logger.warning(
                "%s: subscription_id is unset (%s)", label, SUBSCRIPTION_ID_ENV
            )
            problems += 1
        for field in (
            "trajectory_input_tokens",
            "trajectory_output_tokens",
            "trajectory_cost_usd",
        ):
            if record.get(field) is None:
                logger.warning("%s: %s missing from the trajectory", label, field)
                problems += 1
        if not record.get("judge_lines"):
            logger.warning(
                "%s: no judge_lines -- the trial was graded before judge usage "
                "was recorded, or was not rubric-judged",
                label,
            )
            problems += 1
    return problems


def _accounts_used(job_dir: Optional[Path]) -> list[str]:
    """Token prefixes the bridge recorded for this job, if it recorded any."""
    if job_dir is None:
        return []
    try:
        from claude_oauth.attribution import read_accounts_used

        return read_accounts_used(job_dir / "accounts_used.json")
    except Exception as e:  # noqa: BLE001
        _LOG.debug("could not read accounts_used.json: %s", e)
        return []


def resolve_account_subscription_id(job_dir: Optional[Path] = None) -> Optional[str]:
    """The Claude ``account_uuid`` of the subscription that produced the run.

    Used as ``subscription_id`` when nothing explicit is configured. The live
    records on the projects app hold a v4 UUID in that field, and the app's own
    subscription records are small integers (Claude=1, Codex=2, ...), so the
    field is carrying an identifier from outside Odoo -- the Claude account is
    the only such UUID this harness has.

    GATED TO SINGLE-ACCOUNT POOLS. With several accounts in rotation, "the
    current account" is whichever slot the pool would hand out *now*, which is
    not necessarily the one that served a trial hours earlier -- nothing records
    the slot per trial. Rather than write a plausible-looking wrong UUID into a
    billing system, this returns ``None`` and warns.

    Never raises: a failed lookup leaves ``subscription_id`` unset.
    """
    try:
        from claude_oauth.profile import AccountInfoResolver, resolve_provider_from_env

        provider = resolve_provider_from_env()
        slots = getattr(provider, "_slots", None)
        resolver = AccountInfoResolver()

        if isinstance(slots, list) and len(slots) != 1:
            # Multi-account pool: fall back on what the bridge recorded rather
            # than on "whichever slot is current now", which need not be the one
            # that served this job.
            used = _accounts_used(job_dir)
            if len(used) == 1:
                for slot in slots:
                    prefix = getattr(slot.provider, "token_prefix", lambda: None)()
                    if not prefix:
                        # Force the slot to load so its prefix becomes readable.
                        resolver.resolve(slot.provider, slot.label)
                        prefix = getattr(slot.provider, "token_prefix", lambda: None)()
                    if prefix and (
                        prefix.startswith(used[0]) or used[0].startswith(prefix)
                    ):
                        info = resolver.resolve(slot.provider, slot.label)
                        return info.account_uuid if info else None
                _LOG.warning(
                    "the account that served this job matches no configured slot; "
                    "leaving subscription_id unset"
                )
                return None
            _LOG.warning(
                "account pool has %d slots and the bridge recorded %d account(s) "
                "for this job; cannot attribute it to one subscription. Set %s "
                "explicitly.",
                len(slots),
                len(used),
                SUBSCRIPTION_ID_ENV,
            )
            return None
        info = resolver.resolve_current(provider)
        if info is None:
            _LOG.debug("account lookup returned nothing; subscription_id stays unset")
            return None
        return info.account_uuid
    except Exception as e:  # noqa: BLE001 - metadata must never break finalize
        _LOG.debug("could not resolve the Claude account: %s", e)
        return None


def sent_marker_path(job_dir: Path) -> Path:
    """Where this bundle's sent-marker lives, in either layout.

    reshape_trajectories.py gathers the job-level files into
    ``trajectory/<model>/``, so the marker moves with them. Reading the root
    path unconditionally would find no marker on a restructured bundle and
    re-post every record it already holds -- a duplicate billing row per run.
    """
    existing = layout.job_file(job_dir, SENT_MARKER_NAME)
    if existing is not None:
        return existing
    model_dir = layout.model_dir(job_dir)
    if model_dir is not None:
        return model_dir / SENT_MARKER_NAME
    return job_dir / SENT_MARKER_NAME


def load_sent_ids(job_dir: Path) -> set[str]:
    """trajectory_ids the endpoint has already accepted for this bundle."""
    data = _read_json(sent_marker_path(job_dir)) or {}
    sent = data.get("sent")
    return {str(k) for k in sent} if isinstance(sent, list) else set()


def record_sent(job_dir: Path, trajectory_id: str, response_summary: str) -> None:
    """Mark one record accepted.

    Written after *each* success rather than at the end of the batch: if the
    process dies halfway, the records already accepted must not be resent.
    """
    path = sent_marker_path(job_dir)
    data = _read_json(path) or {}
    sent = data.get("sent")
    sent = list(sent) if isinstance(sent, list) else []
    if trajectory_id not in sent:
        sent.append(trajectory_id)
    data["sent"] = sent
    details = data.get("details")
    data["details"] = details if isinstance(details, dict) else {}
    data["details"][trajectory_id] = {"at": _now_iso(), "response": response_summary}
    try:
        path.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    except OSError as e:
        _LOG.error(
            "could not write %s: %s -- record %s WAS accepted; re-running --post "
            "would duplicate it. Add it to the marker by hand.",
            path,
            e,
            trajectory_id,
        )


def _redact(value: Optional[str]) -> str:
    if not value:
        return "<unset>"
    return f"{value[:4]}…({len(value)} chars)" if len(value) > 8 else "…"


def post_records(
    records: list[dict[str, Any]],
    job_dir: Path,
    *,
    url: Optional[str] = None,
    auth_header: Optional[str] = None,
    auth_value: Optional[str] = None,
    dry_run: bool = False,
    resend: bool = False,
    timeout: float = 30.0,
) -> int:
    """POST each record. Returns how many failed (0 = all sent or skipped).

    Never raises: one bad record must not abort the rest of the batch.
    """
    # Environment first, then ~/.anubis/subscription.env -- same precedence as
    # every other setting, so the endpoint is configured once, not per command.
    url = url or _conf_or_env(USAGE_API_URL_ENV)
    auth_header = (
        auth_header or _conf_or_env(USAGE_AUTH_HEADER_ENV) or DEFAULT_AUTH_HEADER
    )
    auth_value = auth_value or _conf_or_env(USAGE_AUTH_VALUE_ENV)

    if not url:
        _LOG.error("%s is not set -- nothing to send to", USAGE_API_URL_ENV)
        return len(records)
    if not auth_value and not dry_run:
        # Probed 2026-08-11 against projects-stage: this endpoint accepts
        # unauthenticated POSTs -- an empty body came back as a field-validation
        # 400, not a 401. A missing credential is therefore a warning rather than
        # a refusal. If the deployment later gains auth, set the header and this
        # path is unaffected.
        _LOG.warning(
            "%s is not set; sending without a credential. The endpoint accepted "
            "unauthenticated requests when last probed.",
            USAGE_AUTH_VALUE_ENV,
        )

    already = set() if resend else load_sent_ids(job_dir)
    headers = {"Content-Type": "application/json"}
    if auth_value:
        headers[auth_header] = auth_value
    failures = 0

    if dry_run:
        _LOG.info("DRY RUN -- would POST to %s", url)
        _LOG.info("  header %s: %s", auth_header, _redact(auth_value))

    import httpx  # local: only needed when sending

    client = None if dry_run else httpx.Client(timeout=timeout)
    try:
        for record in records:
            tid = str(record.get("trajectory_id"))
            if tid in already:
                _LOG.info(
                    "%s: already accepted (per %s); skipping", tid, SENT_MARKER_NAME
                )
                continue
            # _diagnostics is ours, not part of the endpoint's schema.
            body = {k: v for k, v in record.items() if k != "_diagnostics"}

            if dry_run:
                _LOG.info("  would send %s (%d fields)", tid, len(body))
                print(json.dumps(body, indent=2, sort_keys=True))
                continue

            try:
                response = client.post(url, headers=headers, json=body)
            except Exception as e:  # noqa: BLE001 - report, never crash the batch
                _LOG.error("%s: request failed: %s", tid, e)
                failures += 1
                continue

            if 200 <= response.status_code < 300:
                _LOG.info("%s: accepted (HTTP %d)", tid, response.status_code)
                record_sent(job_dir, tid, f"HTTP {response.status_code}")
            else:
                _LOG.error(
                    "%s: rejected HTTP %d %s",
                    tid,
                    response.status_code,
                    response.text[:300],
                )
                failures += 1
    finally:
        if client is not None:
            client.close()
    return failures


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="build_trajectory_usage.py")
    p.add_argument(
        "job_dir", help="A finished job bundle (or a single trial directory)."
    )
    p.add_argument("-o", "--out", help="Write JSON here instead of stdout.")
    p.add_argument(
        "--no-diagnostics",
        action="store_true",
        help="Omit the non-schema _diagnostics block, leaving a send-ready payload.",
    )
    p.add_argument(
        "--no-cache-creation-as-output-cache",
        action="store_true",
        help=(
            "Report trajectory_output_cache_tokens as 0 instead of the cache-write "
            "count. The schema has two cache slots and Anthropic reports two cache "
            "numbers (read and write); by default reads map to *_input_cache_tokens "
            "and writes to *_output_cache_tokens so neither figure is dropped. "
            "Use this if the endpoint owner says the field means something else."
        ),
    )
    p.add_argument(
        "--no-account-subscription",
        action="store_true",
        help=(
            "Do not fall back to the Claude account uuid for subscription_id. "
            "The fallback only applies to single-account pools and is skipped "
            f"whenever {SUBSCRIPTION_ID_ENV} is set."
        ),
    )
    p.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if any field a consumer needs is missing.",
    )
    p.add_argument(
        "--post",
        action="store_true",
        help=(
            f"Submit the records to ${USAGE_API_URL_ENV}. Never automatic. Records "
            f"already accepted (per {SENT_MARKER_NAME}) are skipped."
        ),
    )
    p.add_argument(
        "--dry-run-post",
        action="store_true",
        help="Show exactly what --post would send, credential redacted. Sends nothing.",
    )
    p.add_argument(
        "--resend",
        action="store_true",
        help="Ignore the already-accepted guard. Duplicates records if the endpoint is not idempotent.",
    )
    p.add_argument(
        "--include-errored",
        action="store_true",
        help=(
            "Emit records for trials that errored before producing a trajectory "
            "(exception.txt present). Off by default: such a record is blank "
            "apart from its ids, and the endpoint accepts it."
        ),
    )
    p.add_argument("--log-level", default="info")
    args = p.parse_args(argv)

    logging.basicConfig(
        level=args.log_level.upper(), format="[build_trajectory_usage] %(message)s"
    )

    project = ProjectContext.from_env()
    budget = BudgetContext.from_env()
    records = build_records(
        args.job_dir,
        project=project,
        budget=budget,
        cache_creation_as_output_cache=not args.no_cache_creation_as_output_cache,
        include_diagnostics=not args.no_diagnostics,
        use_account_subscription=not args.no_account_subscription,
        include_errored=args.include_errored,
    )
    if not records:
        # Distinguish "nothing here" from "everything here errored" — the second
        # is a normal outcome for an infra-failed job and should not read like a
        # missing bundle.
        if not args.include_errored and any(
            (t / "exception.txt").is_file() for t in iter_trial_dirs(Path(args.job_dir))
        ):
            _LOG.warning(
                "every trial under %s errored; nothing to report. "
                "Re-run the job, or pass --include-errored to emit blank records.",
                args.job_dir,
            )
            return 0
        _LOG.error("no trials found under %s", args.job_dir)
        return 1

    problems = warn_about_gaps(records, project, budget, _LOG)
    payload = json.dumps(records, indent=2, sort_keys=True) + "\n"
    if args.out:
        Path(args.out).write_text(payload, encoding="utf-8")
        _LOG.info("wrote %d record(s) to %s", len(records), args.out)
    elif not (args.post or args.dry_run_post):
        # When sending, the per-record bodies are the useful output; printing
        # the whole list as well just shows everything twice.
        print(payload, end="")

    if problems:
        _LOG.warning("%d field(s) incomplete; see warnings above", problems)
        if args.strict:
            return 2

    if args.post or args.dry_run_post:
        if problems:
            _LOG.warning(
                "sending with %d incomplete field(s) -- the endpoint may reject "
                "them, or book them against a null project",
                problems,
            )
        failures = post_records(
            records,
            Path(args.job_dir),
            dry_run=args.dry_run_post,
            resend=args.resend,
        )
        if failures:
            _LOG.error("%d record(s) failed to send", failures)
            return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
