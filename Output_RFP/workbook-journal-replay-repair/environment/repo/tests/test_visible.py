"""Visible suite for gridjournal.  Run from the repository root:

    PYTHONPATH=src python3 -m unittest discover -s tests -v
"""
import unittest
from fractions import Fraction
from pathlib import Path

from gridjournal import build, calc, core, parser
from gridjournal.core import Applied, Book
from gridjournal.parser import INS_ROWS, DEL_ROWS, SET, Op

MINI = Path(__file__).resolve().parent / "fixtures" / "mini"


def evaluate(cells, compat=3, names=None):
    book = Book("BK-T", "t", compat, {parser.parse_cell(k): v for k, v in cells.items()})
    for name, ref in (names or {}).items():
        book.names[name.casefold()] = (name, parser.parse_range(ref))
    values = calc.recalc(book)
    return {parser.cell_name(*k): v for k, v in values.items()}


class TokenizerTests(unittest.TestCase):
    def test_tokenize_plain_refs_and_ranges(self):
        kinds = [t.kind for t in parser.tokenize("SUM(B2:B9)+C3*2")]
        self.assertEqual(kinds, ["func", "op", "range", "op", "op", "ref", "op", "number"])

    def test_tokenize_row_marker(self):
        kinds = [t.kind for t in parser.tokenize("A$1+$B$2-C$3:D$4")]
        self.assertEqual(kinds, ["ref", "op", "ref", "op", "range"])


class RewriteTests(unittest.TestCase):
    def test_insert_rows_moves_refs_below(self):
        self.assertEqual(core.rewrite_formula("=SUM(B2:B5)+B9", INS_ROWS, 3, 2), "=SUM(B2:B7)+B11")

    def test_deleted_single_ref_becomes_ref_error(self):
        self.assertEqual(core.rewrite_formula("=B4*2+B6", DEL_ROWS, 4, 1), "=#REF!*2+B5")


class EvaluationTests(unittest.TestCase):
    def test_sum_and_if(self):
        values = evaluate({"B2": "4", "B3": "6.5", "B4": "=SUM(B2:B3)", "B5": '=IF(B4>20,"big","small")'})
        self.assertEqual(values["B4"], ("n", Fraction(21, 2)))
        self.assertEqual(values["B5"], ("s", "small"))

    def test_division_by_zero(self):
        values = evaluate({"B2": "4", "B3": "=B2/C2"})
        self.assertEqual(values["B3"], ("e", "#DIV/0!"))

    def test_count_counts_numbers_only(self):
        values = evaluate({"B2": "5", "B3": "n/a", "B4": "2", "B6": "=COUNT(B2:B5)"})
        self.assertEqual(values["B6"], ("n", Fraction(2)))

    def test_round_half_away_from_zero(self):
        values = evaluate({"B2": "2.345", "B3": "=ROUND(B2,2)", "B4": "=ROUND(-B2,2)"})
        self.assertEqual(values["B3"], ("n", Fraction(47, 20)))
        self.assertEqual(values["B4"], ("n", Fraction(-47, 20)))

    def test_render_numbers(self):
        self.assertEqual(calc.render_number(Fraction(5, 2)), "2.5")
        self.assertEqual(calc.render_number(Fraction(12)), "12")
        self.assertEqual(calc.render_number(Fraction(-1, 3)), "-1/3")
        self.assertEqual(calc.render_number(Fraction(1, 8)), "0.125")


class ReplayTests(unittest.TestCase):
    def test_concurrent_insert_moves_target(self):
        mine = Applied(5, Op("op-x", "w-1", "BK-T", 2, SET, "web"), None, row=5, col=2, content="9")
        other = Applied(4, Op("op-y", "w-2", "BK-T", 2, INS_ROWS, "web"), None, at=3, n=2)
        core.transform(mine, other)
        self.assertEqual((mine.row, mine.col), (7, 2))

    def test_web_feed_parses(self):
        ops = parser.read_web(MINI)
        self.assertEqual([o.kind for o in ops], ["set", "ins_rows", "set", "set"])
        self.assertEqual((ops[0].row, ops[0].col), (4, 2))

    def test_mini_export_documents(self):
        parser_doc, core_doc, report_doc = build(MINI)
        self.assertEqual([b["book"] for b in core_doc["books"]], ["BK-100A", "BK-200B"])
        self.assertEqual(report_doc["quality"]["after_as_of"], 1)
        first = {c["cell"]: c for c in core_doc["books"][0]["cells"]}
        self.assertEqual(first["B6"]["content"], "=SUM(B2:B4)")
        self.assertEqual(first["B6"]["value"], "120.5")


if __name__ == "__main__":
    unittest.main()
