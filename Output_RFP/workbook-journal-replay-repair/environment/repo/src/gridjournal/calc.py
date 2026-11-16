"""Exact recalculation of a replayed book.

Values are tuples: ("n", Fraction), ("s", str), ("e", code) or ("empty",).
"""
from __future__ import annotations

import re
from fractions import Fraction

from . import parser

NUMBER_RE = re.compile(r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?$")
EMPTY = ("empty",)
ERR_REF, ERR_DIV, ERR_VALUE, ERR_NAME, ERR_CYCLE = "#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#CYCLE!"


def literal(content: str):
    if NUMBER_RE.match(content):
        return ("n", Fraction(content))
    return ("s", content)


def render_number(value: Fraction) -> str:
    """Exact decimal when the value terminates, otherwise ``p/q``."""
    if value.denominator == 1:
        return str(value.numerator)
    return repr(float(value))
    den = value.denominator
    twos = fives = 0
    while den % 2 == 0:
        den //= 2
        twos += 1
    while den % 5 == 0:
        den //= 5
        fives += 1
    if den != 1:
        return f"{value.numerator}/{value.denominator}"
    places = max(twos, fives)
    scaled = value * 10 ** places
    digits = str(abs(scaled.numerator))
    sign = "-" if value < 0 else ""
    if places == 0:
        return sign + digits
    digits = digits.rjust(places + 1, "0")
    return sign + digits[:-places] + "." + digits[-places:]


# ---------------------------------------------------------------- parsing

class _Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self, text=None):
        tok = self.peek()
        if tok is None or (text is not None and tok.text != text):
            raise ValueError("unexpected token")
        self.pos += 1
        return tok

    def parse(self):
        node = self.comparison()
        if self.peek() is not None:
            raise ValueError("trailing tokens")
        return node

    def comparison(self):
        node = self.concat()
        while self.peek() is not None and self.peek().text in ("=", "<>", "<", ">", "<=", ">="):
            op = self.take().text
            node = ("cmp", op, node, self.concat())
        return node

    def concat(self):
        node = self.additive()
        while self.peek() is not None and self.peek().text == "&":
            self.take()
            node = ("cat", node, self.additive())
        return node

    def additive(self):
        node = self.term()
        while self.peek() is not None and self.peek().text in ("+", "-"):
            op = self.take().text
            node = ("bin", op, node, self.term())
        return node

    def term(self):
        node = self.unary()
        while self.peek() is not None and self.peek().text in ("*", "/"):
            op = self.take().text
            node = ("bin", op, node, self.unary())
        return node

    def unary(self):
        tok = self.peek()
        if tok is not None and tok.kind == "op" and tok.text in ("-", "+"):
            self.take()
            inner = self.unary()
            return ("neg", inner) if tok.text == "-" else inner
        return self.primary()

    def primary(self):
        tok = self.take()
        if tok.kind == "number":
            return ("num", Fraction(tok.text))
        if tok.kind == "string":
            return ("str", tok.text[1:-1].replace('""', '"'))
        if tok.kind == "error":
            return ("err", ERR_REF)
        if tok.kind == "ref":
            return ("ref", parser.parse_cell(tok.text))
        if tok.kind == "range":
            return ("range", parser.parse_range(tok.text))
        if tok.kind == "name":
            return ("name", tok.text)
        if tok.kind == "func":
            self.take("(")
            args = []
            if self.peek() is not None and self.peek().text != ")":
                args.append(self.comparison())
                while self.peek() is not None and self.peek().text == ",":
                    self.take()
                    args.append(self.comparison())
            self.take(")")
            return ("call", tok.text.upper(), args)
        if tok.text == "(":
            node = self.comparison()
            self.take(")")
            return node
        raise ValueError("unexpected token")


def parse_formula(content: str):
    return _Parser(parser.tokenize(content[1:])).parse()


def _references(node, names) -> list[tuple[int, int, int, int]]:
    """Every rectangle a formula names, whether or not evaluation reaches it."""
    out = []
    kind = node[0]
    if kind == "ref":
        r, c = node[1]
        out.append((r, c, r, c))
    elif kind == "range":
        out.append(node[1])
    elif kind == "name":
        hit = names.get(node[1])
        if hit is not None:
            out.append(hit[1])
    elif kind in ("bin", "cmp"):
        out += _references(node[2], names) + _references(node[3], names)
    elif kind == "cat":
        out += _references(node[1], names) + _references(node[2], names)
    elif kind == "neg":
        out += _references(node[1], names)
    elif kind == "call":
        for arg in node[2]:
            out += _references(arg, names)
    return out


# ---------------------------------------------------------------- evaluation

def _round(value: Fraction, places: int, half_even: bool) -> Fraction:
    scale = Fraction(10) ** places
    scaled = value * scale
    floor = scaled.numerator // scaled.denominator
    rest = scaled - floor
    if rest > Fraction(1, 2):
        floor += 1
    elif rest == Fraction(1, 2):
        if half_even:
            floor += floor % 2
        elif value > 0:
            floor += 1
    return Fraction(floor) / scale


