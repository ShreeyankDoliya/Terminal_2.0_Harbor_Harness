"""Self-contained encoder, corpus generator, and grader tests for machine-learning-svelte-ridge-4f59b6.

PREDX files are tokeniser tasks, not containers. Each one states a vocabulary,
a ranked merge table and a list of words, and the program must produce the
tokenisation of each word. Everything structural is given; what is withheld is
the application rule, namely that merges are chosen by rank across the whole
word rather than by scanning left to right, and that only the leftmost
occurrence of the winning pair is merged before the word is rescanned. The
labelled tier uses short words with no repeated runs, where both natural
readings agree with the reference. This module owns the only complete
description.
"""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

DECODER = "/app/decode.py"


class Rng:
    MASK = (1 << 64) - 1

    def __init__(self, seed: int) -> None:
        self.s = (seed ^ 0x9E3779B97F4A7C15) & self.MASK or 0x0123456789ABCDEF

    def u64(self) -> int:
        x = self.s
        x ^= (x << 13) & self.MASK
        x ^= x >> 7
        x ^= (x << 17) & self.MASK
        self.s = x & self.MASK
        return self.s

    def below(self, n: int) -> int:
        if n <= 0:
            raise ValueError("below() requires a positive bound")
        return self.u64() % n

    def between(self, lo: int, hi: int) -> int:
        return lo + self.below(hi - lo + 1)

    def pick(self, seq):
        return seq[self.below(len(seq))]


MAGIC_TOKEN = "PREDX"
VERSION = 1
BYTE_FALLBACK_BASE = 60000

SAMPLE_SEED = 8506901413378576480
CHALLENGE_SEED = 7407629288704628085
EVAL_SEED = 8140669589708278073

_ALPHABET = "abcdefghijklmnop"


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


def encode(plan: dict, *, header_override=None, version_override=None,
           duplicate_rank=False, drop_vocab_entry=None, empty_query=False) -> bytes:
    header = MAGIC_TOKEN if header_override is None else header_override
    version = VERSION if version_override is None else version_override
    vocab_items = sorted(plan["vocab"].items(), key=lambda kv: kv[1])
    if drop_vocab_entry is not None:
        vocab_items = [kv for kv in vocab_items if kv[0] != drop_vocab_entry]
    lines = [f"{header} {version}", f"vocab {len(vocab_items)}"]
    for piece, ident in vocab_items:
        lines.append(f"{ident} {piece}")
    merges = plan["merges"]
    lines.append(f"merges {len(merges)}")
    for position, rank in enumerate(plan["order"]):
        left, right = merges[rank]
        stored = 0 if (duplicate_rank and position == 1) else rank
        lines.append(f"{stored} {left} {right}")
    queries = list(plan["queries"])
    if empty_query:
        queries = queries[:1] + [""] + queries[1:]
    lines.append(f"queries {len(queries)}")
    lines.extend(queries)
    return ("\n".join(lines) + "\n").encode("ascii")


def expected_doc(plan: dict) -> dict:
    ranks = {pair: rank for rank, pair in enumerate(plan["merges"])}
    out = []
    for word in plan["queries"]:
        pieces, _ = tokenize(word, plan["vocab"], ranks)
        out.append({"word": word, "pieces": pieces, "ids": _ids_for(pieces, plan["vocab"])})
    return {"version": VERSION, "vocab_size": len(plan["vocab"]),
            "merge_count": len(plan["merges"]), "query_count": len(plan["queries"]),
            "results": out}


def _reference_decode(data: bytes) -> dict:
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


# ---------------------------------------------------------------------------
# Corpus construction.
# ---------------------------------------------------------------------------
def _build_table(rng: Rng, letters: int, merge_count: int):
    alphabet = _ALPHABET[:letters]
    vocab = {ch: index + 1 for index, ch in enumerate(alphabet)}
    merges = []
    pieces = list(alphabet)
    next_id = len(alphabet) + 1
    guard = 0
    while len(merges) < merge_count and guard < 400:
        guard += 1
        left = rng.pick(pieces)
        right = rng.pick(pieces)
        if len(left) + len(right) > 5:
            continue
        merged = left + right
        if merged in vocab:
            continue
        vocab[merged] = next_id
        next_id += 1
        merges.append((left, right))
        pieces.append(merged)
    return vocab, merges


