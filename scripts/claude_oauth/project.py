"""Project / task provenance for a generated trajectory.

``profile.py`` answers *which subscription* produced a trajectory. This module
answers *what work it was for*: the project it belongs to, and the task and
trial that produced it. Together they form one metadata block a trajectory can
be tagged with.

Three of the fields have no source anywhere in the harness -- ``project_id``,
``project_type`` and ``team_type`` are business classifications, not properties
of a task -- so they are read from the environment, the same way the run
wrapper already reads ``ANUBIS_CC_ACCOUNT_POOL``::

    ANUBIS_PROJECT_ID     e.g. PRJ-512
    ANUBIS_PROJECT_TYPE   e.g. Technical
    ANUBIS_TEAM_TYPE      e.g. Projects

The rest are read from what a finished trial already records, so they are never
invented:

    task_id        task.toml's [task] name  (e.g. terminal-tasks/ledger-skew-reconciliation)
    trajectory_id  the trial name           (e.g. 55c08684-..._HkhpeN4)
    job_id         the job uuid
    model_name     the agent's model

SCOPE: this builds a metadata dict and nothing more. It performs no network
call of its own, posts nowhere, and writes no files. The field *names* echo the
Finance/Odoo vocabulary so the two line up later, but no part of that API is
implemented here -- in particular nothing here produces ``subscription_id``,
whose meaning is still unconfirmed (an Odoo billing record, or the Anthropic
account?). The account block is labelled ``account`` and carries the opaque
``account_uuid``, which is a fact we can actually establish.

Everything degrades to ``None`` rather than raising: metadata is a nice-to-have
and must never be able to fail a run.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

_LOG = logging.getLogger(__name__)

PROJECT_ID_ENV = "ANUBIS_PROJECT_ID"
PROJECT_TYPE_ENV = "ANUBIS_PROJECT_TYPE"
TEAM_TYPE_ENV = "ANUBIS_TEAM_TYPE"

BUDGET_TYPE_ENV = "ANUBIS_BUDGET_TYPE"
RFP_SUB_TYPE_ENV = "ANUBIS_RFP_SUB_TYPE"
PRODUCTION_MODE_ENV = "ANUBIS_PRODUCTION_MODE"

#: The consuming system's own subscription record id. Deliberately env-only:
#: it is a billing identifier owned by that system, and nothing in this harness
#: -- including the Claude ``account_uuid`` -- is known to be the same thing.
#: Guessing a mapping would book trajectories against the wrong subscription.
SUBSCRIPTION_ID_ENV = "ANUBIS_SUBSCRIPTION_ID"


#: Per-laptop config the run wrapper already reads. Consulted as a *fallback*
#: so a value set once works whether the caller came through
#: run-with-subscription.sh (which exports these) or invoked a script directly.
_CONF_PATH = Path.home() / ".anubis" / "subscription.env"


def _conf_value(name: str) -> Optional[str]:
    """Read ``name`` from subscription.env. Ignores comments; never raises."""
    try:
        text = _CONF_PATH.read_text(encoding="utf-8")
    except OSError:
        return None
    found: Optional[str] = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.strip() != name:
            continue
        value = value.strip().strip('"').strip("'")
        if value:
            found = value  # last assignment wins, as the shell helper does
    return found


def _env(name: str) -> Optional[str]:
    """Environment first, then the per-laptop config file."""
    value = os.environ.get(name, "").strip()
    return value or _conf_value(name)


def _lower(value: Optional[str]) -> Optional[str]:
    """Selection keys on the Odoo side are lowercase; accept either form."""
    return value.lower() if value else value


@dataclass(frozen=True)
class ProjectContext:
    """The business classification of a run. Sourced from the environment."""

    project_id: Optional[str] = None
    project_type: Optional[str] = None
    team_type: Optional[str] = None

    # Verified against the live ethara.project.trajectory.usage model.
    # ``project_id`` is a free-text char (existing records hold a project *name*,
    # e.g. "Kanao"), so it has no allowed-value list. These two are selections.
    PROJECT_TYPES = ("generalist", "technical")
    TEAM_TYPES = ("projects", "rl_env", "tooling")

    @classmethod
    def from_env(cls) -> "ProjectContext":
        return cls(
            project_id=_env(PROJECT_ID_ENV),
            project_type=_lower(_env(PROJECT_TYPE_ENV)),
            team_type=_lower(_env(TEAM_TYPE_ENV)),
        )

    def problems(self) -> list[str]:
        """Selection values the endpoint would reject. Reported, never raised."""
        issues: list[str] = []
        if self.project_type and self.project_type not in self.PROJECT_TYPES:
            issues.append(
                f"{PROJECT_TYPE_ENV}={self.project_type!r} is not one of {self.PROJECT_TYPES}"
            )
        if self.team_type and self.team_type not in self.TEAM_TYPES:
            issues.append(
                f"{TEAM_TYPE_ENV}={self.team_type!r} is not one of {self.TEAM_TYPES}"
            )
        return issues

    @property
    def is_complete(self) -> bool:
        """Whether every field was supplied.

        Callers that need a fully-classified run should check this and warn;
        the module itself never fails on a partial context, because a missing
        classification is not a reason to lose a trajectory.
        """
        return all((self.project_id, self.project_type, self.team_type))

    def missing(self) -> list[str]:
        """Env var names that were not set, for a useful warning."""
        pairs = (
            (PROJECT_ID_ENV, self.project_id),
            (PROJECT_TYPE_ENV, self.project_type),
            (TEAM_TYPE_ENV, self.team_type),
        )
        return [name for name, value in pairs if not value]

    def to_metadata(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "project_type": self.project_type,
            "team_type": self.team_type,
        }


@dataclass(frozen=True)
class BudgetContext:
    """Budget classification of a run. Sourced from the environment.

        ANUBIS_BUDGET_TYPE       "RFP" | "Production"
        ANUBIS_RFP_SUB_TYPE      "Testing" | "Sampling"      (RFP only)
        ANUBIS_PRODUCTION_MODE   "Singlephase" | "Multiphase" (Production only)

    ``is_phase_based`` is *derived*, never read from the environment: it is
    true exactly when ``production_mode`` is "Multiphase". Deriving it removes
    the possibility of a run declaring "Singlephase" and "phase based" at once,
    which no consumer could resolve.

    The unused branch serialises as ``""`` rather than ``null`` because that is
    what the consuming schema specifies for a non-applicable field.
    """

    budget_type: Optional[str] = None
    rfp_sub_type: Optional[str] = None
    production_mode: Optional[str] = None

    # Verified against the live ethara.project.trajectory.usage model on
    # projects-stage.ethara.ai (Odoo 19). These are LOWERCASE selection keys.
    # The published HTML documentation shows "RFP" / "Testing" / "Singlephase";
    # those are display labels, not the stored values, and the endpoint rejects
    # them. Input is lower-cased on the way in so either form works.
    BUDGET_TYPES = ("rfp", "production")
    RFP_SUB_TYPES = ("testing", "sampling")
    PRODUCTION_MODES = ("singlephase", "multiphase")

    @classmethod
    def from_env(cls) -> "BudgetContext":
        return cls(
            budget_type=_lower(_env(BUDGET_TYPE_ENV)),
            rfp_sub_type=_lower(_env(RFP_SUB_TYPE_ENV)),
            production_mode=_lower(_env(PRODUCTION_MODE_ENV)),
        )

    @property
    def is_phase_based(self) -> bool:
        return self.production_mode == "multiphase"

    def problems(self) -> list[str]:
        """Human-readable rule violations. Empty means the classification is coherent.

        Reported rather than raised: an inconsistent budget tag is worth a loud
        warning, but it is not a reason to discard a trajectory that already cost
        real money to produce.
        """
        issues: list[str] = []
        if not self.budget_type:
            issues.append(f"{BUDGET_TYPE_ENV} is unset")
            return issues
        if self.budget_type not in self.BUDGET_TYPES:
            issues.append(
                f"{BUDGET_TYPE_ENV}={self.budget_type!r} is not one of {self.BUDGET_TYPES}"
            )
            return issues

        if self.budget_type == "rfp":
            if self.rfp_sub_type not in self.RFP_SUB_TYPES:
                issues.append(
                    f"budget_type=rfp requires {RFP_SUB_TYPE_ENV} in {self.RFP_SUB_TYPES}; "
                    f"got {self.rfp_sub_type!r}"
                )
            if self.production_mode:
                issues.append(
                    f"budget_type=rfp requires {PRODUCTION_MODE_ENV} to be unset; "
                    f"got {self.production_mode!r}"
                )
        else:  # production
            if self.production_mode not in self.PRODUCTION_MODES:
                issues.append(
                    f"budget_type=production requires {PRODUCTION_MODE_ENV} in "
                    f"{self.PRODUCTION_MODES}; got {self.production_mode!r}"
                )
            if self.rfp_sub_type:
                issues.append(
                    f"budget_type=production requires {RFP_SUB_TYPE_ENV} to be unset; "
                    f"got {self.rfp_sub_type!r}"
                )
        return issues

    @property
    def is_valid(self) -> bool:
        return not self.problems()

    def to_metadata(self) -> dict[str, Any]:
        # An unset Odoo selection stores as False, not "". Both existing records
        # on the live instance show `"production_mode": false`, so False is what
        # the endpoint round-trips; "" would be an invalid selection key.
        return {
            "budget_type": self.budget_type,
            "rfp_sub_type": self.rfp_sub_type or False,
            "production_mode": self.production_mode or False,
            "is_phase_based": self.is_phase_based,
        }


@dataclass(frozen=True)
class TrialIdentity:
    """What a finished trial records about itself. Never invented."""

    trajectory_id: Optional[str] = None
    task_id: Optional[str] = None
    task_path: Optional[str] = None
    job_id: Optional[str] = None
    agent_name: Optional[str] = None
    model_name: Optional[str] = None

    @classmethod
    def from_trial_dir(cls, trial_dir: str | Path) -> "TrialIdentity":
        """Read a trial's own ``config.json``; unreadable fields stay ``None``."""
        path = Path(trial_dir)
        config = _read_json(path / "config.json") or {}
        agent = config.get("agent") if isinstance(config.get("agent"), dict) else {}
        task = config.get("task") if isinstance(config.get("task"), dict) else {}
        task_path = task.get("path")

        return cls(
            trajectory_id=config.get("trial_name") or path.name,
            task_id=_task_name(task_path, trial_dir=path),
            task_path=task_path,
            job_id=config.get("job_id"),
            agent_name=agent.get("name"),
            model_name=agent.get("model_name"),
        )

    def to_metadata(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "trajectory_id": self.trajectory_id,
            "job_id": self.job_id,
            "model_name": self.model_name,
            "agent_name": self.agent_name,
        }


