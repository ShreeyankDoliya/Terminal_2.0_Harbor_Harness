"""Oracle and no-op agents that also leave an ATIF trajectory behind.

These bundles grade two channels: `test_output` (0.9) and a rubric `judge`
(0.1) whose judge reads `atif-trajectory = /logs/agent/trajectory.json`.
Harbor's stock `oracle` and `nop` agents write no trajectory at all, so
rewardkit raises `Trajectory not found` and *no* reward.json is written —
the test channel score is lost with it.

Both agents here write that file inside the environment so the artifact
channel can carry it into the separate verifier:

* `OracleWithTrajectory` runs the bundle's own `solution/solve.sh` exactly as
  `OracleAgent` does, then records the narration the reference solve printed
  (`agent/oracle.txt`) as the single agent step. That narration is the
  author's own account of the reference process and ends with the final
  figures, which is what the rubric's process and answer criteria ask about.
* `NopWithTrajectory` touches nothing and records an empty step list: an
  honest "agent submitted nothing" baseline.

Usage (the directory holding this file must be on PYTHONPATH):

    harbor run -a qc3_agents:OracleWithTrajectory --ak task_dir=/path/to/task \
        --artifact /logs/agent/trajectory.json ...
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import override

from harbor.agents.base import BaseAgent
from harbor.agents.oracle import OracleAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.trial.paths import EnvironmentPaths, TrialPaths

_TRAJECTORY_NAME = "trajectory.json"


async def _write_trajectory(
    environment: BaseEnvironment, logs_dir: Path, payload: dict
) -> None:
    """Place the trajectory in the environment and in the trial's agent logs."""
    text = json.dumps(payload, indent=2) + "\n"
    host_path = logs_dir / _TRAJECTORY_NAME
    logs_dir.mkdir(parents=True, exist_ok=True)
    host_path.write_text(text, encoding="utf-8")

    env_paths = EnvironmentPaths.for_os(environment.os)
    target = str(env_paths.agent_dir / _TRAJECTORY_NAME)
    with tempfile.NamedTemporaryFile(
        "w", suffix=".json", delete=False, encoding="utf-8"
    ) as handle:
        handle.write(text)
        staged = Path(handle.name)
    try:
        await environment.ensure_dirs([str(env_paths.agent_dir)], chmod=True)
        await environment.upload_file(source_path=staged, target_path=target)
    finally:
        staged.unlink(missing_ok=True)


class OracleWithTrajectory(OracleAgent):
    """`oracle`, plus the trajectory the rubric judge reads."""

    SUPPORTS_ATIF: bool = True

    @staticmethod
    @override
    def name() -> str:
        return "oracle-traj"

    def __init__(
        self,
        logs_dir: Path,
        task_dir: str | Path | None = None,
        trial_paths: TrialPaths | None = None,
        brief_file: str | Path | None = None,
        **kwargs,
    ):
        if task_dir is None:
            raise ValueError("pass the bundle with --ak task_dir=/path/to/task")
        # Two of these bundles ask for a final message the reference dispatcher
        # never prints (its criteria are `evaluation_target = final_answer`).
        # `--ak brief_file=...` appends that message as the closing step so the
        # rubric channel can be exercised; the file has to be written by hand.
        self._brief_file = Path(brief_file) if brief_file else None
        # A custom agent import path does not receive the trial paths the
        # factory hands the built-in oracle, but the agent logs dir *is* the
        # trial's agent dir, so the trial root is its parent.
        if trial_paths is None:
            trial_paths = TrialPaths(trial_dir=Path(logs_dir).parent)
        super().__init__(
            logs_dir=Path(logs_dir),
            task_dir=Path(task_dir),
            trial_paths=trial_paths,
            **kwargs,
        )

    @override
    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        await super().run(instruction, environment, context)

        narration = (self._trial_paths.agent_dir / "oracle.txt")
        text = (
            narration.read_text(encoding="utf-8", errors="replace")
            if narration.is_file()
            else ""
        )
        if not text.strip():
            text = "[the reference solution printed nothing]"
        steps = [{"step_id": 1, "source": "agent", "message": text}]
        if self._brief_file is not None:
            steps.append(
                {
                    "step_id": 2,
                    "source": "agent",
                    "message": self._brief_file.read_text(encoding="utf-8"),
                }
            )
        payload = {
            "agent": {"name": self.name(), "version": self.version()},
            "steps": steps,
        }
        await _write_trajectory(environment, self.logs_dir, payload)


class NopWithTrajectory(BaseAgent):
    """`nop`, plus an empty trajectory so the rubric channel can still score."""

    SUPPORTS_ATIF: bool = True
    SUPPORTS_WINDOWS: bool = True

    @staticmethod
    @override
    def name() -> str:
        return "nop-traj"

    @override
    def version(self) -> str:
        return "1.0.0"

    @override
    async def setup(self, environment: BaseEnvironment) -> None:
        return

    @override
    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        payload = {"agent": {"name": self.name(), "version": self.version()}, "steps": []}
        await _write_trajectory(environment, self.logs_dir, payload)
