#!/usr/bin/env python3
"""Playground: test that one generated bundle is aligned before it goes to QC.

Runs outside the bundle and never edits it. Three layers:

static     instruction / spec / tests / judge alignment, input size, and the
           four Input_Bundle_QC scripts.
docker     builds the bundle's two images and runs, on an exe_copy.py
           tests-only copy: oracle, nop, stub, then the ablation: the oracle
           rerun with one input unit deleted from the image (a flat input
           directory file by file, a tree directory as a whole), each run
           scoring at most --ablation-max. --ablation sample (default) runs one
           unit per input directory plus up to 8 more chosen from the data
           hash; full runs every unit (final sign-off); off runs none. A full
           pass already in memory for identical data is reused. --jobs sets how
           many ablation containers run at once.
model      (--model, needs OPENAI_API_KEY) sends the agent-visible files,
           the grader and the QC gate 01/05 alignment checks to the judge
           model and prints its findings. Advisory: it never edits files.
           This uploads bundle content to api.openai.com.

Results are printed, optionally written with --json, and stored on the
bundle's row in memory/ideas.jsonl when the bundle was recorded there.

Usage:
  python3 playground.py <BUNDLE> [--skip-docker] [--model] [--json OUT]
                        [--min-lines 2000] [--min-total-lines 20000]
                        [--ablation-max 0.5] [--ablation sample|full|off]
                        [--jobs 2]
Exit code 0 when nothing FAILs, 1 otherwise, 2 on usage errors.
"""

from __future__ import annotations

import argparse
import importlib
import json
import concurrent.futures
import random
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
QC = HERE.parent / "Input_Bundle_QC"
sys.path.insert(0, str(HERE))
memory = importlib.import_module("task_memory")

DOC_SUFFIXES = {".md"}
RECORD_SUFFIXES = {".csv", ".tsv", ".jsonl", ".txt", ".log"}
QC_SCRIPTS = ("structure_qc.py", "instruction_qc.py", "tests_qc.py", "judge_qc.py")
AGENT_TIMEOUT = 900
_APP_PATH = re.compile(r"/app/[A-Za-z0-9_./{}\-]+")
_KEY_READ = re.compile(r"""(?:(?<=[\w)\]])\[|\.get\()\s*["']([A-Za-z_][A-Za-z0-9_]{2,})["']\s*[\],]""")


@dataclass
class Report:
    bundle: Path
    results: list[dict[str, Any]] = field(default_factory=list)
    ablation: str = "not run"

    def add(self, check: str, status: str, detail: str, **extra: Any) -> None:
        self.results.append({"check": check, "status": status, "detail": detail, **extra})
        print(f"{status:<4} [{check}] {detail}")

    @property
    def failed(self) -> bool:
        return any(r["status"] == "FAIL" for r in self.results)


def _text(path: Path) -> str | None:
    data = path.read_bytes()
    if b"\x00" in data[:4096]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def input_mounts(bundle: Path) -> dict[str, str]:
    """Input directory name -> image path, from environment/Dockerfile COPY lines."""
    env = bundle / "environment"
    mounts: dict[str, str] = {}
    workdir = "/"
    for raw in (env / "Dockerfile").read_text(encoding="utf-8").splitlines():
        head = raw.strip().split(None, 1)
        if len(head) < 2:
            continue
        if head[0].upper() == "WORKDIR":
            workdir = head[1].strip()
        if head[0].upper() not in {"COPY", "ADD"} or "--from" in head[1]:
            continue
        args = [a for a in head[1].split() if not a.startswith("--")]
        if len(args) == 2 and (env / args[0].strip("./")).is_dir():
            dest = args[1] if args[1].startswith("/") else workdir.rstrip("/") + "/" + args[1]
            mounts[args[0].strip("./")] = dest.rstrip("/")
    return mounts