def _read_json(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        _LOG.debug("could not read %s: %s", path, e)
        return None


def _task_name(task_path: Optional[str], *, trial_dir: Path) -> Optional[str]:
    """The task's declared ``[task] name``, falling back to its directory name.

    ``task.path`` in a trial config is relative to wherever harbor was invoked,
    which is not necessarily where we are now, so the harness root is also
    tried: a trial lives at ``<root>/<jobs_dir>/<job>/<trial>``.
    """
    if not task_path:
        return None
    candidates = [Path(task_path)]
    # <trial>/../../.. == the directory harbor ran from, for a default layout.
    candidates.append(trial_dir.resolve().parents[2] / task_path)
    for candidate in candidates:
        toml_path = candidate / "task.toml"
        if not toml_path.is_file():
            continue
        name = _task_name_from_toml(toml_path)
        if name:
            return _bare_task_name(name)
    return Path(task_path).name


def _bare_task_name(name: str) -> str:
    """The task's own name, without the collection it is declared under.

    ``[task] name`` is namespaced -- "terminal-tasks/ledger-skew-reconciliation"
    -- but the directory-name fallback below is not, so the two arrive at the
    consumer in different shapes and a Task ID column shows both. The namespace
    is a property of the collection, not an identifier of the task, and the
    trajectory id already carries the bare form ("ledger-skew-reconciliation__
    <suffix>"), so the bare name is what makes the two paths agree.

    A name that is nothing but a namespace, or that ends in a separator, is
    left alone: there is no bare name to recover and returning "" would report
    a task with no identity at all.
    """
    bare = name.rsplit("/", 1)[-1].strip()
    return bare or name


def _task_name_from_toml(toml_path: Path) -> Optional[str]:
    try:
        import tomllib

        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, ImportError) as e:
        _LOG.debug("could not parse %s: %s", toml_path, e)
        return None
    task = data.get("task")
    if isinstance(task, dict):
        name = task.get("name")
        if isinstance(name, str) and name:
            return name
    return None


