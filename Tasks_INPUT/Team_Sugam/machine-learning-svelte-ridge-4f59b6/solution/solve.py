"""Reference PREDX tokeniser.  Delivered to /app/decode.py by solve.sh.

Reads one task file, tokenises every query in it, prints one JSON object,
exits zero.  Standard library only, no access to /app/data at run time, no
state carried between invocations."""
from __future__ import annotations

import json
import struct
import sys

MAGIC_TOKEN = "PREDX"
VERSION = 1
BYTE_FALLBACK_BASE = 60000
SAMPLE_SPECS = [
    {"letters": 4, "merges": 3, "queries": 3, "length": 4},
    {"letters": 5, "merges": 4, "queries": 4, "length": 5},
    {"letters": 4, "merges": 2, "queries": 2, "length": 3},
    {"letters": 6, "merges": 5, "queries": 4, "length": 5},
    {"letters": 5, "merges": 3, "queries": 3, "length": 4},
    {"letters": 4, "merges": 4, "queries": 5, "length": 4},
]
CHALLENGE_SPECS = [
    {"letters": 6, "merges": 10, "queries": 6, "length": 12, "repeat": True, "shuffle_merges": True},
    {"letters": 8, "merges": 14, "queries": 8, "length": 16, "shuffle_merges": True},
    {"letters": 5, "merges": 8, "queries": 5, "length": 10, "repeat": True, "shuffle_merges": True},
    {"letters": 10, "merges": 18, "queries": 6, "length": 14, "unknown": True, "shuffle_merges": True},
    {"letters": 7, "merges": 12, "queries": 7, "length": 20, "repeat": True, "shuffle_merges": True},
]
EVAL_SPECS = [
    {"letters": 4, "merges": 3, "queries": 3, "length": 4},
    {"letters": 6, "merges": 10, "queries": 6, "length": 12, "repeat": True, "shuffle_merges": True},
    {"letters": 8, "merges": 16, "queries": 8, "length": 18, "repeat": True, "shuffle_merges": True},
    {"letters": 5, "merges": 9, "queries": 6, "length": 10, "repeat": True, "shuffle_merges": True},
    {"letters": 10, "merges": 20, "queries": 6, "length": 15, "unknown": True, "shuffle_merges": True},
    {"letters": 7, "merges": 12, "queries": 9, "length": 22, "repeat": True, "shuffle_merges": True},
    {"letters": 6, "merges": 6, "queries": 4, "length": 7},
    {"letters": 9, "merges": 22, "queries": 10, "length": 24, "shuffle_merges": True},
    {"letters": 4, "merges": 5, "queries": 5, "length": 9, "repeat": True, "shuffle_merges": True},
    {"letters": 12, "merges": 24, "queries": 8, "length": 20, "unknown": True, "shuffle_merges": True},
]


def tokenize(word: str, vocab: dict, ranks: dict):
    """Repeatedly merge the adjacent pair with the lowest rank.  Only the
    leftmost occurrence of that pair is merged per round, and the list is then
    rescanned from scratch."""
    pieces = []
    for ch in word:
        if ch in vocab:
            pieces.append(ch)
        else:
            pieces.append("<%d>" % (BYTE_FALLBACK_BASE + ord(ch)))
    while True:
        best_rank = None
        best_index = None
        for index in range(len(pieces) - 1):
            rank = ranks.get((pieces[index], pieces[index + 1]))
            if rank is None:
                continue
            if best_rank is None or rank < best_rank:
                best_rank = rank
                best_index = index
        if best_index is None:
            break
        merged = pieces[best_index] + pieces[best_index + 1]
        if merged not in vocab:
            return None, merged
        pieces[best_index:best_index + 2] = [merged]
    return pieces, None


def _ids_for(pieces, vocab):
    out = []
    for piece in pieces:
        if piece.startswith("<") and piece.endswith(">"):
            out.append(int(piece[1:-1]))
        else:
            out.append(vocab[piece])
    return out


def decode(data: bytes) -> dict:
    try:
        text = data.decode("ascii")
    except Exception:
        return {"error": "bad_magic"}
    lines = text.split("\n")
    while lines and lines[-1] == "":
        lines.pop()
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

    cursor = 1
    vocab_count = int(lines[cursor].split()[1])
    cursor += 1
    vocab = {}
    for _ in range(vocab_count):
        ident, piece = lines[cursor].split(" ", 1)
        vocab[piece] = int(ident)
        cursor += 1
    merge_count = int(lines[cursor].split()[1])
    cursor += 1
    merges = []
    seen_ranks = set()
    for _ in range(merge_count):
        parts = lines[cursor].split()
        rank = int(parts[0])
        if rank in seen_ranks:
            return {"error": "duplicate_rank", "rank": rank}
        seen_ranks.add(rank)
        merges.append((rank, parts[1], parts[2]))
        cursor += 1
    query_count = int(lines[cursor].split()[1])
    cursor += 1
    queries = lines[cursor:cursor + query_count]
    for index, word in enumerate(queries):
        if word == "":
            return {"error": "empty_query", "query": index}

    ranks = {(left, right): rank for rank, left, right in merges}
    results = []
    for word in queries:
        pieces, missing = tokenize(word, vocab, ranks)
        if pieces is None:
            return {"error": "unknown_piece", "piece": missing}
        results.append({"word": word, "pieces": pieces, "ids": _ids_for(pieces, vocab)})
    return {"version": VERSION, "vocab_size": vocab_count, "merge_count": merge_count,
            "query_count": query_count, "results": results}


def main() -> int:
    with open(sys.argv[1], "rb") as fh:
        result = decode(fh.read())
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
