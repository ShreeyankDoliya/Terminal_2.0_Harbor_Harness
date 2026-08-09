#!/usr/bin/env python3
"""PARQM v1.0 split-leakage audit.

Reads one PARQM manifest and prints exactly one JSON object describing which
records leak across dataset splits once near-duplicate records are grouped.

Format recap (see PARQM-v1.0-DRAFT.md):
  line 1 : header token ("PARQM") and version ("5")
  line 2 : "records N"           (declared count; not authoritative here)
  line 3+: <split> <id> <text>   fields separated by single spaces, text to EOL

Undocumented pieces recovered from the field manifests:
  * Near-duplicate rule: two records match when their normalised token
    sequences have equal length and differ in at most one position
    (Hamming distance <= 1; exact duplicates are the distance-0 case).
    The field manifests contain reordered same-vocabulary distractor records
    that a set/multiset rule would wrongly merge -- positional comparison
    keeps them separate, which is how they were clearly constructed.
  * Grouping: single-linkage connected components (transitive closure of the
    match relation).
  * Representative: the ascending (lexicographic) minimum id of the group,
    consistent with the ascending ordering used everywhere else in the output.
"""

import json
import re
import sys

VALID_SPLITS = ("test", "train", "val")

_PUNCT = re.compile(r"[^\w\s]")
_WS = re.compile(r"\s+")


def normalise(text):
    """Case-fold, strip punctuation and collapse whitespace to single spaces."""
    folded = text.casefold()
    stripped = _PUNCT.sub("", folded)
    collapsed = _WS.sub(" ", stripped).strip()
    return collapsed.split(" ") if collapsed else []


def audit(raw):
    # Split into lines, dropping a single trailing newline artefact.
    lines = raw.split("\n")
    if lines and lines[-1] == "":
        lines.pop()

    header = lines[0] if lines else ""
    header_parts = header.split(" ")
    token = header_parts[0] if header_parts else ""

    # 1. bad_magic -- header token must be exactly PARQM.
    if token != "PARQM":
        return {"error": "bad_magic"}

    # 2. unsupported_version -- version must be exactly 5.
    version_raw = header_parts[1] if len(header_parts) > 1 else ""
    try:
        version = int(version_raw)
    except ValueError:
        version = version_raw
    if version != 5:
        return {"error": "unsupported_version", "version": version}

    # Record lines start after the header and the "records N" line.
    record_lines = lines[2:]

    parsed = []  # (split, id, tokens, text_present)
    for line in record_lines:
        parts = line.split(" ", 2)
        split = parts[0] if len(parts) > 0 else ""
        rid = parts[1] if len(parts) > 1 else ""
        text = parts[2] if len(parts) > 2 else ""
        parsed.append((split, rid, normalise(text), text))

    # 3. duplicate_id -- ids must be unique across the manifest.
    seen = set()
    for split, rid, tokens, text in parsed:
        if rid in seen:
            return {"error": "duplicate_id", "id": rid}
        seen.add(rid)

    # 4. unknown_split -- split must be train / val / test.
    for split, rid, tokens, text in parsed:
        if split not in VALID_SPLITS:
            return {"error": "unknown_split", "split": split}

    # 5. empty_record -- no record may have empty text (1-based record index).
    for idx, (split, rid, tokens, text) in enumerate(parsed, start=1):
        if text.strip() == "":
            return {"error": "empty_record", "record": idx}

    # --- Grouping via single-linkage connected components -------------------
    n = len(parsed)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        parent[find(a)] = find(b)

    def matches(a, b):
        if len(a) != len(b):
            return False
        diff = 0
        for x, y in zip(a, b):
            if x != y:
                diff += 1
                if diff > 1:
                    return False
        return True

    for i in range(n):
        ti = parsed[i][2]
        for j in range(i + 1, n):
            if matches(ti, parsed[j][2]):
                union(i, j)

    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)

    leaks = []
    for members in groups.values():
        ids = sorted(parsed[i][1] for i in members)
        splits = sorted({parsed[i][0] for i in members})
        if len(splits) > 1:  # spans more than one split -> leak
            leaks.append({
                "representative": ids[0],
                "splits": splits,
                "ids": ids,
            })

    leaks.sort(key=lambda leak: leak["representative"])

    return {
        "version": version,
        "record_count": n,
        "leak_count": len(leaks),
        "leaks": leaks,
    }


def main():
    path = sys.argv[1]
    with open(path, "r", encoding="ascii", errors="surrogateescape") as fh:
        raw = fh.read()
    sys.stdout.write(json.dumps(audit(raw)) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
