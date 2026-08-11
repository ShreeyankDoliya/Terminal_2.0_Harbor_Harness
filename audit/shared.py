"""Canonical bytes, digests, and read-only project access for the audit harness.

Every digest the gate reports is taken over canonical bytes produced here, so a
reviewer recomputing a figure lands on the same value. The harness never writes
into the audited tree: `dataset/` and `samples/` are read-only to CRUCIBLE, and
every helper below opens files for reading only.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
PARENT = ROOT.parent


def canonical(obj) -> bytes:
    """Canonical JSON bytes: sorted keys, compact separators, UTF-8."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest(obj) -> str:
    return hashlib.sha256(canonical(obj)).hexdigest()


def file_digest(path: Path) -> str | None:
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


def tree_digest(root: Path) -> str | None:
    """SHA-256 over canonical JSON of sorted [relative path, file digest] pairs."""
    root = Path(root)
    if not root.is_dir():
        return None
    rows = [
        [str(p.relative_to(root)), file_digest(p)]
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.name != ".DS_Store"
    ]
    return digest(rows)


def read_text(path: Path) -> str:
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


def load_yaml(path: Path, default=None):
    p = Path(path)
    if not p.is_file():
        return default
    try:
        data = yaml.safe_load(p.read_text())
    except yaml.YAMLError:
        return default
    return default if data is None else data


def load_json(path: Path, default=None):
    p = Path(path)
    if not p.is_file():
        return default
    try:
        return json.loads(p.read_text())
    except (json.JSONDecodeError, UnicodeDecodeError):
        return default


def crucible_view() -> dict:
    """The only ledger surface this harness may consume.

    Read-only. Never a command channel: a check whose declared input is absent
    here refuses to run rather than grading a substitute.
    """
    return load_yaml(PARENT / "memory" / "crucible_view.yaml", {}) or {}


def projected(view: dict, field: str):
    """Return a projected field, or None when it is absent or empty.

    None means unprojected. A caller that receives None must emit a coverage gap
    and refuse, never fall back to a locally invented value.
    """
    value = view.get(field)
    if value in (None, [], {}):
        return None
    return value


# ---------------------------------------------------------------------------
# Independent normalization for the leak-gate re-run.
#
# Contract clause 8b requires the audit harness to normalize with its own
# normalizer and never the authoring one, because a shared normalizer cannot
# catch a leak the author's own normalization hid. This is deliberately written
# from the stated domain rather than imported from seed/leakgate.py.
# ---------------------------------------------------------------------------

_NON_ALNUM = re.compile(r"[^a-z0-9\s]")


def normalize_tokens(text: str) -> list[str]:
    return _NON_ALNUM.sub(" ", text.lower()).split()


def ngrams(tokens: list[str], width: int) -> set[tuple]:
    if width <= 0 or len(tokens) < width:
        return set()
    return {tuple(tokens[i:i + width]) for i in range(len(tokens) - width + 1)}


def containment(private_tokens: list[str], visible_ngrams: set[tuple], width: int) -> float:
    """Fraction of the private carrier's n-grams that appear in visible bytes."""
    pn = ngrams(private_tokens, width)
    if not pn:
        return 0.0
    return len(pn & visible_ngrams) / len(pn)


def canary_tokens(bundle_hash: str, n: int = 4) -> list[str]:
    """Tokens the bundle hash derives. Recomputed here, never read from the author."""
    return [
        f"ENGRAM-CANARY-{hashlib.sha256(f'{bundle_hash}:{i}'.encode()).hexdigest()[:24]}"
        for i in range(n)
    ]
