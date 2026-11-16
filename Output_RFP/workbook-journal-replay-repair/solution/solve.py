#!/usr/bin/env python3
"""Reference repair for the gridjournal repository.

Copies /app/repo, applies the repair hunks below (each must match exactly
once), runs the visible suite, packs the repaired tree into
/app/out/patched-repo.zip and runs the repaired package on the shipped export
to write the three module documents, then writes the delivery reports.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

APP = Path(os.environ.get("APP_ROOT", "/app"))
REPO = APP / "repo"
CI = APP / "ci"
EXPORT = CI / "export"
OUT = APP / "out"
ARTIFACTS = [
    "/app/out/patched-repo.zip",
    "/app/out/repair-report.json",
    "/app/out/module_core.json",
    "/app/out/module_parser.json",
    "/app/out/module_report.json",
    "/app/out/test_fixes.json",
    "/app/out/summary.json",
]

# (file under src/gridjournal, text in the shipped repository, repaired text)
HUNKS = [
    ('parser.py', 'DESK_CODES = {1: SET, 2: INS_ROWS, 3: DEL_ROWS, 4: INS_COLS, 5: DEL_COLS, 6: NAME}', 'DESK_CODES = {1: SET, 2: INS_ROWS, 3: INS_COLS, 4: DEL_ROWS, 5: DEL_COLS, 6: NAME}'),
    ('core.py', 'NODE_ORDER = {"a": 0, "b": 1, "c": 2}\n', 'NODE_ORDER = {"a": 0, "b": 1, "c": 2}\n\n\n# ---------------------------------------------------------------- mobile builds\n\ndef mobile_leads(feeds: dict[str, Op], receipts: list[Receipt], sessions: dict) -> dict[str, int]:\n    """How far ahead of the revision it saw each mobile build writes ``base=``.\n\n    An applied operation\'s base is always lower than its revision, so a build\n    writes at least base - rev + 1 ahead; the logged revisions settle it.\n    """\n    logged = {r.op_id: r.rev for r in receipts if r.status == "applied" and r.rev is not None}\n    lead: dict[str, int] = {}\n    for op in feeds.values():\n        if op.source == "mobile" and op.op_id in logged:\n            build = sessions[op.session].build\n            lead[build] = max(lead.get(build, 0), op.base - logged[op.op_id] + 1)\n    return lead\n'),
    ('core.py', '    aliases = parser.read_directory(root)\n', '    aliases = parser.read_directory(root)\n    lead = mobile_leads(feeds, receipts, sessions)\n    for op in feeds.values():\n        if op.source == "mobile":\n            op.base -= lead.get(sessions[op.session].build, 0)\n'),
    ('core.py', 'import bisect\n', 'import bisect\nimport itertools\n'),
    ('core.py', '# ---------------------------------------------------------------- transforms\n', '# ---------------------------------------------------------------- node clocks\n\nMAX_OFFSET = 900  # a node clock is never more than 15 minutes off\nSTEP_GAP = 1800  # an idle hour on the node, less the largest possible step\n\n\ndef _logged_pairs(receipts: list[Receipt]) -> list[tuple[Receipt, Receipt]]:\n    """Receipts adjacent in a book\'s logged revision order, on different nodes."""\n    per_book: dict[str, list[Receipt]] = {}\n    for r in receipts:\n        if r.status == "applied" and r.rev is not None:\n            per_book.setdefault(r.book, []).append(r)\n    pairs = []\n    for items in per_book.values():\n        items.sort(key=lambda r: r.rev)\n        pairs.extend((x, y) for x, y in zip(items, items[1:]) if x.node != y.node)\n    return pairs\n\n\ndef _logged_splits(log: list[Receipt], pairs) -> list[int]:\n    """Possible indexes of the first post-step receipt of a node\'s log ([0]: no step needed).\n\n    Only pairs with node ``a`` are used here: ``a`` is the sequencer clock.\n    """\n    pos = {id(r): i for i, r in enumerate(log)}\n    lo = [-MAX_OFFSET] * len(log)\n    hi = [MAX_OFFSET] * len(log)\n    for x, y in pairs:\n        if x.node == "a" and id(y) in pos:  # x first: stamp_x <= stamp_y - off_y\n            i = pos[id(y)]\n            hi[i] = min(hi[i], y.stamp - x.stamp)\n        elif y.node == "a" and id(x) in pos:  # x first: stamp_x - off_x <= stamp_y\n            i = pos[id(x)]\n            lo[i] = max(lo[i], x.stamp - y.stamp)\n    n = len(log)\n    pre_lo, pre_hi = [-MAX_OFFSET] * (n + 1), [MAX_OFFSET] * (n + 1)\n    for i in range(n):\n        pre_lo[i + 1], pre_hi[i + 1] = max(pre_lo[i], lo[i]), min(pre_hi[i], hi[i])\n    suf_lo, suf_hi = [-MAX_OFFSET] * (n + 1), [MAX_OFFSET] * (n + 1)\n    for i in range(n - 1, -1, -1):\n        suf_lo[i], suf_hi[i] = max(suf_lo[i + 1], lo[i]), min(suf_hi[i + 1], hi[i])\n    if suf_lo[0] <= suf_hi[0]:\n        return [0]\n    return [k for k in range(1, n) if log[k].stamp - log[k - 1].stamp >= STEP_GAP\n            and pre_lo[k] <= pre_hi[k] and suf_lo[k] <= suf_hi[k]]\n\n\ndef _bounds(segment_of, pairs) -> dict:\n    """Tightest offsets of every clock segment, node a fixed at 0 (Floyd-Warshall)."""\n    keys = sorted({segment_of(r) for x, y in pairs for r in (x, y)} | {("a", 0)})\n    inf = float("inf")\n    dist = {(u, v): (0 if u == v else inf) for u in keys for v in keys}\n    for x, y in pairs:\n        u, v = segment_of(x), segment_of(y)\n        if u != v:  # off_v - off_u <= stamp_y - stamp_x\n            dist[(u, v)] = min(dist[(u, v)], y.stamp - x.stamp)\n    for k in keys:\n        for i in keys:\n            for j in keys:\n                if dist[(i, k)] + dist[(k, j)] < dist[(i, j)]:\n                    dist[(i, j)] = dist[(i, k)] + dist[(k, j)]\n    if any(dist[(k, k)] < 0 for k in keys):\n        return None\n    zero = ("a", 0)\n    return {k: (max(-MAX_OFFSET, -dist[(k, zero)]), min(MAX_OFFSET, dist[(zero, k)])) for k in keys}\n\n\ndef _legacy_violations(legacy: dict[str, list[Receipt]], offset, base_of, movers: set) -> tuple[int, int]:\n    """Legacy operations ordered at or before their own base revision, (movers, others)."""\n    moved = other = 0\n    for items in legacy.values():\n        chain = sorted(items, key=lambda r: (r.stamp - offset(r), NODE_ORDER[r.node], r.line))\n        for rev, r in enumerate(chain, 1):\n            if base_of.get(r.op_id, -1) >= rev:\n                if id(r) in movers:\n                    moved += 1\n                else:\n                    other += 1\n    return moved, other\n\n\ndef settle_clocks(receipts: list[Receipt], feeds: dict[str, Op]) -> dict:\n    """Turn every receipt stamp into an instant on the sequencer clock.\n\n    Each of nodes b and c runs a whole number of seconds off the sequencer\n    clock and is stepped at most once, after an idle hour.  The logged\n    revisions bound every offset after the upgrade; before it, the only\n    witness is that an operation is applied after its base revision.\n    """\n    logs: dict[str, list[Receipt]] = {}\n    for r in receipts:\n        logs.setdefault(r.node, []).append(r)\n    for log in logs.values():\n        log.sort(key=lambda r: r.line)\n    pairs = _logged_pairs(receipts)\n    nodes = sorted(node for node in logs if node != "a")\n    options = [_logged_splits(logs[node], pairs) for node in nodes]\n    index = {id(r): i for log in logs.values() for i, r in enumerate(log)}\n    split: dict[str, int] = {}\n\n    def segment_of(r):\n        if r.node == "a":\n            return ("a", 0)\n        return (r.node, 1 if index[id(r)] >= split[r.node] else 0)\n\n    bounds = None\n    for choice in itertools.product(*options):\n        split = dict(zip(nodes, choice))\n        bounds = _bounds(segment_of, pairs)\n        if bounds is not None:\n            break\n    if bounds is None:\n        raise ValueError("no clock steps explain the logged revisions")\n    value = {k: lo for k, (lo, hi) in bounds.items()}\n    for node, k in split.items():\n        if k == 0:  # no step after the upgrade: the logged offset holds unless the legacy era says otherwise\n            value[(node, 0)] = value.get((node, 1), 0)\n    legacy: dict[str, list[Receipt]] = {}\n    for r in receipts:\n        if r.status == "applied" and r.rev is None:\n            legacy.setdefault(r.book, []).append(r)\n    base_of = {op_id: op.base for op_id, op in feeds.items()}\n    plan = {node: split[node] for node in split}\n    for node in sorted(split):\n        if split[node] != 0 or not legacy:\n            continue\n        log = logs[node]\n        first_logged = next((i for i, r in enumerate(log) if r.rev is not None), len(log))\n        candidates = [k for k in range(1, first_logged + 1)\n                      if k < len(log) and log[k].stamp - log[k - 1].stamp >= STEP_GAP\n                      or k == len(log)]\n\n        def offset_with(k, v):\n            def offset(r):\n                if r.node == "a":\n                    return 0\n                if r.node == node and index[id(r)] < k:\n                    return v\n                return value[segment_of(r)]\n            return offset\n\n        if _legacy_violations(legacy, offset_with(0, 0), base_of, set()) == (0, 0):\n            continue\n        for k in candidates:\n            movers = {id(r) for r in log[:k]}\n            lo, hi = -MAX_OFFSET, MAX_OFFSET\n            if _legacy_violations(legacy, offset_with(k, hi), base_of, movers)[1]:\n                continue\n            while lo < hi:  # smallest offset with no violation among the others\n                mid = (lo + hi) // 2\n                if _legacy_violations(legacy, offset_with(k, mid), base_of, movers)[1]:\n                    lo = mid + 1\n                else:\n                    hi = mid\n            if _legacy_violations(legacy, offset_with(k, lo), base_of, movers) == (0, 0):\n                plan[node] = k\n                value[(node, 0)] = lo\n                break\n        else:\n            raise ValueError(f"node {node}: no clock offset orders the legacy receipts")\n    split.update(plan)\n    for r in receipts:\n        r.instant = r.stamp - value[segment_of(r)]\n    return {"split": split, "value": value}\n\n\n# ---------------------------------------------------------------- transforms\n'),
    ('core.py', '    ordered, duplicates, late = sequence(', '    settle_clocks(receipts, feeds)\n    ordered, duplicates, late = sequence('),
    ('parser.py', '(alias.valid_to is None or session.opened <= alias.valid_to)', '(alias.valid_to is None or session.opened < alias.valid_to)'),
    ('parser.py', '        local, _, domain = value.lower().partition("@")\n', '        local, _, domain = value.lower().partition("@")\n        local = local.split("+", 1)[0]\n'),
    ('parser.py', '  | (?P<range>\\$?[A-Za-z]{1,3}[0-9]+:\\$?[A-Za-z]{1,3}[0-9]+)\n  | (?P<ref>\\$?[A-Za-z]{1,3}[0-9]+(?![A-Za-z0-9_.(]))', '  | (?P<range>\\$?[A-Za-z]{1,3}\\$?[0-9]+:\\$?[A-Za-z]{1,3}\\$?[0-9]+)\n  | (?P<ref>\\$?[A-Za-z]{1,3}\\$?[0-9]+(?![A-Za-z0-9_.(]))'),
    ('core.py', '            return\n    elif item.op.kind == NAME:', '            return\n        item.content = rewrite_formula(item.content, kind, at, n)\n    elif item.op.kind == NAME:'),
    ('core.py', '                if prior.rev < item.rev \\\n                        and prior.op.kind in STRUCTURAL and prior.status == "applied":', '                if prior.rev < item.rev and prior.op.session != op.session \\\n                        and prior.op.kind in STRUCTURAL and prior.status == "applied":'),
    ('core.py', '    if at <= lo < at + n or at <= hi < at + n:\n        return None\n    return shift_index(lo, kind, at, n), shift_index(hi, kind, at, n)', '    survivors = [i for i in range(lo, hi + 1) if not at <= i < at + n]\n    if not survivors:\n        return None\n    return shift_index(survivors[0], kind, at, n), shift_index(survivors[-1], kind, at, n)'),
    ('core.py', '        if mine_insert and other_insert:\n            if item.at > at:', '        if mine_insert and other_insert:\n            if item.at >= at:'),
    ('core.py', '        col = parser.col_number(letters)\n        if _axis(kind) == "row" and not row_abs:\n            row = shift_index(row, kind, at, n)\n        elif _axis(kind) == "col" and not col_abs:\n            col = shift_index(col, kind, at, n)', '        col = parser.col_number(letters)\n        if _axis(kind) == "row":\n            row = shift_index(row, kind, at, n)\n        else:\n            col = shift_index(col, kind, at, n)'),
    ('core.py', '    book.cells = moved', '    book.cells = moved\n    names = {}\n    for key, (spelling, rect) in book.names.items():\n        rect = shift_rect(rect, kind, at, n)\n        if rect is not None:\n            names[key] = (spelling, rect)\n    book.names = names'),
    ('core.py', '        book.names[item.name] = (item.name, parser.parse_range(item.ref))', '        book.names[item.name.casefold()] = (item.name, parser.parse_range(item.ref))'),
    ('calc.py', '        hit = names.get(node[1])', '        hit = names.get(node[1].casefold())'),
    ('calc.py', '            hit = self.names.get(node[1])', '            hit = self.names.get(node[1].casefold())'),
    ('calc.py', '                    hit = self.names.get(arg[1])\n                    if hit is None:\n                        return numbers', '                    hit = self.names.get(arg[1].casefold())\n                    if hit is None:\n                        return numbers'),
    ('calc.py', '                        hit = self.names.get(arg[1])\n                        if hit is None:\n                            continue', '                        hit = self.names.get(arg[1].casefold())\n                        if hit is None:\n                            continue'),
    ('core.py', '        kept = [r for r in chain if r.instant < as_of]', '        kept = [r for r in chain if r.instant <= as_of]'),
    ('calc.py', '            return ("n", _round(value[1], int(places[1]), False))', '            return ("n", _round(value[1], int(places[1]), self.book.compat < 3))'),
    ('calc.py', '            out.extend((row, col) for col in self.rows[row] if c1 <= col <= c2)\n        out.sort(key=lambda key: (key[1], key[0]))\n        return out', '            out.extend((row, col) for col in self.rows[row] if c1 <= col <= c2)\n        return out'),
    ('calc.py', '        self.cycle_members = self.cyclic_cells()\n        tainted = set(self.cycle_members)\n        grew = True\n        while grew:\n            grew = False\n            for key, targets in graph.items():\n                if key not in tainted and any(t in tainted for t in targets):\n                    tainted.add(key)\n                    grew = True\n        for key in tainted:\n            self.values[key] = ("e", ERR_CYCLE)', '        self.cycle_members = self.cyclic_cells()\n        for key in self.cycle_members:\n            self.values[key] = ("e", ERR_CYCLE)'),
    ('calc.py', '            a, b = left[1], right[1]\n        else:', '            a, b = left[1], right[1]\n            if left[0] == "s":\n                a, b = a.casefold(), b.casefold()\n        else:'),
    ('calc.py', '                    total += sum(1 for v in self.rect_values(rect) if v[0] in ("n", "s"))', '                    total += sum(1 for v in self.rect_values(rect) if v[0] == "n")'),
    ('calc.py', '            if not numbers:\n                return ("e", ERR_VALUE)', '            if not numbers:\n                return ("n", Fraction(0))'),
    ('calc.py', '    if value.denominator == 1:\n        return str(value.numerator)\n    return repr(float(value))\n    den = value.denominator\n    twos = fives = 0', '    den = value.denominator\n    twos = fives = 0'),
    ('report.py', '    for bid in sorted(run.books, key=lambda b: run.books[b].title):\n        book = run.books[bid]', '    for bid in sorted(run.books):\n        book = run.books[bid]'),
    ('core.py', '            overlap = max(0, min(hi, at + n) - max(lo, at))\n            if item.at >= at + n:\n                item.at -= n\n            elif item.at > at:\n                item.at = at', '            overlap = max(0, min(hi, at + n) - max(lo, at))\n            if item.at >= at + n:\n                item.at -= n\n            elif item.at > at:\n                item.at = at\n            item.n -= overlap\n            if item.n == 0:\n                item.status = "absorbed"'),
    ('core.py', '            if at <= item.at:\n                item.at += n', '            if at <= item.at:\n                item.at += n\n            elif at < item.at + item.n:\n                item.n += n'),
    ('calc.py', '            truth = cond != EMPTY and cond[1] not in (0, "")', '            if cond[0] == "s":\n                return ("e", ERR_VALUE)\n            truth = cond != EMPTY and cond[1] != 0'),
    ('calc.py', '        return self.eval(tree)', '        value = self.eval(tree)\n        if value == EMPTY:\n            return ("n", Fraction(0))\n        return value'),
]


