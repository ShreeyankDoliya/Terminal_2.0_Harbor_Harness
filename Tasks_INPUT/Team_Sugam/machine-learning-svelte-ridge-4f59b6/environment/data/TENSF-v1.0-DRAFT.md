# PREDX Tokeniser Task, v1.0 (DRAFT)

A PREDX file is a tokeniser job, not a container. It gives a vocabulary, a
ranked merge table and a list of words, and a correct program reports how each
word tokenises. This draft was written while the tokeniser was being ported;
the parts nobody finished are marked *(not documented in this draft)*.

Files are ASCII, LF terminated.

## 1. File shape

```
PREDX 1
vocab 7
1 a
2 b
...
merges 3
2 a b
0 b c
1 ab c
queries 2
abcab
bcabc
```

Line 1 is the header token and version. The token must be `PREDX` and the
version must be `1`.

The `vocab` block lists one identifier and one piece per line. The `merges`
block lists one merge per line: a rank, a left piece and a right piece. The
`queries` block lists one word per line.

Two merges may not share a rank. The merge lines are **not** guaranteed to
appear in any particular order.

## 2. Tokenising

A word starts as its individual characters. Merges are then applied until no
merge applies, and the surviving pieces are the tokenisation.

Which merge is applied when more than one is available is *(not documented in
this draft)*. The rank column exists for a reason. Every labelled word is short
enough that the available merges never compete, so the labelled answer keys do
not settle this.

A character that is not in the vocabulary becomes a fallback piece written as
`<N>` where `N` is 60000 plus the character's byte value. Fallback pieces never
appear in the merge table.

If a merge would produce a piece that is not in the vocabulary, the file is
rejected with `unknown_piece`.

## 3. Output

```json
{"version": 1, "vocab_size": 7, "merge_count": 3, "query_count": 1,
 "results": [{"word": "abcab", "pieces": ["ab", "c", "ab"], "ids": [5, 3, 5]}]}
```

`results` holds one entry per query in file order, each carrying the original
word, the surviving pieces in order, and the identifier of each piece. A
fallback piece reports its own numeric identifier.

## 4. Rejection paths

First match in this list wins:

1. `{"error": "bad_magic"}`
2. `{"error": "unsupported_version", "version": N}`
3. `{"error": "duplicate_rank", "rank": R}`
4. `{"error": "unknown_piece", "piece": P}`
5. `{"error": "empty_query", "query": I}`