def _now_iso() -> str:
    """Timezone-aware ISO 8601, matching the local offset (e.g. +05:30)."""
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def build_trial_metadata(
    trial_dir: str | Path,
    *,
    project: Optional[ProjectContext] = None,
    account: Optional[Any] = None,
    include_pii: Optional[bool] = None,
    generated_at: Optional[str] = None,
) -> dict[str, Any]:
    """One metadata block for a finished trial. Never raises.

    ``account`` is a ``profile.AccountInfo`` (or ``None``); it is *not* fetched
    here, so this function stays offline and a caller decides whether an
    identity lookup is worth a round-trip. ``generated_at`` is injectable to
    keep callers testable.
    """
    project = project if project is not None else ProjectContext.from_env()
    identity = TrialIdentity.from_trial_dir(trial_dir)

    metadata: dict[str, Any] = {
        **project.to_metadata(),
        **identity.to_metadata(),
        "generated_at": generated_at or _now_iso(),
    }
    if account is not None:
        try:
            metadata["account"] = account.to_metadata(include_pii=include_pii)
        except Exception as e:  # noqa: BLE001 - metadata must never break a run
            _LOG.debug("could not serialise account info: %s", e)
            metadata["account"] = None
    else:
        metadata["account"] = None
    return metadata


def iter_trial_dirs(job_dir: str | Path) -> list[Path]:
    """Trial directories inside a job bundle, in a stable order.

    Three layouts exist and all must work. While a job runs, trials sit directly
    under the job dir. Afterwards ``reshape_trajectories.py`` -- which the run
    wrapper always invokes -- moves them into ``trajectory/<model>/Run <N>/``,
    and bundles reshaped before the model directory existed hold them at
    ``trajectory/Run <N>/``. Looking only at the top level would therefore find
    nothing on any *finished* bundle, which is the only kind worth tagging.
    """
    root = Path(job_dir)
    if not root.is_dir():
        return []

    def _trials_in(parent: Path) -> list[Path]:
        if not parent.is_dir():
            return []
        return sorted(
            p for p in parent.iterdir() if p.is_dir() and (p / "config.json").is_file()
        )

    def _runs_under(parent: Path) -> list[Path]:
        """Trials one level below *parent*, i.e. inside the model directory.

        The model directory itself carries the job-level config.json, so it
        satisfies _trials_in() and has to be looked *through* rather than at.
        """
        found: list[Path] = []
        for child in sorted(p for p in parent.iterdir() if p.is_dir()):
            found.extend(_trials_in(child))
        return found

    if _trials_in(root):
        return _trials_in(root)

    trajectory = root / "trajectory"
    if not trajectory.is_dir():
        return []

    # Prefer the runs themselves over the model directory that contains them.
    nested = _runs_under(trajectory)
    if nested:
        return nested
    return _trials_in(trajectory)


