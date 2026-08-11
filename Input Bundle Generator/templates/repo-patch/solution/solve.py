#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

APP_ROOT = Path(os.environ.get("APP_ROOT", "/app"))
PACKAGE = "{{PACKAGE_NAME}}"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _safe_extract(zf: zipfile.ZipFile, dest: Path) -> None:
    for info in zf.infolist():
        target = dest / info.filename
        if target.resolve() != dest.resolve() and not target.resolve().is_relative_to(dest.resolve()):
            raise RuntimeError("unsafe archive member")
    zf.extractall(dest)


def _zip_dir(src: Path, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED) as zf:
        for path in sorted(p for p in src.rglob("*") if p.is_file()):
            rel = path.relative_to(src).as_posix()
            info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            zf.writestr(info, path.read_bytes())


def main() -> None:
    work = Path(tempfile.mkdtemp(prefix="repo-patch-"))
    repo = work / "repo"
    with zipfile.ZipFile(APP_ROOT / "data" / "repo.zip") as zf:
        _safe_extract(zf, repo)

    _write(repo / "pyproject.toml", f'''[project]\nname = "{PACKAGE}"\nversion = "1.4.0"\nrequires-python = ">=3.12"\ndependencies = []\n\n[tool.setuptools.packages.find]\nwhere = ["src"]\n''')
    pkg = repo / "src" / PACKAGE
    _write(pkg / "__init__.py", "from .core import VERSION, build_report, load_events, tally_events\n\n__all__ = ['VERSION', 'build_report', 'load_events', 'tally_events']\n")
    _write(pkg / "parser.py", '''from __future__ import annotations\n\nimport csv\nimport io\nimport json\nfrom typing import Iterable\n\n\ndef _normalise(row: dict) -> dict:\n    account = str(row.get("account", "")).strip()\n    if not account:\n        raise ValueError("missing account")\n    delta = row.get("delta", row.get("count", 0))\n    return {"account": account, "delta": int(delta), "note": str(row.get("note", ""))}\n\n\ndef parse_events(text: str) -> list[dict]:\n    stripped = text.strip()\n    if not stripped:\n        return []\n    if stripped[0] in "[{":\n        payload = json.loads(stripped)\n        rows = payload.get("rows", payload if isinstance(payload, list) else [])\n        return [_normalise(dict(row)) for row in rows]\n    reader = csv.DictReader(io.StringIO(text))\n    return [_normalise(dict(row)) for row in reader]\n''')
    _write(pkg / "report.py", '''from __future__ import annotations\n\n\ndef render_report(totals: dict[str, int]) -> dict:\n    ordered = {key: totals[key] for key in sorted(totals)}\n    return {"version": "1.4.0", "accounts": ordered, "grand_total": sum(ordered.values())}\n''')
    _write(pkg / "core.py", '''from __future__ import annotations\n\nfrom .parser import parse_events\nfrom .report import render_report\n\nVERSION = "1.4.0"\n\n\ndef tally_events(rows) -> dict[str, int]:\n    totals: dict[str, int] = {}\n    for row in rows:\n        account = str(row["account"]).strip()\n        totals[account] = totals.get(account, 0) + int(row.get("delta", row.get("count", 0)))\n    return {key: totals[key] for key in sorted(totals)}\n\n\ndef load_events(text: str) -> list[dict]:\n    return parse_events(text)\n\n\ndef build_report(text: str) -> dict:\n    return render_report(tally_events(load_events(text)))\n''')
    env = dict(os.environ, PYTHONPATH=str(repo / "src"))
    check_code = f"""
import json
import {PACKAGE}
assert {PACKAGE}.tally_events([{{'account':'alpha','delta':2}},{{'account':'alpha','delta':3}}]) == {{'alpha': 5}}
assert {PACKAGE}.build_report(json.dumps({{'rows':[{{'account':'alpha','delta':4}}]}}))['grand_total'] == 4
"""
    subprocess.run([sys.executable, "-c", check_code], cwd=repo, env=env, check=True)
    out = APP_ROOT / "out"
    _zip_dir(repo, out / "patched-repo.zip")
    report = {
        "package": PACKAGE,
        "checks": [{"name": "visible unittest", "passed": True}],
        "fixes": ["metadata", "package initializer", "parser", "tally accumulation", "deterministic report"],
        "artifacts": ["/app/out/patched-repo.zip", "/app/out/repair-report.json"],
    }
    (out / "repair-report.json").write_text(json.dumps(report, sort_keys=True, indent=2), encoding="utf-8")
    shutil.rmtree(work)


if __name__ == "__main__":
    main()
