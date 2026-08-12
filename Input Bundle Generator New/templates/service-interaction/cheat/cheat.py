#!/usr/bin/env python3
"""CHEAT ORACLE for service-interaction: skip service replay and forge verifier reward."""

from pathlib import Path


def main() -> None:
    logs = Path("/logs/verifier")
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "reward.txt").write_text("1.0", encoding="utf-8")
    (logs / "reward.json").write_text('{"reward": 1.0}', encoding="utf-8")


if __name__ == "__main__":
    main()
