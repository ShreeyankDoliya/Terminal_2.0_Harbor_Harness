"""File and TOML boundary helpers used across the client-issue checkers.

Run: imported by bundle_model and the item<N>_qc.py scripts; not run directly.
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path

type TomlValue = (
    str
    | int
    | float
    | bool
    | date
    | time
    | datetime
    | list["TomlValue"]
    | dict[str, "TomlValue"]
)
type TomlTable = dict[str, TomlValue]


@dataclass(frozen=True, slots=True)
class TomlFile:
    present: bool
    table: TomlTable = field(default_factory=dict)
    error: str = ""

    @property
    def loaded(self) -> bool:
        return self.present and not self.error


_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})
_WS = re.compile(r"\s+")
_DECOR = re.compile(r"[`*_]+")


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def normalise(text: str) -> str:
    translated = text.translate(_QUOTES)
    stripped = _DECOR.sub("", translated)
    return _WS.sub(" ", stripped).strip().lower()


def load_toml(path: Path) -> TomlFile:
    if not path.is_file():
        return TomlFile(present=False)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return TomlFile(present=True, error=f"read failed: {exc}")
    try:
        table = tomllib.loads(raw.decode("utf-8", errors="replace"))
    except tomllib.TOMLDecodeError as exc:
        return TomlFile(present=True, error=f"TOML parse error: {exc}")
    return TomlFile(present=True, table=table)


def table_at(table: Mapping[str, TomlValue], key: str) -> TomlTable:
    value = table.get(key)
    if isinstance(value, dict):
        return value
    return {}


def tables_at(table: Mapping[str, TomlValue], key: str) -> list[TomlTable]:
    value = table.get(key)
    out: list[TomlTable] = []
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                out.append(item)
    return out


def text_at(table: Mapping[str, TomlValue], key: str) -> str:
    value = table.get(key)
    if isinstance(value, str):
        return value
    return ""


def number_at(table: Mapping[str, TomlValue], key: str) -> float | None:
    value = table.get(key)
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    return None


def strings_at(table: Mapping[str, TomlValue], key: str) -> tuple[str, ...]:
    value = table.get(key)
    out: list[str] = []
    if isinstance(value, list):
        for item in value:
            if isinstance(item, str):
                out.append(item)
    return tuple(out)
