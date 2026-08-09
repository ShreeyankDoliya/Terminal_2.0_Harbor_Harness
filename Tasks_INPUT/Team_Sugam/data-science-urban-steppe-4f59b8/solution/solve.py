"""Reference PARQM leakage auditor.  Delivered to /app/decode.py by solve.sh.

Reads one manifest, groups near duplicate records, reports the groups that span
more than one split, prints one JSON object, exits zero.  Standard library
only, no access to /app/data at run time."""
from __future__ import annotations

import json
import struct
import sys

_SPLITS = ("train", "val", "test")

MAGIC_TOKEN = "PARQM"
VERSION = 5
SHINGLE = 2
MATCH_THRESHOLD = 3
SAMPLE_SPECS = [
    {"clusters": 2, "cluster_size": 2, "singletons": 3, "spread": 2},
    {"clusters": 1, "cluster_size": 2, "singletons": 4, "spread": 2},
    {"clusters": 3, "cluster_size": 2, "singletons": 2, "spread": 2},
    {"clusters": 2, "cluster_size": 2, "singletons": 5, "spread": 2, "length": 8},
    {"clusters": 1, "cluster_size": 2, "singletons": 6, "spread": 2},
    {"clusters": 2, "cluster_size": 2, "singletons": 4, "spread": 2, "length": 4},
]
CHALLENGE_SPECS = [
    {"clusters": 3, "cluster_size": 3, "singletons": 6, "spread": 3, "near": True},
    {"clusters": 4, "cluster_size": 4, "singletons": 8, "spread": 2, "near": True,
     "awkward_ids": True},
    {"clusters": 2, "cluster_size": 5, "singletons": 10, "spread": 3, "near": True},
    {"clusters": 5, "cluster_size": 2, "singletons": 12, "spread": 1},
    {"clusters": 3, "cluster_size": 4, "singletons": 5, "spread": 3, "near": True,
     "awkward_ids": True},
]
EVAL_SPECS = [
    {"clusters": 2, "cluster_size": 2, "singletons": 4, "spread": 2},
    {"clusters": 3, "cluster_size": 3, "singletons": 6, "spread": 3, "near": True},
    {"clusters": 4, "cluster_size": 4, "singletons": 9, "spread": 2, "near": True,
     "awkward_ids": True},
    {"clusters": 2, "cluster_size": 5, "singletons": 8, "spread": 3, "near": True},
    {"clusters": 6, "cluster_size": 2, "singletons": 14, "spread": 1},
    {"clusters": 3, "cluster_size": 4, "singletons": 7, "spread": 3, "near": True,
     "awkward_ids": True},
    {"clusters": 1, "cluster_size": 6, "singletons": 3, "spread": 3, "near": True},
    {"clusters": 5, "cluster_size": 3, "singletons": 11, "spread": 2, "near": True},
    {"clusters": 2, "cluster_size": 2, "singletons": 2, "spread": 2, "awkward_ids": True},
    {"clusters": 4, "cluster_size": 5, "singletons": 15, "spread": 3, "near": True,
     "awkward_ids": True},
]


class Union:
    def __init__(self, keys):
        self.parent = {key: key for key in keys}

    def find(self, key):
        while self.parent[key] != key:
            self.parent[key] = self.parent[self.parent[key]]
            key = self.parent[key]
        return key

    def join(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def normalise(text: str) -> str:
    """Case folded, punctuation dropped, then runs of whitespace collapsed.
    Dropping punctuation before collapsing matters: "a . b" becomes "a b" and
    not "a  b"."""
    lowered = text.lower()
    stripped = "".join(ch for ch in lowered if ch.isalnum() or ch.isspace())
    return " ".join(stripped.split())


def shingles(text: str):
    """Overlapping word pairs of the normalised text, not character windows."""
    words = normalise(text).split()
    if len(words) < 2:
        return {" ".join(words)}
    return {words[i] + " " + words[i + 1] for i in range(len(words) - 1)}


def related(a: str, b: str) -> bool:
    if normalise(a) == normalise(b):
        return True
    return len(shingles(a) & shingles(b)) >= MATCH_THRESHOLD


def audit(records):
    """records is a list of (split, ident, text).  Grouping is transitive, so a
    chain of near duplicates is one group even when its ends do not match."""
    idents = [ident for _, ident, _ in records]
    union = Union(idents)
    for i in range(len(records)):
        for j in range(i + 1, len(records)):
            if related(records[i][2], records[j][2]):
                union.join(records[i][1], records[j][1])
    groups = {}
    for split, ident, _ in records:
        groups.setdefault(union.find(ident), []).append((split, ident))
    leaked = []
    for root in sorted(groups):
        members = groups[root]
        if len({split for split, _ in members}) < 2:
            continue
        leaked.append({
            "representative": min(ident for _, ident in members),
            "splits": sorted({split for split, _ in members}),
            "ids": sorted(ident for _, ident in members),
        })
    leaked.sort(key=lambda entry: entry["representative"])
    return leaked


def decode(data: bytes) -> dict:
    try:
        text = data.decode("ascii")
    except Exception:
        return {"error": "bad_magic"}
    lines = [line for line in text.split("\n") if line != ""]
    if not lines:
        return {"error": "bad_magic"}
    head = lines[0].split()
    if len(head) < 2 or head[0] != MAGIC_TOKEN:
        return {"error": "bad_magic"}
    try:
        version = int(head[1])
    except ValueError:
        return {"error": "bad_magic"}
    if version != VERSION:
        return {"error": "unsupported_version", "version": version}
    count = int(lines[1].split()[1])
    records = []
    seen = set()
    for index, line in enumerate(lines[2:2 + count]):
        parts = line.split(" ", 2)
        split, ident = parts[0], parts[1]
        body = parts[2] if len(parts) > 2 else ""
        if split not in _SPLITS:
            return {"error": "unknown_split", "split": split}
        if ident in seen:
            return {"error": "duplicate_id", "id": ident}
        seen.add(ident)
        if body.strip() == "":
            return {"error": "empty_record", "record": index}
        records.append((split, ident, body))
    leaked = audit(records)
    return {"version": VERSION, "record_count": len(records),
            "leak_count": len(leaked), "leaks": leaked}


def main() -> int:
    with open(sys.argv[1], "rb") as fh:
        result = decode(fh.read())
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