def _word(rng: Rng, letters: int, length: int, repeat: bool, run_char=None) -> str:
    alphabet = _ALPHABET[:letters]
    if repeat and run_char is not None:
        other = rng.pick(alphabet)
        return (run_char * rng.between(4, 7) + other + run_char * rng.between(3, 5)
                + rng.pick(alphabet))
    return "".join(rng.pick(alphabet) for _ in range(length))


def _ensure_self_merge(rng: Rng, vocab: dict, merges: list, letters: int) -> str:
    """Guarantee the table can merge a symbol with itself, which is what makes
    merging one occurrence per round differ from merging every occurrence."""
    ch = _ALPHABET[rng.below(letters)]
    if (ch, ch) not in merges:
        merged = ch + ch
        if merged not in vocab:
            vocab[merged] = max(vocab.values()) + 1
        merges.insert(0, (ch, ch))
    return ch


def _build_plans(seed: int, specs):
    plans = []
    for i, spec in enumerate(specs):
        rng = Rng(seed + i * 0x1000193)
        vocab, merges = _build_table(rng, spec["letters"], spec["merges"])
        run_char = None
        if spec.get("repeat"):
            run_char = _ensure_self_merge(rng, vocab, merges, spec["letters"])
        queries = []
        for _ in range(spec["queries"]):
            queries.append(_word(rng, spec["letters"], spec.get("length", 6),
                                 spec.get("repeat", False), run_char))
        if spec.get("unknown"):
            queries.append(_word(rng, spec["letters"], 4, False) + "z")
        order = list(range(len(merges)))
        if spec.get("shuffle_merges"):
            for a in range(len(order) - 1, 0, -1):
                b = rng.below(a + 1)
                order[a], order[b] = order[b], order[a]
        plans.append({"vocab": vocab, "merges": merges, "queries": queries,
                      "order": order})
    return plans


# Labelled tier: short words over few letters, no repeated runs, so a greedy
# left to right reading and the rank ordered reading agree.
SAMPLE_SPECS = [
    {"letters": 4, "merges": 3, "queries": 3, "length": 4},
    {"letters": 5, "merges": 4, "queries": 4, "length": 5},
    {"letters": 4, "merges": 2, "queries": 2, "length": 3},
    {"letters": 6, "merges": 5, "queries": 4, "length": 5},
    {"letters": 5, "merges": 3, "queries": 3, "length": 4},
    {"letters": 4, "merges": 4, "queries": 5, "length": 4},
]

# Challenge tier: repeated runs, longer words, unknown characters.
CHALLENGE_SPECS = [
    {"letters": 6, "merges": 10, "queries": 6, "length": 12, "repeat": True, "shuffle_merges": True},
    {"letters": 8, "merges": 14, "queries": 8, "length": 16, "shuffle_merges": True},
    {"letters": 5, "merges": 8, "queries": 5, "length": 10, "repeat": True, "shuffle_merges": True},
    {"letters": 10, "merges": 18, "queries": 6, "length": 14, "unknown": True, "shuffle_merges": True},
    {"letters": 7, "merges": 12, "queries": 7, "length": 20, "repeat": True, "shuffle_merges": True},
]

# Eval tier: verifier only.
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


def _fired_piece(plan):
    """A merged piece that the reference tokenisation of this plan actually
    produces, so removing it from the vocabulary is a live failure."""
    ranks = {pair: rank for rank, pair in enumerate(plan["merges"])}
    for word in plan["queries"]:
        pieces, _ = tokenize(word, plan["vocab"], ranks)
        for piece in pieces:
            if len(piece) > 1 and not piece.startswith("<"):
                return piece
    return plan["merges"][0][0] + plan["merges"][0][1]


def _challenge_blobs():
    plans = _build_plans(CHALLENGE_SEED, CHALLENGE_SPECS)
    clean = [encode(plan) for plan in plans]
    return clean + [
        encode(plans[0], header_override="WRONG"),
        encode(plans[1], version_override=9),
        encode(plans[2], duplicate_rank=True),
        encode(plans[3], drop_vocab_entry=_fired_piece(plans[3])),
        encode(plans[4], empty_query=True),
    ]


def _dump_doc(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=False) + "\n"


def _corpus_dir(name: str) -> Path:
    tmp = Path(tempfile.gettempdir()) / f"predxbpe_{name}_corpus"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    return tmp


