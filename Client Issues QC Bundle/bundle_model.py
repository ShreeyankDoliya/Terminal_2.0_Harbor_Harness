"""Parsed view of one input bundle shared by every client-issue checker.

Run: imported by the item<N>_qc.py scripts; not run directly.
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

import ast
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import assert_never

from bundle_files import (
    TomlFile,
    TomlTable,
    load_toml,
    normalise,
    number_at,
    read_text,
    strings_at,
    table_at,
    tables_at,
    text_at,
)
from grading_terms import judged_target
from shipped_image import ShippedImage, shipped_image
from source_scan import criterion_call, criterion_description, dotted, number_value


@dataclass(frozen=True, slots=True)
class Criterion:
    ident: str
    name: str
    description: str
    weight: float
    target: str
    kind: str
    keys: frozenset[str]

    @property
    def positive(self) -> bool:
        return self.weight > 0

    @property
    def label(self) -> str:
        return self.name or self.ident or self.description[:40]


@dataclass(frozen=True, slots=True)
class JudgeSpec:
    file: TomlFile
    settings: TomlTable
    scoring: TomlTable
    criteria: tuple[Criterion, ...]


@dataclass(frozen=True, slots=True)
class TaskSpec:
    name: str
    artifacts: tuple[str, ...]
    verifier_mode: str
    agent_timeout: float | None
    agent_user: str
    verifier_user: str
    platforms: tuple[str, ...]
    env_image: str
    tests_image: str


@dataclass(frozen=True, slots=True)
class Requirement:
    ident: str
    statement: str
    quote: str
    observable: str
    graded_by: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ManifestMissing:
    pass


@dataclass(frozen=True, slots=True)
class ManifestInvalid:
    reason: str


@dataclass(frozen=True, slots=True)
class ManifestParsed:
    requirements: tuple[Requirement, ...]


type Manifest = ManifestMissing | ManifestInvalid | ManifestParsed


def _criterion(entry: TomlTable) -> Criterion:
    annotations = entry.get("annotations")
    annotations_map = annotations if isinstance(annotations, dict) else {}
    weight_raw = entry.get("weight", 1.0)
    weight = float(weight_raw) if isinstance(weight_raw, int | float) and not isinstance(weight_raw, bool) else 1.0
    description = str(entry.get("description", ""))
    return Criterion(
        ident=str(entry.get("id", "")),
        name=str(entry.get("name", "")),
        description=description,
        weight=weight,
        target=str(annotations_map.get("evaluation_target") or judged_target(description)),
        kind=str(annotations_map.get("type", "")),
        keys=frozenset(entry.keys()),
    )


def _user(table: TomlTable) -> str:
    value = table.get("user")
    return "" if value is None or isinstance(value, bool) else str(value)


def _artifacts(table: TomlTable) -> tuple[str, ...]:
    out: list[str] = []
    for item in table.get("artifacts", []) if isinstance(table.get("artifacts"), list) else []:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict) and isinstance(item.get("path"), str):
            out.append(item["path"])
    return tuple(out)


def _manifest(file: TomlFile) -> Manifest:
    if not file.present:
        return ManifestMissing()
    if file.error:
        return ManifestInvalid(file.error)
    entries = tables_at(file.table, "requirement")
    if not entries:
        return ManifestInvalid("no [[requirement]] entries")
    requirements = tuple(
        Requirement(
            ident=text_at(entry, "id"),
            statement=text_at(entry, "statement"),
            quote=text_at(entry, "instruction_quote"),
            observable=text_at(entry, "observable"),
            graded_by=strings_at(entry, "graded_by"),
        )
        for entry in entries
    )
    return ManifestParsed(requirements=requirements)


class Bundle:
    def __init__(self, root: Path) -> None:
        self.root = root

    @cached_property
    def name(self) -> str:
        return self.root.name

    @cached_property
    def instruction(self) -> str:
        return read_text(self.root / "instruction.md")

    @cached_property
    def instruction_norm(self) -> str:
        return normalise(self.instruction)

    @cached_property
    def _task_file(self) -> TomlFile:
        return load_toml(self.root / "task.toml")

    @cached_property
    def task(self) -> TaskSpec:
        table = self._task_file.table
        task = table_at(table, "task")
        verifier = table_at(table, "verifier")
        agent = table_at(table, "agent")
        return TaskSpec(
            name=text_at(task, "name"),
            artifacts=_artifacts(table),
            verifier_mode=text_at(verifier, "environment_mode"),
            agent_timeout=number_at(agent, "timeout_sec"),
            agent_user=_user(agent),
            verifier_user=_user(verifier),
            platforms=strings_at(table_at(table, "metadata"), "platforms"),
            env_image=text_at(table_at(table, "environment"), "docker_image"),
            tests_image=text_at(table_at(verifier, "environment"), "docker_image"),
        )

    @cached_property
    def _judge_file(self) -> TomlFile:
        return load_toml(self.root / "tests" / "judge.toml")

    @cached_property
    def judge(self) -> JudgeSpec:
        file = self._judge_file
        settings = table_at(file.table, "judge")
        scoring = table_at(file.table, "scoring")
        criteria = tuple(_criterion(entry) for entry in tables_at(file.table, "criterion"))
        return JudgeSpec(file=file, settings=settings, scoring=scoring, criteria=criteria)

    @cached_property
    def manifest(self) -> Manifest:
        return _manifest(load_toml(self.root / "solution" / "requirements.toml"))

    @cached_property
    def requirements(self) -> tuple[Requirement, ...]:
        match self.manifest:
            case ManifestMissing():
                return ()
            case ManifestInvalid():
                return ()
            case ManifestParsed(requirements=requirements):
                return requirements
            case unreachable:
                assert_never(unreachable)

    @cached_property
    def test_source(self) -> str:
        return read_text(self.root / "tests" / "test_output.py")

    @cached_property
    def _test_parse(self) -> tuple[ast.Module, str]:
        if not self.test_source:
            return (ast.Module(body=[], type_ignores=[]), "")
        try:
            return (ast.parse(self.test_source), "")
        except SyntaxError as exc:
            return (ast.Module(body=[], type_ignores=[]), str(exc))

    @cached_property
    def test_tree(self) -> ast.Module:
        return self._test_parse[0]

    @cached_property
    def test_parse_error(self) -> str:
        return self._test_parse[1]

    @cached_property
    def checks(self) -> Mapping[str, ast.FunctionDef]:
        out: dict[str, ast.FunctionDef] = {}
        for node in self.test_tree.body:
            if isinstance(node, ast.FunctionDef) and criterion_call(node) is not None:
                out[node.name] = node
        return out

    @cached_property
    def registrations(self) -> Mapping[str, float]:
        constants = {}
        out: dict[str, float] = {}
        for node in self.test_tree.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                chain = dotted(node.value.func)
                parts = chain.split(".")
                if len(parts) >= 2 and parts[0] == "criteria":
                    weight_node = None
                    for keyword in node.value.keywords:
                        if keyword.arg == "weight":
                            weight_node = keyword.value
                    weight = 1.0
                    if weight_node is not None:
                        resolved = number_value(weight_node, constants)
                        weight = resolved if resolved is not None else 1.0
                    out[parts[1]] = weight
        return out

    @cached_property
    def test_positive_total(self) -> float:
        return sum(weight for weight in self.registrations.values() if weight > 0)

    @cached_property
    def judge_positive_total(self) -> float:
        return sum(c.weight for c in self.judge.criteria if c.weight > 0)

    @cached_property
    def reward(self) -> TomlFile:
        return load_toml(self.root / "tests" / "reward.toml")

    @cached_property
    def channel_weights(self) -> Mapping[str, float]:
        rewards = tables_at(self.reward.table, "reward")
        if not rewards:
            return {}
        weights = rewards[0].get("weights")
        if not isinstance(weights, dict):
            return {}
        out: dict[str, float] = {}
        for key, value in weights.items():
            if isinstance(value, bool):
                continue
            if isinstance(value, int | float):
                out[key] = float(value)
        return out

    @cached_property
    def image(self) -> ShippedImage:
        return shipped_image(self.root / "environment")

    @cached_property
    def corpus(self) -> str:
        parts = [self.instruction]
        for image_path, text in self.image.texts():
            parts.append(image_path)
            if text:
                parts.append(text)
        return normalise("\n".join(parts))

    @cached_property
    def truth(self) -> str:
        return read_text(self.root / "solution" / "TRUTH.md")

    def in_corpus(self, text: str) -> bool:
        return normalise(text) in self.corpus
