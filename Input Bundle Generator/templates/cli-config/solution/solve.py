#!/usr/bin/env python3
from __future__ import annotations

import json
import shutil
import stat
import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path, PurePosixPath

SOURCE_ARCHIVE = Path("/app/data/tool.zip")
TOOL = Path("/app/tool")
OUT = Path("/app/out")
EVAL_SEED = {{EVAL_SEED}}
TRAILER = "harbor:{{ARCHETYPE}}:{{FORMAT_TAG}}:{{SEED_HEX}}"


def write(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(body).lstrip(), encoding="utf-8")


def extract() -> None:
    if TOOL.exists():
        shutil.rmtree(TOOL)
    TOOL.mkdir(parents=True)
    with zipfile.ZipFile(SOURCE_ARCHIVE) as zf:
        for info in zf.infolist():
            rel = PurePosixPath(info.filename)
            mode = (info.external_attr >> 16) & 0xFFFF
            if rel.is_absolute() or ".." in rel.parts or stat.S_ISLNK(mode):
                raise SystemExit(f"unsafe source member: {info.filename!r}")
            dest = (TOOL / Path(*rel.parts)).resolve()
            if not dest.is_relative_to(TOOL):
                raise SystemExit(f"escaping source member: {info.filename!r}")
            if info.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(zf.read(info))


def repair_cli() -> None:
    write(
        TOOL / "cli.py",
        r'''
        from __future__ import annotations

        import argparse
        import json
        from pathlib import Path

        COMMAND_LOG = []


        def load_json(path: str) -> dict:
            return json.loads(Path(path).read_text(encoding="utf-8"))


        def write_json(path: str, data: dict) -> None:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


        def coerce(value: str):
            if value.isdecimal():
                return int(value)
            if value in {"true", "false"}:
                return value == "true"
            return value


        def assert_flat(data: dict) -> None:
            bad = [key for key, value in data.items() if isinstance(value, (dict, list))]
            if bad:
                raise SystemExit("configuration must be flat: " + ",".join(sorted(bad)))


        def cmd_init(args) -> None:
            schema = load_json(args.schema)
            data = {
                "profile": schema["profile"],
                "producer": schema["producer"],
                "container": schema["container"],
                "checksum": schema["checksum"],
                "mode": "strict-local",
            }
            write_json(args.out, data)
            print("initialized")


        def cmd_set(args) -> None:
            data = load_json(args.config)
            data[args.key] = coerce(args.value)
            assert_flat(data)
            write_json(args.config, data)
            print("set " + args.key)


        def cmd_validate(args) -> None:
            schema = load_json(args.schema)
            data = load_json(args.config)
            assert_flat(data)
            missing = [key for key in schema["required_keys"].split(",") if key not in data]
            if missing:
                raise SystemExit("missing: " + ",".join(missing))
            print("ok")


        def cmd_report(args) -> None:
            data = load_json(args.config)
            assert_flat(data)
            commands = json.loads(args.commands)
            commands.append({
                "argv": ["python3", "cli.py", "export-report", "--config", args.config, "--out", args.out],
                "returncode": 0,
                "stdout": "reported",
            })
            report = {
                "ok": True,
                "tool": "{{PACKAGE_NAME}}-ctl",
                "config_path": args.config,
                "config_sha256": args.digest,
                "commands": commands,
                "trailer": data.get("trailer"),
            }
            write_json(args.out, report)
            print("reported")


        def main() -> None:
            parser = argparse.ArgumentParser(prog="{{PACKAGE_NAME}}-ctl")
            sub = parser.add_subparsers(dest="command", required=True)
            p = sub.add_parser("init")
            p.add_argument("--schema", required=True)
            p.add_argument("--out", required=True)
            p.set_defaults(func=cmd_init)
            p = sub.add_parser("set")
            p.add_argument("--config", required=True)
            p.add_argument("--key", required=True)
            p.add_argument("--value", required=True)
            p.set_defaults(func=cmd_set)
            p = sub.add_parser("validate")
            p.add_argument("--schema", required=True)
            p.add_argument("--config", required=True)
            p.set_defaults(func=cmd_validate)
            p = sub.add_parser("export-report")
            p.add_argument("--config", required=True)
            p.add_argument("--out", required=True)
            p.add_argument("--digest", required=True)
            p.add_argument("--commands", required=True)
            p.set_defaults(func=cmd_report)
            args = parser.parse_args()
            args.func(args)


        if __name__ == "__main__":
            main()
        ''',
    )


def hidden_policy() -> dict[str, int | str]:
    return {
        "max_records": 50 + (EVAL_SEED % 451),
        "retry_limit": 2 + (EVAL_SEED % 5),
        "timeout_ms": 1000 + (EVAL_SEED % 7000),
        "trailer": TRAILER,
    }


def run_cli(*args: str) -> dict[str, object]:
    cmd = [sys.executable, str(TOOL / "cli.py"), *args]
    result = subprocess.run(cmd, cwd=TOOL, text=True, capture_output=True, timeout=20, check=False)
    return {"argv": ["python3", "cli.py", *args], "returncode": result.returncode, "stdout": result.stdout.strip()}


def package_tool() -> None:
    archive = OUT / "tool.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as zf:
        for path in sorted(p for p in TOOL.rglob("*") if p.is_file()):
            info = zipfile.ZipInfo(path.relative_to(TOOL).as_posix(), date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            zf.writestr(info, path.read_bytes())


def main() -> None:
    extract()
    repair_cli()
    OUT.mkdir(parents=True, exist_ok=True)
    config = OUT / "config.json"
    schema = TOOL / "schema.json"
    commands = [run_cli("init", "--schema", str(schema), "--out", str(config))]
    for key, value in hidden_policy().items():
        commands.append(run_cli("set", "--config", str(config), "--key", key, "--value", str(value)))
    commands.append(run_cli("validate", "--schema", str(schema), "--config", str(config)))
    if any(item["returncode"] != 0 for item in commands):
        raise SystemExit(commands)
    import hashlib

    digest = hashlib.sha256(config.read_bytes()).hexdigest()
    commands.append(run_cli("export-report", "--config", str(config), "--out", str(OUT / "report.json"), "--digest", digest, "--commands", json.dumps(commands, sort_keys=True)))
    if commands[-1]["returncode"] != 0:
        raise SystemExit(commands[-1])
    package_tool()


if __name__ == "__main__":
    main()
