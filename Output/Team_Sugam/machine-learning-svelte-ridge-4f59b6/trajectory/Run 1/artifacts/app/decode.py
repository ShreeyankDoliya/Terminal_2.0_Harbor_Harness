#!/usr/bin/env python3
"""PREDX tokeniser decoder (TENSF v1.0).

Reads one PREDX job file and prints exactly one JSON object describing how
each query word tokenises, or a rejection object for malformed jobs.
"""
import sys
import json


def build_result(text):
    # Files are ASCII, LF terminated. Decode as latin-1 so that each character
    # maps 1:1 to a byte value (needed for fallback piece numbering).
    lines = text.split('\n')

    # --- Header: magic + version -----------------------------------------
    header = lines[0] if lines else ''
    ht = header.split()
    if not ht or ht[0] != 'PREDX':
        return {"error": "bad_magic"}
    if len(ht) < 2 or ht[1] != '1':
        raw = ht[1] if len(ht) >= 2 else ''
        try:
            ver = int(raw)
        except ValueError:
            ver = raw
        return {"error": "unsupported_version", "version": ver}

    i = 1

    # --- vocab block ------------------------------------------------------
    vtok = lines[i].split()
    vocab_size = int(vtok[1])
    i += 1
    vocab = {}  # piece -> id
    for _ in range(vocab_size):
        parts = lines[i].split(' ', 1)
        pid = int(parts[0])
        piece = parts[1]
        vocab[piece] = pid
        i += 1

    # --- merges block -----------------------------------------------------
    mtok = lines[i].split()
    merge_count = int(mtok[1])
    i += 1
    merge_list = []  # (rank, left, right) in file order
    for _ in range(merge_count):
        toks = lines[i].split()
        rank = int(toks[0])
        left = toks[1]
        right = toks[2]
        merge_list.append((rank, left, right))
        i += 1

    # Rejection: two merges sharing a rank (checked before unknown_piece).
    seen_ranks = set()
    for rank, left, right in merge_list:
        if rank in seen_ranks:
            return {"error": "duplicate_rank", "rank": rank}
        seen_ranks.add(rank)

    # Rejection: a merge producing a piece not in the vocabulary.
    for rank, left, right in merge_list:
        produced = left + right
        if produced not in vocab:
            return {"error": "unknown_piece", "piece": produced}

    bpe_ranks = {}
    for rank, left, right in merge_list:
        bpe_ranks[(left, right)] = rank

    # --- queries block ----------------------------------------------------
    qtok = lines[i].split()
    query_count = int(qtok[1])
    i += 1
    queries = []
    for _ in range(query_count):
        queries.append(lines[i])
        i += 1

    # Rejection: an empty query (last in precedence order).
    for idx, q in enumerate(queries):
        if q == '':
            return {"error": "empty_query", "query": idx + 1}

    results = []
    for word in queries:
        pieces, ids = tokenize(word, vocab, bpe_ranks)
        results.append({"word": word, "pieces": pieces, "ids": ids})

    return {
        "version": 1,
        "vocab_size": vocab_size,
        "merge_count": merge_count,
        "query_count": query_count,
        "results": results,
    }


def tokenize(word, vocab, bpe_ranks):
    # A word starts as its individual characters; characters absent from the
    # vocabulary become fallback pieces "<N>" with N = 60000 + byte value.
    syms = []
    for ch in word:
        if ch in vocab:
            syms.append(ch)
        else:
            syms.append('<' + str(60000 + ord(ch)) + '>')

    # Apply merges until none applies. When several merges are available, the
    # lowest-ranked one wins (standard BPE); all non-overlapping occurrences of
    # that pair are merged left to right in one pass.
    while len(syms) > 1:
        best_rank = None
        best_pair = None
        for a, b in zip(syms, syms[1:]):
            r = bpe_ranks.get((a, b))
            if r is not None and (best_rank is None or r < best_rank):
                best_rank = r
                best_pair = (a, b)
        if best_pair is None:
            break
        a, b = best_pair
        merged = a + b
        new = []
        k = 0
        n = len(syms)
        while k < n:
            if k < n - 1 and syms[k] == a and syms[k + 1] == b:
                new.append(merged)
                k += 2
            else:
                new.append(syms[k])
                k += 1
        syms = new

    pieces = syms
    ids = []
    for p in syms:
        if p in vocab:
            ids.append(vocab[p])
        else:
            ids.append(int(p[1:-1]))  # fallback piece "<N>"
    return pieces, ids


def main():
    path = sys.argv[1]
    with open(path, 'rb') as fh:
        text = fh.read().decode('latin-1')
    result = build_result(text)
    sys.stdout.write(json.dumps(result) + '\n')
    sys.exit(0)


if __name__ == '__main__':
    main()
