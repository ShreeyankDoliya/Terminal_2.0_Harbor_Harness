#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

SOURCE_ARCHIVE = Path("/app/data/service.zip")
SERVICE = Path("/app/service")
OUT = Path("/app/out")
BASE = "http://127.0.0.1:8765"
TRAILER = "harbor:{{ARCHETYPE}}:{{FORMAT_TAG}}:{{SEED_HEX}}"
EVAL_SEED = {{EVAL_SEED}}


def extract() -> None:
    if SERVICE.exists():
        shutil.rmtree(SERVICE)
    SERVICE.mkdir(parents=True)
    with zipfile.ZipFile(SOURCE_ARCHIVE) as zf:
        for info in zf.infolist():
            rel = PurePosixPath(info.filename)
            mode = (info.external_attr >> 16) & 0xFFFF
            if rel.is_absolute() or ".." in rel.parts or stat.S_ISLNK(mode):
                raise SystemExit(f"unsafe source member: {info.filename!r}")
            dest = (SERVICE / Path(*rel.parts)).resolve()
            if not dest.is_relative_to(SERVICE):
                raise SystemExit(f"escaping source member: {info.filename!r}")
            if info.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(zf.read(info))


def request_json(path: str, payload: dict | None = None) -> dict:
    if payload is None:
        with urllib.request.urlopen(BASE + path, timeout=5) as response:
            return json.loads(response.read().decode())
    data = json.dumps(payload).encode()
    request = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode())


def hidden_amounts() -> dict[str, int]:
    return {
        "alpha_bonus": EVAL_SEED % 7,
        "beta_bonus": EVAL_SEED % 11,
    }


def run_cli(action: str, key: str, amount: int) -> dict:
    cmd = [sys.executable, str(SERVICE / "client.py"), "--base", BASE, action, key, str(amount)]
    result = subprocess.run(cmd, cwd=SERVICE, text=True, capture_output=True, timeout=10, check=False)
    return {"channel": "cli", "action": action, "key": key, "amount": amount, "returncode": result.returncode, "stdout": result.stdout.strip()}


def run_api(action: str, key: str, amount: int) -> dict:
    body = {"action": action, "key": key, "amount": amount}
    response = request_json("/apply", body)
    return {"channel": "api", "action": action, "key": key, "amount": amount, "returncode": 0, "response": response}


def main() -> None:
    extract()
    OUT.mkdir(parents=True, exist_ok=True)
    proc: subprocess.Popen[str] | None = None
    state: dict | None = None
    try:
        proc = subprocess.Popen(
            [
                sys.executable,
                str(SERVICE / "simulator.py"),
                "--host",
                "127.0.0.1",
                "--port",
                "8765",
            ],
            cwd=SERVICE,
            start_new_session=True,
            text=True,
        )
        for _ in range(50):
            try:
                if request_json("/health").get("ok") is True:
                    break
            except Exception:
                time.sleep(0.1)
        else:
            raise SystemExit("service did not become ready")
        plan = json.loads((SERVICE / "plan.json").read_text(encoding="utf-8"))
        transcript = []
        operations = [
            {
                "channel": plan[f"op{idx:02d}_channel"],
                "action": plan[f"op{idx:02d}_action"],
                "key": plan[f"op{idx:02d}_key"],
                "amount": plan[f"op{idx:02d}_amount"],
            }
            for idx in range(1, 5)
        ]
        for op in operations:
            if op["channel"] == "cli":
                transcript.append(run_cli(op["action"], op["key"], int(op["amount"])))
            else:
                transcript.append(run_api(op["action"], op["key"], int(op["amount"])))
        extras = hidden_amounts()
        transcript.append(run_cli("add", "alpha", extras["alpha_bonus"]))
        transcript.append(run_api("add", "beta", extras["beta_bonus"]))
        state = request_json("/state")
    finally:
        if proc is not None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait(timeout=5)
    if state is None:
        raise RuntimeError("service returned no final state")
    final = {
        "alpha": state["alpha"],
        "beta": state["beta"],
        "container": "{{CONTAINER_NOUN}}",
        "mode_code": state["mode_code"],
        "producer": "{{PRODUCER_SYSTEM}}",
        "service": "{{FORMAT_TAG}}",
        "trailer": TRAILER,
    }
    state_path = OUT / "final_state.json"
    state_path.write_text(json.dumps(final, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    digest = hashlib.sha256(state_path.read_bytes()).hexdigest()
    report = {"ok": True, "base_url": BASE, "state_sha256": digest, "interactions": transcript, "trailer": TRAILER}
    (OUT / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