def tree_files(root: Path) -> dict[str, bytes]:
    files = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if path.is_file() and "__pycache__" not in rel.parts and path.suffix != ".pyc":
            files[rel.as_posix()] = path.read_bytes()
    return files


def apply_hunks(repo: Path) -> None:
    for fname, broken, repaired in HUNKS:
        path = repo / "src" / "gridjournal" / fname
        text = path.read_text(encoding="utf-8")
        count = text.count(broken)
        if count != 1:
            raise SystemExit(f"hunk for {fname} matched {count} times")
        path.write_text(text.replace(broken, repaired), encoding="utf-8")


_RESULT = re.compile(r"^(test_\w+) \(.*\) \.\.\. (ok|FAIL|ERROR)$")


def suite_statuses(log_text: str) -> dict[str, str]:
    statuses = {}
    for line in log_text.splitlines():
        m = _RESULT.match(line.strip())
        if m:
            statuses[m.group(1)] = {"ok": "pass", "FAIL": "fail", "ERROR": "error"}[m.group(2)]
    return statuses


def run_suite(repo: Path) -> dict[str, str]:
    env = dict(os.environ, PYTHONPATH=str(repo / "src"), PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"],
                          cwd=repo, env=env, capture_output=True, text=True, timeout=600)
    return suite_statuses(proc.stderr)