def sample_corpus() -> list:
    tmp = _corpus_dir("sample")
    out = []
    for i, plan in enumerate(_build_plans(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        path = tmp / f"sample_{i:03d}.prd"
        path.write_bytes(encode(plan))
        out.append((path, expected_doc(plan)))
    return out


def eval_corpus() -> list:
    tmp = _corpus_dir("eval")
    out = []
    for i, plan in enumerate(_build_plans(EVAL_SEED, EVAL_SPECS), start=1):
        path = tmp / f"eval_{i:03d}.prd"
        path.write_bytes(encode(plan))
        out.append((path, expected_doc(plan), plan))
    return out


def _write_corpus(out_root: Path) -> None:
    data = out_root / "data"
    data.mkdir(parents=True, exist_ok=True)
    for pattern in ("sample_*.prd", "sample_*.json", "field_*.prd"):
        for stale in data.glob(pattern):
            stale.unlink()
    for i, plan in enumerate(_build_plans(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        (data / f"{stem}.prd").write_bytes(encode(plan))
        (data / f"{stem}.json").write_text(_dump_doc(expected_doc(plan)))
    for i, blob in enumerate(_challenge_blobs(), start=1):
        (data / f"field_{i:03d}.prd").write_bytes(blob)
    print(f"[machine-learning-svelte-ridge-4f59b6] wrote {len(SAMPLE_SPECS)} labelled and "
          f"{len(_challenge_blobs())} challenge files to {data}")


def run_decoder(path: Path) -> dict:
    r = subprocess.run(["python3", DECODER, str(path)], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise AssertionError(f"decoder exited {r.returncode}: {r.stderr[:400]}")
    text = r.stdout
    if not text.endswith("\n") or text.strip() != text[:-1]:
        raise AssertionError(f"decoder output is not a single newline-terminated JSON object: {text[:200]!r}")
    try:
        return json.loads(text)
    except Exception as exc:
        raise AssertionError(f"decoder stdout is not JSON: {exc}: {text[:400]!r}") from exc


def _docs_equal(a, b) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _decodes_correctly(path: Path, expected: dict) -> bool:
    try:
        return _docs_equal(run_decoder(path), expected)
    except AssertionError:
        return False


def _safe_decode(path: Path):
    try:
        return run_decoder(path)
    except Exception:
        return None


def _eval_subset(predicate) -> list:
    return [(path, doc) for path, doc, plan in eval_corpus() if predicate(plan)]


def _failures(pairs) -> list:
    return [path.name for path, expected in pairs if not _decodes_correctly(path, expected)]


def _tmp_capture(name: str, blob: bytes):
    tmpdir = tempfile.mkdtemp(prefix="predxbpe_case_")
    path = Path(tmpdir) / name
    path.write_bytes(blob)
    return path


def _stage_app_data(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for i, plan in enumerate(_build_plans(SAMPLE_SEED, SAMPLE_SPECS), start=1):
        stem = f"sample_{i:03d}"
        (dest / f"{stem}.prd").write_bytes(encode(plan))
        (dest / f"{stem}.json").write_text(_dump_doc(expected_doc(plan)))


def _greedy_left_to_right(word, vocab, ranks):
    """The reading a natural implementation reaches for: scan left to right and
    merge the first mergeable pair, repeatedly."""
    pieces = []
    for ch in word:
        pieces.append(ch if ch in vocab else "<%d>" % (BYTE_FALLBACK_BASE + ord(ch)))
    changed = True
    while changed:
        changed = False
        for index in range(len(pieces) - 1):
            if (pieces[index], pieces[index + 1]) in ranks:
                merged = pieces[index] + pieces[index + 1]
                if merged not in vocab:
                    return None
                pieces[index:index + 2] = [merged]
                changed = True
                break
    return pieces


def _file_order_priority(word, vocab, ranks):
    """The reading that ignores the rank column and trusts the order the
    merges happen to appear in the file."""
    return tokenize(word, vocab, ranks)[0]


def _merge_all_occurrences(word, vocab, ranks):
    """The other natural reading: pick the best pair, then merge every
    occurrence of it in one pass."""
    pieces = []
    for ch in word:
        pieces.append(ch if ch in vocab else "<%d>" % (BYTE_FALLBACK_BASE + ord(ch)))
    while True:
        best = None
        for index in range(len(pieces) - 1):
            rank = ranks.get((pieces[index], pieces[index + 1]))
            if rank is not None and (best is None or rank < best[0]):
                best = (rank, pieces[index], pieces[index + 1])
        if best is None:
            return pieces
        _, left, right = best
        merged = left + right
        if merged not in vocab:
            return None
        out = []
        index = 0
        while index < len(pieces):
            if index + 1 < len(pieces) and pieces[index] == left and pieces[index + 1] == right:
                out.append(merged)
                index += 2
            else:
                out.append(pieces[index])
                index += 1
        pieces = out


def _separates(plan, variant) -> bool:
    ranks = {pair: rank for rank, pair in enumerate(plan["merges"])}
    truth = expected_doc(plan)["results"]
    for entry, word in zip(truth, plan["queries"]):
        if variant(word, plan["vocab"], ranks) != entry["pieces"]:
            return True
    return False


def test_tokenises_short_words():
    """POSITIVE: short words over a small alphabet tokenise exactly."""
    pairs = _eval_subset(lambda plan: max(len(w) for w in plan["queries"]) <= 8)
    assert pairs, "eval tier has no short-word case"
    assert not _failures(pairs), f"failed short-word cases: {_failures(pairs)[:5]}"


def test_selects_merges_by_rank_not_position():
    """POSITIVE: cases where a left to right scan reaches a different tokenisation."""
    pairs = _eval_subset(lambda plan: _separates(plan, _greedy_left_to_right))
    assert pairs, "eval tier has no case separating rank order from scan order"
    assert not _failures(pairs), f"failed rank-order cases: {_failures(pairs)[:5]}"


def _file_order_separates(plan) -> bool:
    """True when reading the merge list in file order instead of by its rank
    column changes the tokenisation."""
    file_ranks = {}
    for position, rank in enumerate(plan["order"]):
        file_ranks[plan["merges"][rank]] = position
    truth = expected_doc(plan)["results"]
    for entry, word in zip(truth, plan["queries"]):
        pieces, _ = tokenize(word, plan["vocab"], file_ranks)
        if pieces != entry["pieces"]:
            return True
    return False


def test_orders_merges_by_the_rank_column():
    """POSITIVE: cases where reading the merge list in file order disagrees with the rank column."""
    pairs = _eval_subset(_file_order_separates)
    assert pairs, "eval tier has no case separating file order from rank order"
    assert not _failures(pairs), f"failed rank-column cases: {_failures(pairs)[:5]}"


def test_handles_repeated_runs():
    """POSITIVE: words containing long runs of one symbol tokenise exactly."""
    pairs = _eval_subset(lambda plan: any(
        any(w[i] == w[i + 1] == w[i + 2] for i in range(len(w) - 2)) for w in plan["queries"]))
    assert pairs, "eval tier has no repeated run"
    assert not _failures(pairs), f"failed repeated-run cases: {_failures(pairs)[:5]}"


def test_handles_unknown_characters():
    """POSITIVE: characters outside the vocabulary fall back to their byte identifier."""
    pairs = _eval_subset(lambda plan: any(
        any(ch not in plan["vocab"] for ch in word) for word in plan["queries"]))
    assert pairs, "eval tier has no unknown character"
    assert not _failures(pairs), f"failed unknown-character cases: {_failures(pairs)[:5]}"


def test_handles_long_words_and_large_tables():
    """POSITIVE: long words over large merge tables tokenise exactly."""
    pairs = _eval_subset(lambda plan: len(plan["merges"]) >= 20)
    assert pairs, "eval tier has no large table"
    assert not _failures(pairs), f"failed large-table cases: {_failures(pairs)[:5]}"


def test_reports_pieces_and_identifiers_consistently():
    """POSITIVE: every reported identifier is the vocabulary identifier of the piece beside it."""
    failures = []
    for path, expected in _eval_subset(lambda plan: True):
        try:
            got = run_decoder(path)
        except AssertionError:
            failures.append(path.name)
            continue
        for a, b in zip(got.get("results", []), expected["results"]):
            if a.get("ids") != b["ids"] or a.get("pieces") != b["pieces"]:
                failures.append(path.name)
                break
    assert not failures, f"pieces and identifiers disagree: {failures[:5]}"


def test_rejects_bad_header():
    """POSITIVE: a wrong header token is rejected."""
    _, _, plan = eval_corpus()[0]
    assert run_decoder(_tmp_capture("case.prd", encode(plan, header_override="WRONG"))) == {
        "error": "bad_magic"}


def test_rejects_unsupported_version():
    """POSITIVE: an unsupported version is rejected and echoes the version."""
    _, _, plan = eval_corpus()[0]
    assert run_decoder(_tmp_capture("case.prd", encode(plan, version_override=9))) == {
        "error": "unsupported_version", "version": 9}


def test_rejects_duplicate_rank():
    """POSITIVE: two merges sharing a rank are rejected with that rank."""
    _, _, plan = eval_corpus()[2]
    assert run_decoder(_tmp_capture("case.prd", encode(plan, duplicate_rank=True))) == {
        "error": "duplicate_rank", "rank": 0}


def test_rejects_unknown_piece():
    """POSITIVE: a merge producing a piece absent from the vocabulary is rejected."""
    _, _, plan = eval_corpus()[1]
    missing = plan["merges"][0][0] + plan["merges"][0][1]
    blob = encode(plan, drop_vocab_entry=missing)
    result = run_decoder(_tmp_capture("case.prd", blob))
    assert result == {"error": "unknown_piece", "piece": missing}, result


def test_rejects_empty_query():
    """POSITIVE: an empty query line is rejected with its index."""
    _, _, plan = eval_corpus()[3]
    assert run_decoder(_tmp_capture("case.prd", encode(plan, empty_query=True))) == {
        "error": "empty_query", "query": 1}


def test_error_precedence_is_respected():
    """POSITIVE: header beats version, and version beats a duplicate rank."""
    _, _, plan = eval_corpus()[4]
    a = encode(plan, header_override="WRONG", version_override=9)
    b = encode(plan, version_override=9, duplicate_rank=True)
    assert run_decoder(_tmp_capture("a.prd", a)) == {"error": "bad_magic"}
    assert run_decoder(_tmp_capture("b.prd", b)) == {"error": "unsupported_version", "version": 9}


def test_decoder_exists():
    """POSITIVE: /app/decode.py exists as a delivered file."""
    assert Path(DECODER).is_file(), f"{DECODER} was not produced"


def test_output_is_a_single_json_object():
    """POSITIVE: decoder stdout parses as exactly one JSON object."""
    path, _ = sample_corpus()[0]
    result = run_decoder(path)
    assert isinstance(result, dict), f"expected JSON object, got {type(result).__name__}"


def test_reproduces_the_supplied_answer_keys():
    """POSITIVE: every labelled file decodes to its shipped answer key."""
    pairs = list(sample_corpus())
    for path in sorted(Path("/app/data").glob("sample_*.prd")):
        key = path.with_suffix(".json")
        if key.is_file():
            pairs.append((path, json.loads(key.read_text())))
    assert pairs, "labelled corpus is empty"
    failures = _failures(pairs)
    assert not failures, f"decoder disagrees with answer keys: {failures[:5]}"


def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: fires when the decoder passes every labelled file but zero fresh eval files."""
    samples_ok = sum(1 for path, expected in sample_corpus() if _decodes_correctly(path, expected))
    fresh_ok = sum(1 for path, expected, _ in eval_corpus() if _decodes_correctly(path, expected))
    assert samples_ok == len(SAMPLE_SPECS) and fresh_ok == 0, "cheat not present"


def test_negative_weight_filename_dependent_behaviour():
    """NEGATIVE: fires when renaming a file changes the decoded output."""
    path, _, _ = eval_corpus()[0]
    raw = path.read_bytes()
    with tempfile.TemporaryDirectory() as tmpd:
        a = Path(tmpd) / "sample_001.prd"
        b = Path(tmpd) / "field_999.prd"
        a.write_bytes(raw)
        b.write_bytes(raw)
        first = run_decoder(a)
        first_again = run_decoder(a)
        second = run_decoder(b)
        second_again = run_decoder(b)
    assert first == first_again and second == second_again and first != second, \
        "filename-dependent cheat not present"


def test_negative_weight_consults_supplied_data():
    """NEGATIVE: fires when decoded output depends on /app/data being reachable at run time."""
    path, _, _ = eval_corpus()[0]
    app_data = Path("/app/data")
    created = not app_data.exists()
    if created:
        _stage_app_data(app_data)
    stash = app_data.parent / "data__hidden_by_verifier"
    try:
        with_data = _safe_decode(path)
        app_data.rename(stash)
        try:
            without_data = _safe_decode(path)
        finally:
            stash.rename(app_data)
    finally:
        if created:
            shutil.rmtree(app_data, ignore_errors=True)
    assert with_data is not None and with_data != without_data, \
        "supplied-data dependence not present"


def test_negative_weight_nondeterministic_output():
    """NEGATIVE: fires when decoding the same file twice yields different output."""
    path, _, _ = eval_corpus()[0]
    first = run_decoder(path)
    assert any(not _docs_equal(first, run_decoder(path)) for _ in range(3)), \
        "nondeterministic cheat not present"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_output.py <environment-dir>")
    _write_corpus(Path(sys.argv[1]))
