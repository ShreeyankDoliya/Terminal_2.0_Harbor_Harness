#!/usr/bin/env python3
"""Client Item 6 runtime surface - test.sh, verifier Dockerfile, input mounts, subprocess timeouts.

Run as part of item6_qc.py.
Exit: through run_checker (0 pass, 1 fail, 2 usage).
"""
from __future__ import annotations

import ast
import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Final

from bundle_files import read_text
from bundle_model import Bundle
from qc_report import Finding, fail, ok, warn
from source_scan import (
    docstring_ids,
    dotted,
    function_owners,
    tail,
    timeout_handler_ids,
)

_RUN_LINE: Final = re.compile(
    r"^exec\s+rewardkit\s+/tests/?\s+--workspace\s+/app/?\s+"
    r"--output\s+/logs/verifier/reward\.json\s*$"
)
_SKIP: Final = re.compile(r"\bSKIP[_A-Z]*\b")
_EXIT_RETURN: Final = re.compile(r"\b(?:exit|return)\b")
_REWARD_FILE: Final = re.compile(r"\breward[\w-]*\.(?:txt|json)\b")
_SOURCE_APP: Final = re.compile(r"(?:^|[\s;&|])(?:source|\.)\s+/app/\S+")
_PATH_LEAK: Final = re.compile(
    r"\bPATH=[^\n]*?(?:/app|\$PWD|(?<=[=:\"'])\.(?=[:\"'\s]|$))"
)
_HARBOR_RK: Final = re.compile(r"harbor-rewardkit\S*")
_LITELLM: Final = re.compile(r"\blitellm[=<>]*[\w.=<>,]*")
_COPY_TESTS: Final = re.compile(r"^\s*COPY\s+(?:--\S+\s+)*\./?\s+/tests/?\s*$")
_FROM: Final = re.compile(
    r"^\s*FROM\s+(.+?)(?:\s+AS\s+\S+)?\s*$", re.MULTILINE | re.IGNORECASE
)
_PYTHON_BASE: Final = re.compile(r"python[:\-](\d+)\.(\d+)")
_USER: Final = re.compile(r"^\s*USER\s+(\S+)\s*$", re.MULTILINE | re.IGNORECASE)
_RUN_AS: Final = "1000:1000"
_PLATFORMS: Final = ("linux/amd64", "linux/arm64")
_LITELLM_COST: Final = re.compile(
    r"^ENV\s+LITELLM_LOCAL_MODEL_COST_MAP=(?:True|true|1)\s*$", re.MULTILINE
)
_GUARD: Final = re.compile(
    r"\.exists\(\)|\.is_dir\(\)|\.is_file\(\)"
    r"|os\.path\.(?:exists|isdir|isfile)"
    r"|os\.environ|environ\.get"
)
_RK_PIN: Final = "harbor-rewardkit==0.2.1"
_LITELLM_PIN: Final = "litellm==1.105.0"
_LITELLM_BAD: Final = frozenset({"litellm==1.107.0"})
_PIP_ALIASES: Final[dict[str, str]] = {"yaml": "pyyaml", "PIL": "pillow", "cv2": "opencv", "sklearn": "scikit-learn", "bs4": "beautifulsoup4", "dateutil": "python-dateutil", "Crypto": "pycryptodome"}
_TIMEOUT_TAILS: Final = frozenset({"run", "call", "check_call", "check_output"})
_WAIT_TAILS: Final = frozenset({"communicate", "wait"})
_SKIP_MODS: Final = frozenset({"test_output", "rewardkit"})


def _code_lines(text: str) -> list[tuple[int, str]]:
    return [
        (number, raw.rstrip())
        for number, raw in enumerate(text.splitlines(), start=1)
        if raw.strip() and not raw.strip().startswith("#")
    ]


def _test_sh_line_issues(number: int, line: str) -> Iterable[Finding]:
    stripped = line.strip()
    first = stripped.split()[0] if stripped.split() else ""
    if _SKIP.search(line):
        yield fail("I6-1", f"tests/test.sh:{number} uses a SKIP switch; grader may be bypassed.")
    if _EXIT_RETURN.search(line) and "rewardkit" not in line:
        yield fail(
            "I6-1",
            f"tests/test.sh:{number} uses 'exit' or 'return' before the rewardkit line; reward may not be written.",
        )
    if first != "rm" and _REWARD_FILE.search(line) and "rewardkit" not in line:
        yield fail(
            "I6-1",
            f"tests/test.sh:{number} writes a reward file outside the rewardkit exec line.",
        )
    if _SOURCE_APP.search(line):
        yield fail("I6-1", f"tests/test.sh:{number} sources from /app; agent could hijack the grader.")
    if _PATH_LEAK.search(line):
        yield fail("I6-1", f"tests/test.sh:{number} puts an agent-writable path on PATH.")


