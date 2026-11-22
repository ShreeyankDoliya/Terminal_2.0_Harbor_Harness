import re
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest


QC = Path(__file__).resolve().parents[1]


def gate_status(script: str, bundle: Path, check: str) -> list[str]:
    result = subprocess.run(
        [sys.executable, str(QC / script), str(bundle)],
        capture_output=True, text=True, timeout=10, check=False,
    )
    assert result.returncode in (0, 1), result.stderr
    return re.findall(rf"^(\w+) \[{re.escape(check)}\]", result.stdout, re.MULTILINE)


@pytest.mark.parametrize(("location", "expected"), [
    ("dockerfile", "WARN"),
    ("uncopied-sibling", "WARN"),
    ("build-stage", "WARN"),
    ("text", "pass"),
    ("zip", "pass"),
])
def test_ex_token_requires_agent_visible_input(tmp_path: Path, location: str, expected: str) -> None:
    token = "settlement_marker"
    env = tmp_path / "environment"
    data = env / "data"
    data.mkdir(parents=True)
    (data / "reference.txt").write_text("Sample input", encoding="utf-8")
    dockerfile = "FROM python:3.12-slim\nCOPY --chown=1000:1000 ./data/reference.txt /app/\n"
    if location == "dockerfile":
        dockerfile += f"# {token}\n"
    if location in {"uncopied-sibling", "build-stage"}:
        (data / "draft.txt").write_text(token, encoding="utf-8")
    if location == "build-stage":
        dockerfile = (
            "FROM python:3.12-slim AS builder\nCOPY data/draft.txt /tmp/\n" + dockerfile
        )
    if location == "text":
        (data / "reference.txt").write_text(token, encoding="utf-8")
    if location == "zip":
        with ZipFile(data / "project.zip", "w") as archive:
            archive.writestr("project/settings.txt", token)
        dockerfile = "FROM python:3.12-slim\nCOPY data/ /app/data/\n"
    (env / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    (tmp_path / "instruction.md").write_text("Read the shipped input.", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_output.py").write_text(
        f"def matches(value):\n    return value == {token!r}\n", encoding="utf-8",
    )

    assert gate_status("traceability_qc.py", tmp_path, "EX-2") == [expected]


@pytest.mark.parametrize(("contract", "expected"), [
    ("A field with surrounding spaces fails the row.", "WARN"),
    ("Trim surrounding whitespace from every field.", "pass"),
    ("Fields are comma separated.", "pass"),
])
def test_ex4_flags_trimming_a_whitespace_rule(tmp_path: Path, contract: str, expected: str) -> None:
    env = tmp_path / "environment"
    (env / "docs").mkdir(parents=True)
    (env / "docs" / "contract.md").write_text(contract, encoding="utf-8")
    (env / "Dockerfile").write_text("FROM python:3.12-slim\nCOPY docs/ /app/docs/\n", encoding="utf-8")
    (tmp_path / "instruction.md").write_text("Follow the contract.", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_output.py").write_text(
        "def field(raw):\n    return raw.strip()\n", encoding="utf-8",
    )

    assert gate_status("traceability_qc.py", tmp_path, "EX-4") == [expected]


@pytest.mark.parametrize(("minor", "expected"), [(10, "FAIL"), (12, "pass")])
def test_k6_checks_platform_qualified_python_tag(tmp_path: Path, minor: int, expected: str) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "Dockerfile").write_text(
        f"FROM --platform=linux/amd64 public.ecr.aws/docker/library/python:3.{minor}-slim"
        f"@sha256:{'a' * 64} AS verifier\nCOPY . /tests/\n",
        encoding="utf-8",
    )

    assert gate_status("tests_qc.py", tmp_path, "K6") == [expected]


@pytest.mark.parametrize("weight", [3, -3])
def test_j14_rejects_state_change_for_either_weight_sign(tmp_path: Path, weight: int) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "judge.toml").write_text(f"""\
[judge]
judge = "openai/gpt-5.6-sol"
mode = "batched"
timeout = 300
atif-trajectory = "/logs/agent/trajectory.json"
weight = 1.0

[scoring]
aggregation = "weighted-sum"

[[criterion]]
id = "R1"
name = "persisted_report"
description = "The agent saves the report."
type = "binary"
weight = {weight}

[criterion.annotations]
mode = "judged"
type = "task completion"
evaluation_target = "state_change"
importance = "important"
""", encoding="utf-8")

    assert gate_status("judge_qc.py", tmp_path, "J14") == ["FAIL"]