def write_zip(repo: Path, target: Path) -> None:
    files = tree_files(repo)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in sorted(files):
            info = zipfile.ZipInfo(rel, date_time=(2026, 3, 31, 18, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, files[rel])


def dump(doc) -> str:
    return json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="gj-repair-"))
    repo = work / "repo"
    shutil.copytree(REPO, repo, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    apply_hunks(repo)

    before = suite_statuses((CI / "failing_tests.log").read_text(encoding="utf-8"))
    after = run_suite(repo)
    if set(after) != set(before) or any(v != "pass" for v in after.values()):
        raise SystemExit(f"visible suite after repair: {after}")

    write_zip(repo, OUT / "patched-repo.zip")

    env = dict(os.environ, PYTHONPATH=str(repo / "src"), PYTHONDONTWRITEBYTECODE="1")
    subprocess.run([sys.executable, "-B", "-m", "gridjournal", str(EXPORT), str(OUT)],
                   env=env, check=True, timeout=600)

    shipped = tree_files(REPO)
    repaired = tree_files(repo)
    changed = sorted(rel for rel, data in repaired.items() if shipped.get(rel) != data)
    (OUT / "repair-report.json").write_text(dump({"package": "gridjournal", "changed_files": changed}),
                                            encoding="utf-8")
    (OUT / "test_fixes.json").write_text(dump({"suite": "tests/test_visible.py", "before": before,
                                               "after": after}), encoding="utf-8")

    core_doc = json.loads((OUT / "module_core.json").read_text(encoding="utf-8"))
    report_doc = json.loads((OUT / "module_report.json").read_text(encoding="utf-8"))
    rollups = report_doc["rollups"]["books"]
    summary = {
        "artifacts": ARTIFACTS,
        "books": len(core_doc["books"]),
        "ops_applied": sum(b["ops_applied"] for b in rollups),
        "ops_lost": sum(b["ops_lost"] for b in rollups),
        "error_cells": sum(report_doc["quality"]["error_cells"].values()),
        "visible_tests_passed": sum(1 for v in after.values() if v == "pass"),
    }
    (OUT / "summary.json").write_text(dump(summary), encoding="utf-8")
    shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