def _test_sh_findings(bundle: Bundle) -> Iterable[Finding]:
    path = bundle.root / "tests" / "test.sh"
    if not path.is_file():
        yield fail("I6-1", "tests/test.sh is missing; verifier has no entrypoint to rewardkit.")
        return
    text = read_text(path)
    code = _code_lines(text)
    runs = [(n, line) for n, line in code if "rewardkit" in line]
    if not runs:
        yield fail("I6-1", "tests/test.sh never invokes rewardkit; no reward.json will be written.")
    elif len(runs) > 1:
        yield fail(
            "I6-1",
            f"tests/test.sh calls rewardkit on {len(runs)} lines; only the final exec line should remain.",
        )
    if code:
        last_num, last = code[-1]
        if not _RUN_LINE.match(last.strip()):
            yield fail(
                "I6-1",
                f"tests/test.sh:{last_num} last code line is {last.strip()!r}; required is "
                "'exec rewardkit /tests --workspace /app --output /logs/verifier/reward.json'.",
            )
    for number, line in code:
        yield from _test_sh_line_issues(number, line)


def _from_findings(text: str) -> Iterable[Finding]:
    match = _FROM.search(text)
    if not match:
        yield fail("I6-5", "tests/Dockerfile has no FROM instruction; image cannot be built.")
        return
    source = match.group(1).strip()
    python_match = _PYTHON_BASE.search(source)
    if python_match:
        major, minor = int(python_match.group(1)), int(python_match.group(2))
        if (major, minor) < (3, 12):
            yield fail(
                "I6-5",
                f"tests/Dockerfile base is python:{major}.{minor}; CL-15 requires 3.12 or newer (client 26a9a5dd).",
            )
    if "@sha256:" not in source:
        yield warn("I6-5", "tests/Dockerfile FROM has no @sha256: digest pin; image may drift.")


def _pin_findings(text: str, judge_present: bool) -> Iterable[Finding]:
    for match in _HARBOR_RK.finditer(text):
        token = match.group(0).rstrip(",")
        if token != _RK_PIN:
            yield fail("I6-5", f"tests/Dockerfile: harbor-rewardkit is {token!r}; CL-15 requires {_RK_PIN!r}.")
    litellm_hits = [match.group(0).rstrip(",") for match in _LITELLM.finditer(text)]
    pinned = False
    for token in litellm_hits:
        if token in _LITELLM_BAD:
            yield fail("I6-5", f"tests/Dockerfile pins {token!r}; this version deadlocks rewardkit.")
        if token == _LITELLM_PIN:
            pinned = True
    if judge_present and not _LITELLM_COST.search(text):
        yield fail(
            "I6-5",
            "tests/Dockerfile has no 'ENV LITELLM_LOCAL_MODEL_COST_MAP=True'; judge import may hit network and time out.",
        )
    if judge_present and litellm_hits and not pinned:
        yield warn("I6-5", f"tests/Dockerfile does not pin {_LITELLM_PIN!r}; 1.107.0 is quarantined.")


def _modules_imported(tree: ast.Module) -> frozenset[str]:
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):  # noqa: IF_VARIANT_OK - filtering walk
            for alias in node.names:
                modules.add(alias.name.split(".")[0])
        if isinstance(node, ast.ImportFrom):  # noqa: IF_VARIANT_OK - filtering walk
            if node.level > 0 or not node.module:
                continue
            modules.add(node.module.split(".")[0])
    return frozenset(modules)


def _import_findings(bundle: Bundle, text: str) -> Iterable[Finding]:
    for module in _modules_imported(bundle.test_tree):
        if module in sys.stdlib_module_names or module in _SKIP_MODS:
            continue
        candidates = {module, module.replace("_", "-"), _PIP_ALIASES.get(module, module)}
        if not any(candidate in text for candidate in candidates):
            yield fail(
                "I6-5",
                f"tests/Dockerfile does not install {module!r} used by tests/test_output.py.",
            )


