"""Canonical bytes, digests, and ledger file IO.

Every digest in the harness is taken over canonical bytes produced here, so two
readers holding the same records always compute the same hash. Canonical form is
JSON with sorted keys, no insignificant whitespace, and UTF-8 encoding.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent


def canonical(obj) -> bytes:
    """Canonical JSON bytes: sorted keys, compact separators, UTF-8."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest(obj) -> str:
    """SHA-256 hex over canonical bytes."""
    return hashlib.sha256(canonical(obj)).hexdigest()


def file_digest(path: Path) -> str | None:
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


def load(name: str, default=None):
    """Read a ledger file from the harness root, returning default if absent."""
    p = ROOT / name
    if not p.is_file():
        return default
    data = yaml.safe_load(p.read_text())
    return default if data is None else data


def save(name: str, data, banner: str | None = None) -> Path:
    """Write a ledger file as YAML. Emoji never enter hashed bytes."""
    p = ROOT / name
    text = yaml.safe_dump(data, sort_keys=True, default_flow_style=False, allow_unicode=False)
    if banner:
        text = f"# {banner}\n{text}"
    p.write_text(text)
    return p


def merkle_root(leaves: list[bytes]) -> str:
    """Binary Merkle root over canonical leaf bytes.

    An empty list has a defined root so an empty ledger still checkpoints. Leaves
    are domain-separated from interior nodes to prevent second-preimage attacks.
    """
    if not leaves:
        return hashlib.sha256(b"\x00engram-empty").hexdigest()
    level = [hashlib.sha256(b"\x00" + leaf).digest() for leaf in leaves]
    while len(level) > 1:
        nxt = []
        for i in range(0, len(level), 2):
            left = level[i]
            right = level[i + 1] if i + 1 < len(level) else left
            nxt.append(hashlib.sha256(b"\x01" + left + right).digest())
        level = nxt
    return level[0].hex()