def main(argv: list[str] | None = None) -> int:
    """``python -m claude_oauth.project <job-or-trial-dir> [--with-account]``."""
    p = argparse.ArgumentParser(prog="python -m claude_oauth.project")
    p.add_argument("path", help="A job bundle directory, or a single trial directory.")
    p.add_argument(
        "--with-account",
        action="store_true",
        help="Also resolve the Claude account (one network call; omitted by default).",
    )
    p.add_argument(
        "--pii", action="store_true", help="Include name/email in the account block."
    )
    p.add_argument("--log-level", default="warning")
    args = p.parse_args(argv)

    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    project = ProjectContext.from_env()
    if not project.is_complete:
        _LOG.warning(
            "project classification incomplete; unset: %s", ", ".join(project.missing())
        )

    account = None
    if args.with_account:
        from .profile import AccountInfoResolver, resolve_provider_from_env

        account = AccountInfoResolver().resolve_current(resolve_provider_from_env())

    root = Path(args.path)
    trials = iter_trial_dirs(root)
    if not trials and (root / "config.json").is_file():
        trials = [root]
    if not trials:
        print(f"no trials found under {root}")
        return 1

    out = [
        build_trial_metadata(
            t, project=project, account=account, include_pii=args.pii or None
        )
        for t in trials
    ]
    print(json.dumps(out if len(out) > 1 else out[0], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