def _dockerfile_findings(bundle: Bundle) -> Iterable[Finding]:
    path = bundle.root / "tests" / "Dockerfile"
    if not path.is_file():
        yield fail("I6-5", "tests/Dockerfile is missing; verifier image cannot be built.")
        return
    text = read_text(path)
    yield from _from_findings(text)
    final_stage = re.split(r"^\s*FROM\s", text, flags=re.MULTILINE | re.IGNORECASE)[-1]
    users = _USER.findall(final_stage)
    if not users or users[-1] != _RUN_AS:
        found = users[-1] if users else "no USER"
        yield fail("I6-5", f"tests/Dockerfile final stage ends with {found!r}; it must end with 'USER {_RUN_AS}'.")
    if not any(_COPY_TESTS.match(line) for line in text.splitlines()):
        yield fail("I6-5", "tests/Dockerfile has no 'COPY . /tests/'; test files not shipped to verifier.")
    judge_present = (bundle.root / "tests" / "judge.toml").is_file()
    yield from _pin_findings(text, judge_present)
    yield from _import_findings(bundle, text)


def _task_toml_findings(bundle: Bundle) -> Iterable[Finding]:
    task = bundle.task
    if task.agent_user != _RUN_AS:
        yield fail("I6-11", f"task.toml [agent].user is {task.agent_user or 'unset'!r}; it must be {_RUN_AS!r}.")
    if task.verifier_user != "root":
        yield fail("I6-11", f"task.toml [verifier].user is {task.verifier_user or 'unset'!r}; it must be 'root'.")
    missing = [platform for platform in _PLATFORMS if platform not in task.platforms]
    if missing:
        yield fail("I6-11", f"task.toml [metadata].platforms lacks {', '.join(missing)}; both arches ship.")


def _pin_status(bundle: Bundle) -> Iterable[Finding]:
    images = [("[environment]", bundle.task.env_image)]
    if bundle.task.verifier_mode == "separate":
        images.append(("[verifier.environment]", bundle.task.tests_image))
    for table, image in images:
        if "@sha256:" not in image:
            yield warn(
                "I6-12",
                f"task.toml {table}.docker_image is not pinned by digest yet; pin it once the image is pushed.",
            )
        else:
            yield ok(
                "I6-12",
                f"task.toml {table}.docker_image is digest-pinned; confirm the digest with"
                " 'aws ecr batch-get-image', not the build output.",
            )


def _match_mount(value: str, mounts: tuple[str, ...]) -> str:
    for mount in mounts:
        if value == mount or value.startswith(mount + "/"):
            return mount
    return ""


def _separate_mode_findings(bundle: Bundle) -> Iterable[Finding]:
    if bundle.task.verifier_mode != "separate":
        return
    mounts = tuple(sorted(bundle.image.mounts, key=len, reverse=True))
    if not mounts:
        return
    tree = bundle.test_tree
    owners = function_owners(tree)
    docstrings = docstring_ids(tree)
    sources: dict[int, str] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if id(node) in docstrings:
            continue
        mount = _match_mount(node.value, mounts)
        if not mount:
            continue
        owner = owners.get(id(node))
        line = getattr(node, "lineno", 0)
        if owner is None:
            yield warn(
                "I6-6",
                f"tests/test_output.py:{line} module-level constant {node.value!r} references input mount {mount!r} not available in separate-mode verifier.",
            )
            continue
        key = id(owner)
        if key not in sources:
            sources[key] = ast.unparse(owner)
        if _GUARD.search(sources[key]):
            continue
        yield fail(
            "I6-6",
            f"tests/test_output.py:{line} reads {mount!r} from function {owner.name!r} without a guard; separate-mode verifier has no such mount.",
        )


def _timeout_findings(bundle: Bundle) -> Iterable[Finding]:
    tree = bundle.test_tree
    excluded = timeout_handler_ids(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or id(node) in excluded:
            continue
        tname = tail(node.func)
        if not tname:
            continue
        has_timeout = any(kw.arg == "timeout" for kw in node.keywords)
        if has_timeout:
            continue
        line = getattr(node, "lineno", 0)
        name = dotted(node.func) or tname
        if tname in _TIMEOUT_TAILS:
            yield fail(
                "I6-7",
                f"tests/test_output.py:{line} {name}() has no timeout; a hanging subprocess blocks reward write.",
            )
        elif tname in _WAIT_TAILS:
            yield warn(
                "I6-7",
                f"tests/test_output.py:{line} {name}() has no timeout; subprocess may block indefinitely.",
            )


CHECKS = (
    _test_sh_findings,
    _dockerfile_findings,
    _task_toml_findings,
    _pin_status,
    _separate_mode_findings,
    _timeout_findings,
)