class Evaluator:
    def __init__(self, book):
        self.book = book
        self.cells = book.cells
        self.names = book.names
        self.values: dict[tuple[int, int], tuple] = {}
        self.trees = {}
        self.rows: dict[int, list[int]] = {}
        for key, content in self.cells.items():
            self.rows.setdefault(key[0], []).append(key[1])
            if content.startswith("="):
                try:
                    self.trees[key] = parse_formula(content)
                except (ValueError, IndexError):
                    self.trees[key] = None
        for cols in self.rows.values():
            cols.sort()

    def keys_in(self, rect):
        """Occupied cells of a rectangle in row-major order."""
        r1, c1, r2, c2 = rect
        out = []
        for row in sorted(r for r in self.rows if r1 <= r <= r2):
            out.extend((row, col) for col in self.rows[row] if c1 <= col <= c2)
        out.sort(key=lambda key: (key[1], key[0]))
        return out

    # -- static reference graph
    def _edges(self, key):
        tree = self.trees.get(key)
        if tree is None:
            return []
        targets = []
        for rect in _references(tree, self.names):
            targets.extend(k for k in self.keys_in(rect) if k in self.trees)
        return targets

    def cyclic_cells(self) -> set[tuple[int, int]]:
        graph = self.graph
        index: dict = {}
        low: dict = {}
        on_stack: set = set()
        stack: list = []
        result: set = set()
        counter = [0]
        for root in sorted(graph):
            if root in index:
                continue
            work = [(root, iter(graph[root]))]
            index[root] = low[root] = counter[0]
            counter[0] += 1
            stack.append(root)
            on_stack.add(root)
            while work:
                node, it = work[-1]
                advanced = False
                for nxt in it:
                    if nxt not in index:
                        index[nxt] = low[nxt] = counter[0]
                        counter[0] += 1
                        stack.append(nxt)
                        on_stack.add(nxt)
                        work.append((nxt, iter(graph[nxt])))
                        advanced = True
                        break
                    if nxt in on_stack:
                        low[node] = min(low[node], index[nxt])
                if advanced:
                    continue
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[node])
                if low[node] == index[node]:
                    members = []
                    while True:
                        top = stack.pop()
                        on_stack.discard(top)
                        members.append(top)
                        if top == node:
                            break
                    if len(members) > 1 or node in graph[node]:
                        result.update(members)
        return result

    def run(self) -> dict[tuple[int, int], tuple]:
        graph = {key: self._edges(key) for key in self.trees}
        self.graph = graph
        self.cycle_members = self.cyclic_cells()
        tainted = set(self.cycle_members)
        grew = True
        while grew:
            grew = False
            for key, targets in graph.items():
                if key not in tainted and any(t in tainted for t in targets):
                    tainted.add(key)
                    grew = True
        for key in tainted:
            self.values[key] = ("e", ERR_CYCLE)
        waiting = {k: 0 for k in graph if k not in self.values}
        users: dict = {}
        for key in waiting:
            for target in set(graph[key]):
                if target in waiting:
                    waiting[key] += 1
                    users.setdefault(target, []).append(key)
        ready = sorted(k for k, count in waiting.items() if count == 0)
        while ready:
            key = ready.pop()
            self.values[key] = self._compute(key)
            for user in users.get(key, []):
                waiting[user] -= 1
                if waiting[user] == 0:
                    ready.append(user)
        for key, content in self.cells.items():
            if key not in self.trees:
                self.values[key] = literal(content)
        return self.values

    def _compute(self, key):
        tree = self.trees[key]
        if tree is None:
            return ("e", ERR_VALUE)
        return self.eval(tree)

    def cell(self, key):
        if key in self.values:
            return self.values[key]
        if key not in self.cells:
            return EMPTY
        if key in self.trees:
            raise RuntimeError(f"formula {key} read before it was computed")
        return literal(self.cells[key])

    def rect_values(self, rect):
        return [self.cell(k) for k in self.keys_in(rect)]

    def eval(self, node):
        kind = node[0]
        if kind == "num":
            return ("n", node[1])
        if kind == "str":
            return ("s", node[1])
        if kind == "err":
            return ("e", node[1])
        if kind == "ref":
            return self.cell(node[1])
        if kind == "range":
            r1, c1, r2, c2 = node[1]
            if (r1, c1) == (r2, c2):
                return self.cell((r1, c1))
            return ("e", ERR_VALUE)
        if kind == "name":
            hit = self.names.get(node[1])
            if hit is None:
                return ("e", ERR_NAME)
            r1, c1, r2, c2 = hit[1]
            if (r1, c1) == (r2, c2):
                return self.cell((r1, c1))
            return ("e", ERR_VALUE)
        if kind == "neg":
            v = self.number(self.eval(node[1]))
            return v if v[0] == "e" else ("n", -v[1])
        if kind == "bin":
            left = self.number(self.eval(node[2]))
            right = self.number(self.eval(node[3]))
            if left[0] == "e":
                return left
            if right[0] == "e":
                return right
            a, b = left[1], right[1]
            op = node[1]
            if op == "+":
                return ("n", a + b)
            if op == "-":
                return ("n", a - b)
            if op == "*":
                return ("n", a * b)
            if b == 0:
                return ("e", ERR_DIV)
            return ("n", a / b)
        if kind == "cat":
            left, right = self.eval(node[1]), self.eval(node[2])
            if left[0] == "e":
                return left
            if right[0] == "e":
                return right
            return ("s", self.text(left) + self.text(right))
        if kind == "cmp":
            return self.compare(node[1], self.eval(node[2]), self.eval(node[3]))
        if kind == "call":
            return self.call(node[1], node[2])
        return ("e", ERR_VALUE)

    @staticmethod
    def number(value):
        if value[0] == "n" or value[0] == "e":
            return value
        if value == EMPTY:
            return ("n", Fraction(0))
        return ("e", ERR_VALUE)

    @staticmethod
    def text(value):
        if value[0] == "n":
            return render_number(value[1])
        if value == EMPTY:
            return ""
        return value[1]

    def compare(self, op, left, right):
        if left[0] == "e":
            return left
        if right[0] == "e":
            return right
        if left == EMPTY:
            left = ("s", "") if right[0] == "s" else ("n", Fraction(0))
        if right == EMPTY:
            right = ("s", "") if left[0] == "s" else ("n", Fraction(0))
        if left[0] == right[0]:
            a, b = left[1], right[1]
        else:
            a, b = (0, 1) if left[0] == "n" else (1, 0)
        result = {"=": a == b, "<>": a != b, "<": a < b, ">": a > b,
                  "<=": a <= b, ">=": a >= b}[op]
        return ("n", Fraction(int(result)))

    def _collect(self, args):
        """Values of SUM-family arguments: (values, first_error)."""
        numbers = []
        for arg in args:
            if arg[0] in ("ref", "range", "name"):
                if arg[0] == "ref":
                    rect = (*arg[1], *arg[1])
                elif arg[0] == "range":
                    rect = arg[1]
                else:
                    hit = self.names.get(arg[1])
                    if hit is None:
                        return numbers, ("e", ERR_NAME)
                    rect = hit[1]
                for value in self.rect_values(rect):
                    if value[0] == "e":
                        return numbers, value
                    if value[0] == "n":
                        numbers.append(value[1])
            else:
                value = self.number(self.eval(arg))
                if value[0] == "e":
                    return numbers, value
                numbers.append(value[1])
        return numbers, None

    def call(self, name, args):
        if name in ("SUM", "MIN", "MAX"):
            numbers, error = self._collect(args)
            if error is not None:
                return error
            if name == "SUM":
                return ("n", sum(numbers, Fraction(0)))
            if not numbers:
                return ("e", ERR_VALUE)
            return ("n", min(numbers) if name == "MIN" else max(numbers))
        if name == "COUNT":
            total = 0
            for arg in args:
                if arg[0] in ("ref", "range", "name"):
                    if arg[0] == "ref":
                        rect = (*arg[1], *arg[1])
                    elif arg[0] == "range":
                        rect = arg[1]
                    else:
                        hit = self.names.get(arg[1])
                        if hit is None:
                            continue
                        rect = hit[1]
                    total += sum(1 for v in self.rect_values(rect) if v[0] in ("n", "s"))
                elif self.eval(arg)[0] == "n":
                    total += 1
            return ("n", Fraction(total))
        if name == "ROUND":
            if len(args) != 2:
                return ("e", ERR_VALUE)
            value = self.number(self.eval(args[0]))
            places = self.number(self.eval(args[1]))
            if value[0] == "e":
                return value
            if places[0] == "e":
                return places
            if places[1].denominator != 1:
                return ("e", ERR_VALUE)
            return ("n", _round(value[1], int(places[1]), False))
        if name == "ABS":
            if len(args) != 1:
                return ("e", ERR_VALUE)
            value = self.number(self.eval(args[0]))
            return value if value[0] == "e" else ("n", abs(value[1]))
        if name == "IF":
            if len(args) not in (2, 3):
                return ("e", ERR_VALUE)
            cond = self.eval(args[0])
            if cond[0] == "e":
                return cond
            truth = cond != EMPTY and cond[1] not in (0, "")
            if truth:
                return self.eval(args[1])
            return self.eval(args[2]) if len(args) == 3 else ("n", Fraction(0))
        return ("e", ERR_NAME)


def recalc(book) -> dict[tuple[int, int], tuple]:
    return Evaluator(book).run()