def agent_visible_text(bundle: Path) -> dict[str, str]:
    texts = {"instruction.md": (bundle / "instruction.md").read_text(encoding="utf-8")}
    env = bundle / "environment"
    for path in sorted(p for d in input_mounts(bundle) for p in (env / d).rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(env).as_posix()
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as zf:
                for member in zf.namelist():
                    try:
                        texts[f"{rel}!{member}"] = zf.read(member).decode("utf-8")
                    except UnicodeDecodeError:
                        continue
            continue
        content = _text(path)
        if content is not None:
            texts[rel] = content
    return texts


def archetype_ablation_max(bundle: Path) -> tuple[str | None, float | None]:
    archetype = importlib.import_module("validate_bundle").detect_archetype(bundle)
    if archetype is None:
        return None, None
    manifest = HERE / "templates" / archetype / "archetype.toml"
    value = tomllib.loads(manifest.read_text(encoding="utf-8")).get("ablation_max")
    return archetype, float(value) if value is not None else None


def input_files(bundle: Path) -> list[Path]:
    """The ablation units: an input directory holding a tree (a repository, a
    service) is one unit; a flat input directory contributes each file."""
    env = bundle / "environment"
    units: list[Path] = []
    for name in input_mounts(bundle):
        entries = sorted((env / name).iterdir())
        units += [env / name] if any(e.is_dir() for e in entries) else entries
    return units


def unit_files(unit: Path) -> list[Path]:
    return [unit] if unit.is_file() else sorted(p for p in unit.rglob("*") if p.is_file())


def image_path(bundle: Path, entry: Path) -> str:
    """Where an input entry lands in the agent image."""
    env = bundle / "environment"
    top, *rest = entry.relative_to(env).parts
    return "/".join([input_mounts(bundle)[top], *rest])


def is_spec(path: Path) -> bool:
    return path.is_file() and path.suffix in DOC_SUFFIXES


def static_checks(bundle: Path, report: Report, min_lines: int, min_total: int) -> None:
    instruction = (bundle / "instruction.md").read_text(encoding="utf-8")
    tests_py = (bundle / "tests" / "test_output.py").read_text(encoding="utf-8")
    visible = agent_visible_text(bundle)
    visible_blob = "\n".join(visible.values())

    named = {
        p.rstrip(".,;:`)")
        for p in _APP_PATH.findall(instruction)
        if not any(p.startswith(m) for m in input_mounts(bundle).values())
        and "<" not in p and not p.rstrip("/").endswith("/app/out")
    }
    ungraded = sorted(
        p for p in named if p not in tests_py and Path(p).name not in tests_py
    )
    report.add(
        "A1-instruction-graded",
        "FAIL" if ungraded else "PASS",
        f"{len(named)} output path(s) named by instruction.md; ungraded: {ungraded or 'none'}",
    )

    read_keys = sorted(set(_KEY_READ.findall(tests_py)))
    hidden = [k for k in read_keys if k not in visible_blob]
    report.add(
        "A2-keys-published",
        "WARN" if hidden else "PASS",
        f"{len(read_keys)} key(s) the tests read; not in any agent-visible file: {hidden or 'none'}"
        + (" (confirm each is test-internal, else it is a hidden convention, CL-5)" if hidden else ""),
    )

    unreferenced = []
    for path in input_files(bundle):
        if is_spec(path):
            continue
        own = path.relative_to(bundle / "environment").as_posix()
        others = "\n".join(t for k, t in visible.items() if not k.startswith(own))
        if path.name not in others:
            unreferenced.append(path.name)
    report.add(
        "A4-inputs-referenced",
        "FAIL" if unreferenced else "PASS",
        f"data files that no instruction or spec names (spec documents exempt): {unreferenced or 'none'}",
    )

    sizes: dict[str, int | None] = {}
    small = []
    total = 0
    for path in (f for unit in input_files(bundle) for f in unit_files(unit)):
        if is_spec(path):
            continue
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as zf:
                lines = sum(
                    zf.read(m).count(b"\n") for m in zf.namelist() if b"\x00" not in zf.read(m)[:4096]
                )
        else:
            content = _text(path)
            lines = content.count("\n") if content is not None else None
        sizes[path.relative_to(bundle / "environment").as_posix()] = lines
        total += lines or 0
        if path.suffix in RECORD_SUFFIXES and lines is not None and lines < min_lines:
            small.append(f"{path.name}={lines}")
    report.add(
        "A5-input-size",
        "FAIL" if small or total < min_total else "PASS",
        f"{total} input lines in total (minimum {min_total}); record files (csv/jsonl/txt/log) "
        f"below {min_lines} lines: {small or 'none'}",
        lines=sizes,
    )

    for script in QC_SCRIPTS:
        proc = subprocess.run(
            [sys.executable, str(QC / script), str(bundle)], capture_output=True, text=True
        )
        out = proc.stdout + proc.stderr
        fails = [line for line in out.splitlines() if line.startswith("FAIL")]
        warns = [line for line in out.splitlines() if line.startswith("WARN")]
        report.add(
            f"QC-{script.removesuffix('.py')}",
            "FAIL" if fails or proc.returncode not in (0, 1) and not warns else "PASS",
            f"{len(fails)} FAIL, {len(warns)} WARN" + (f": {fails[:3]}" if fails else ""),
        )


def _docker(*args: str, timeout: int = 1800, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    if check and proc.returncode != 0:
        raise RuntimeError(f"docker {' '.join(args[:3])} failed: {proc.stderr.strip()[-800:]}")
    return proc


class Sandbox:
    def __init__(self, bundle: Path, work: Path) -> None:
        tag = re.sub(r"[^a-z0-9-]", "-", bundle.name.lower())
        self.work = work
        self.mounts = list(input_mounts(bundle).values())
        self.copy = work / "tests-only"
        self.stub = work / "stub"
        for dest, flags in ((self.copy, []), (self.stub, ["--stub"])):
            proc = subprocess.run(
                [sys.executable, str(QC / "exe_copy.py"), str(bundle), str(dest), *flags],
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"exe_copy.py refused: {proc.stdout[-800:]}{proc.stderr[-400:]}")
        self.env_image = f"ibg-playground-env:{tag}"
        self.tests_image = f"ibg-playground-tests:{tag}"
        _docker("build", "-q", "-t", self.env_image, str(self.copy / "environment"))
        _docker("build", "-q", "-t", self.tests_image, str(self.copy / "tests"))

    def run(self, label: str, solution: Path | None, ablate: str | None = None) -> dict[str, Any]:
        container = _docker("run", "-d", "--network", "none", self.env_image, "sleep", "infinity").stdout.strip()
        app = self.work / f"app-{label}"
        logs = self.work / f"logs-{label}"
        try:
            if ablate:
                _docker("exec", "-u", "0", container, "rm", "-rf", ablate)
            agent_rc = None
            if solution is not None:
                _docker("cp", f"{solution}/.", f"{container}:/solution")
                _docker("exec", "-u", "0", container, "chmod", "-R", "a+rX", "/solution")
                proc = _docker(
                    "exec", "-u", "1000:1000", "-w", "/app", container, "bash", "/solution/solve.sh",
                    timeout=AGENT_TIMEOUT, check=False,
                )
                agent_rc = proc.returncode
            _docker("cp", f"{container}:/app", str(app))
        finally:
            _docker("rm", "-f", container, check=False)
        for mount in self.mounts:
            if mount.startswith("/app/"):
                shutil.rmtree(app / mount.removeprefix("/app/"), ignore_errors=True)
        logs.mkdir()
        grade = _docker(
            "run", "--rm", "--network", "none", "-v", f"{app}:/app", "-v", f"{logs}:/logs",
            self.tests_image, "bash", "/tests/test.sh", check=False,
        )
        reward_file = logs / "verifier" / "reward.json"
        if not reward_file.is_file():
            return {"reward": None, "agent_rc": agent_rc, "failed_checks": [],
                    "verifier_error": (grade.stdout + grade.stderr)[-1500:]}
        reward = json.loads(reward_file.read_text())["reward"]
        failed = []
        details = logs / "verifier" / "reward-details.json"
        if details.is_file():
            failed = sorted(_failed_checks(json.loads(details.read_text())))
        return {"reward": reward, "agent_rc": agent_rc, "failed_checks": failed}

    def close(self) -> None:
        _docker("rmi", "-f", self.env_image, self.tests_image, check=False)


def _failed_checks(details: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(details, dict):
        name = details.get("name")
        value = details.get("value", details.get("score"))
        if isinstance(name, str) and isinstance(value, (int, float)) and not isinstance(value, bool):
            weight = details.get("weight", 1)
            if (weight > 0 and value < 1) or (isinstance(weight, (int, float)) and weight < 0 and value > 0):
                found.add(name)
        for item in details.values():
            found |= _failed_checks(item)
    elif isinstance(details, list):
        for item in details:
            found |= _failed_checks(item)
    return found


SAMPLE_EXTRA = 8


def ablation_plan(bundle: Path, mode: str) -> tuple[list[Path], int, str | None]:
    """(units to ablate, total units, reason ablation is skipped or None).

    full ablates every unit; sample ablates one unit per input directory plus up to
    SAMPLE_EXTRA more picked deterministically from the data hash; off ablates
    none. A full pass already recorded in memory for identical input data is
    reused instead of rerun."""
    units = [u for u in input_files(bundle) if not is_spec(u)]
    if mode == "off":
        return [], len(units), "disabled (--ablation off)"
    digest = memory.data_hash(memory.input_files(bundle))
    for row in memory.load() if memory.enabled() else []:
        done = row.get("playground") or {}
        if row.get("data_hash") == digest and done.get("ablation") == "full" and done.get("passed"):
            return [], len(units), f"full pass already recorded for identical data ({row['name']})"
    if mode == "full" or len(units) <= SAMPLE_EXTRA + 1:
        return units, len(units), None
    env = bundle / "environment"
    picked: list[Path] = []
    for name in input_mounts(bundle):
        own = [u for u in units if u.relative_to(env).parts[0] == name]
        if own:
            picked.append(own[0])
    rest = [u for u in units if u not in picked]
    random.Random(digest).shuffle(rest)
    return picked + rest[:SAMPLE_EXTRA], len(units), None


def docker_checks(bundle: Path, report: Report, ablation_max: float, mode: str = "sample", jobs: int = 1) -> None:
    work = Path(tempfile.mkdtemp(prefix="ibg-playground-"))
    sandbox = None
    try:
        sandbox = Sandbox(bundle, work)
        oracle = sandbox.run("oracle", sandbox.copy / "solution")
        report.add(
            "D1-oracle",
            "PASS" if oracle["reward"] == 1.0 else "FAIL",
            f"reward {oracle['reward']} (must be exactly 1.0); failing: {oracle['failed_checks'] or 'none'}",
            **oracle,
        )
        nop = sandbox.run("nop", None)
        report.add(
            "D2-nop",
            "PASS" if nop["reward"] == 0.0 else "FAIL",
            f"reward {nop['reward']} (must be exactly 0.0)",
            **nop,
        )
        stub = sandbox.run("stub", sandbox.stub / "solution")
        report.add(
            "D3-stub",
            "PASS" if stub["reward"] is not None and stub["reward"] <= 0.25 else "WARN",
            f"reward {stub['reward']} (empty artifacts should earn close to zero)",
            **stub,
        )
        units, total, skipped = ablation_plan(bundle, mode)
        report.ablation = "skipped" if skipped else ("full" if len(units) == total else "sampled")
        report.add(
            "D4-ablation",
            "PASS" if skipped or units or not total else "WARN",
            f"ablation {skipped}" if skipped else f"ablation {report.ablation}: {len(units)}/{total} units",
        )
        active = sandbox

        def ablate(item: tuple[int, Path]) -> tuple[Path, dict[str, Any]]:
            index, path = item
            return path, active.run(f"ablate-{index}", active.copy / "solution", ablate=image_path(bundle, path))

        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
            outcomes = list(pool.map(ablate, enumerate(units)))
        for path, result in outcomes:
            reward = result["reward"]
            ok = reward is not None and reward <= ablation_max
            report.add(
                f"D4-ablate:{path.name}",
                "PASS" if ok else "FAIL",
                f"oracle with {path.name} deleted scores {reward} (must be <= {ablation_max}: "
                "every input file must be load-bearing)",
                **result,
            )
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        report.add("D0-docker", "FAIL", str(exc))
    finally:
        if sandbox is not None:
            sandbox.close()
        shutil.rmtree(work, ignore_errors=True)


MODEL_PROMPT = """You are the alignment reviewer for a Terminal-Bench style task bundle.
The agent sees ONLY instruction.md and the files in the environment/ input directories. The grader is
tests/test_output.py (deterministic checks) and tests/judge.toml (LLM-judged criteria).

Apply the QC alignment checks quoted below. For every requirement in instruction.md,
find the check or criterion that grades it. For every check and criterion, find the
agent-visible sentence or file that tells the agent what it must produce. Report every
mismatch: ungraded requirements, checks grading something the agent cannot know (hidden
conventions), contradictions between instruction, spec files and grader, values the agent
could copy instead of computing, and input files the task does not actually need.

Reply with JSON only: {"aligned": bool, "findings": [{"severity": "FAIL"|"WARN",
"check": "CL-n or short id", "where": "file:line or name", "problem": "...",
"fix": "..."}]}

=== QC CHECKS ===
"""


def model_checks(bundle: Path, report: Report, max_chars: int = 6000) -> None:
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        report.add("M0-model", "WARN", "OPENAI_API_KEY not set; model alignment review skipped")
        return
    judge = tomllib.loads((bundle / "tests" / "judge.toml").read_text(encoding="utf-8"))
    model = str(judge["judge"]["judge"]).removeprefix("openai/")
    qc_text = "\n".join(
        (QC / name).read_text(encoding="utf-8")
        for name in ("01_Instruction_QC.md", "05_Alignment_Integrity_QC.md")
    )
    parts = []
    for name, content in agent_visible_text(bundle).items():
        clipped = content if len(content) <= max_chars else (
            content[:max_chars] + f"\n... [{content.count(chr(10))} lines total, clipped]"
        )
        parts.append(f"=== AGENT-VISIBLE: {name} ===\n{clipped}")
    for rel in ("tests/test_output.py", "tests/judge.toml"):
        content = (bundle / rel).read_text(encoding="utf-8")
        content = re.sub(r"_SHIPPED_DATA: dict\[str, str\] = \{.*?\n\}", "_SHIPPED_DATA = {...}", content, flags=re.S)
        parts.append(f"=== GRADER: {rel} ===\n{content}")
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": MODEL_PROMPT + qc_text},
            {"role": "user", "content": "\n\n".join(parts)},
        ],
        "response_format": {"type": "json_object"},
    }
    request = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            payload = json.loads(response.read())
        verdict = json.loads(payload["choices"][0]["message"]["content"])
    except (urllib.error.URLError, KeyError, json.JSONDecodeError, TimeoutError) as exc:
        report.add("M0-model", "WARN", f"model review did not complete: {exc}")
        return
    findings = verdict.get("findings", [])
    for item in findings:
        report.add(
            f"M-{item.get('check', '?')}",
            "WARN",
            f"[model {item.get('severity', '?')}] {item.get('where', '')}: {item.get('problem', '')} "
            f"-> {item.get('fix', '')}",
        )
    report.add(
        "M0-model",
        "PASS" if verdict.get("aligned") and not findings else "WARN",
        f"{model}: aligned={verdict.get('aligned')} with {len(findings)} finding(s) (advisory)",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--skip-docker", action="store_true")
    parser.add_argument("--model", action="store_true", help="run the advisory model review")
    parser.add_argument("--min-lines", type=int, default=2000, help="per record file (csv/tsv/jsonl/txt/log)")
    parser.add_argument("--min-total-lines", type=int, default=20000)
    parser.add_argument("--ablation-max", type=float, default=None,
                        help="default: the archetype's ablation_max in archetype.toml, else 0.5")
    parser.add_argument("--ablation", choices=["off", "sample", "full"], default="sample",
                        help="docker ablation depth: sample (default; one unit per input directory "
                        f"plus up to {SAMPLE_EXTRA} more), full (every unit, for final sign-off), off")
    parser.add_argument("--jobs", type=int, default=2, help="ablation containers run in parallel")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    bundle = args.bundle.expanduser().resolve()
    if not (bundle / "instruction.md").is_file():
        print(f"[playground] {bundle} is not a bundle", file=sys.stderr)
        return 2

    report = Report(bundle)
    static_checks(bundle, report, args.min_lines, args.min_total_lines)
    if not args.skip_docker:
        archetype, declared = archetype_ablation_max(bundle)
        ablation_max = args.ablation_max if args.ablation_max is not None else declared if declared is not None else 0.5
        print(f"[playground] archetype {archetype or 'unknown'}: ablation must score <= {ablation_max}")
        docker_checks(bundle, report, ablation_max, args.ablation, args.jobs)
    if args.model:
        model_checks(bundle, report)

    summary = {
        "bundle": str(bundle),
        "passed": not report.failed,
        "fail": sum(r["status"] == "FAIL" for r in report.results),
        "warn": sum(r["status"] == "WARN" for r in report.results),
        "docker": not args.skip_docker,
        "ablation": report.ablation,
        "model": args.model,
        "results": report.results,
    }
    print(f"[playground] {'PASS' if summary['passed'] else 'FAIL'}: {summary['fail']} FAIL, {summary['warn']} WARN")
    if args.json:
        args.json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    if memory.enabled() and any(r.get("name") == bundle.name for r in memory.load()):
        memory.update(bundle.name, playground={k: v for k, v in summary.items() if k != "results"}
                      | {"failures": [r["check"] for r in report.results if r["status"] == "FAIL"]})
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
