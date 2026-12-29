"""An explicit QF_BV encoding of RTLIL, independent of the Yosys SAT importer.

Each cut is *one word at the producer*, shared by all of its fanouts. Other
members of a sharing candidate can take arbitrary but equal values in both
worlds. This includes combinations the unmodified module never generates.
"""

from __future__ import annotations

import re

from .common import require
from .graph import BINARY, MUX, param, signed


def bv(n, w):
    return f"(_ bv{n % (1 << w)} {w})"


def extract(x, high, low):
    return f"((_ extract {high} {low}) {x})"


def concat(parts):
    if len(parts) == 1:
        return parts[0]
    pivot = len(parts) // 2
    return f"(concat {concat(parts[:pivot])} {concat(parts[pivot:])})"


def resize(x, old, new, sign=False):
    if new < old:
        return extract(x, new - 1, 0)
    if new > old:
        return f"((_ {'sign' if sign else 'zero'}_extend {new - old}) {x})"
    return x


def any_of(exprs):
    return "(or false " + " ".join(exprs) + ")"


def all_of(exprs):
    return "(and true " + " ".join(exprs) + ")"


def neq(a, b):
    return f"(distinct {a} {b})"


def ite(test, a, b):
    return f"(ite {test} {a} {b})"


def boolean(test, w):
    return ite(test, bv(1, w), bv(0, w))


def bit(x):
    return f"(= {x} #b1)"


def same_low(a, b, k):
    if not k:
        return "true"
    return f"(= {extract(a, k - 1, 0)} {extract(b, k - 1, 0)})"


def evaluate(cell, word, onehot, default_hits):
    p = cell["connections"]
    op = cell["type"][1:]
    if op == "pmux" and "x" in p["A"]:
        # This totalization exists only inside the SMT expression, and is
        # sound only if no such branch can fire. All copies record a check,
        # even ones with independent cuts. No select is assumed nonzero.
        default_hits.append(f"(= {word(p['S'])} {bv(0, len(p['S']))})")
        a = word(["0" if b == "x" else b for b in p["A"]])
    else:
        a = word(p["A"])
    aw, w = len(p["A"]), len(p["Y"])
    if cell["type"] in MUX:
        result = a
        if op == "pmux":
            s = word(p["S"])
            sw = len(p["S"])
            onehot.append(f"(= (bvand {s} (bvsub {s} {bv(1, sw)})) {bv(0, sw)})")
        for i, b in enumerate(p["S"]):
            result = ite(bit(word([b])), word(p["B"][w * i : w * (i + 1)]), result)
        return result
    if cell["type"] in BINARY:
        b = word(p["B"])
        bw = len(p["B"])
        if op.startswith("logic_"):
            return boolean(f"({op[6:]} {neq(a, bv(0, aw))} {neq(b, bv(0, bw))})", w)
        if op in {"shl", "shr", "sshl", "sshr"}:
            sign = param(cell, "A_SIGNED")
            size = max(w, aw, bw)
            shift = "bvshl" if op.endswith("l") else "bvashr" if op == "sshr" and sign else "bvlshr"
            data = resize(a, aw, max(aw, w), sign)
            data = resize(data, max(aw, w), size, shift == "bvashr")
            return resize(f"({shift} {data} {resize(b, bw, size)})", size, w)
        compare = op in {"eq", "ne", "lt", "le", "gt", "ge"}
        size = max(aw, bw) if compare else w
        a, b = resize(a, aw, size, signed(cell)), resize(b, bw, size, signed(cell))
        if compare:
            pred = {"eq": "=", "ne": "distinct"}.get(op, ("bvs" if signed(cell) else "bvu") + op)
            return boolean(f"({pred} {a} {b})", w)
        if op == "xnor":
            return f"(bvnot (bvxor {a} {b}))"
        return f"(bv{op} {a} {b})"
    if op in {"reduce_xor", "reduce_xnor"}:
        parity = extract(a, 0, 0)
        for i in range(1, aw):
            parity = f"(bvxor {parity} {extract(a, i, i)})"
        return resize(parity if op == "reduce_xor" else f"(bvnot {parity})", 1, w)
    if op == "reduce_and":
        return boolean(f"(= {a} {bv(-1, aw)})", w)
    if op in {"reduce_or", "reduce_bool"}:
        return boolean(neq(a, bv(0, aw)), w)
    if op == "logic_not":
        return boolean(f"(= {a} {bv(0, aw)})", w)
    require(op in {"not", "neg", "pos"}, "missing semantics")
    arg = resize(a, aw, w, param(cell, "A_SIGNED"))
    return arg if op == "pos" else f"(bv{op} {arg})"


class Frame:
    def __init__(self, formula, graph, cuts):
        self.bits = {}
        for name, pins in graph.ins.items():
            self.bind(pins, formula.pi[name])
        for site in graph.order:
            pins = graph.y(site)
            if site in cuts:
                symbol = cuts[site]
            else:
                rhs = evaluate(graph.cells[site], self.word, formula.onehot, formula.default_hits)
                symbol = formula.fresh(len(pins), rhs)
            self.bind(pins, symbol)
        self.outputs = {key: self.word(pins) for key, pins in graph.outputs.items()}

    def bind(self, pins, name):
        for i, b in enumerate(pins):
            self.bits[b] = (name, i, len(pins))

    def word(self, pins):
        # RTLIL lists least significant bits first. Coalesce uninterrupted slices.
        chunks = []
        i = 0
        while i < len(pins):
            j = i + 1
            if isinstance(pins[i], str):
                while j < len(pins) and isinstance(pins[j], str):
                    j += 1
                chunks.append("#b" + "".join(reversed(pins[i:j])))
            else:
                name, lo, w = self.bits[pins[i]]
                while j < len(pins) and self.bits.get(pins[j]) == (name, lo + j - i, w):
                    j += 1
                chunks.append(name if j - i == w else extract(name, lo + j - i - 1, lo))
            i = j
        return concat(chunks[::-1])

    def different(self, other):
        return any_of(neq(x, other.outputs[k]) for k, x in self.outputs.items())


class Formula:
    def __init__(self, graph):
        self.lines = ["(set-logic QF_BV)", "(set-option :produce-models true)"]
        self.onehot = []
        self.default_hits = []
        self.pi = {key: self.fresh(len(pins)) for key, pins in graph.ins.items()}
        self.base = Frame(self, graph, {})

    def fresh(self, w, rhs=None):
        name = f"v{len(self.lines)}"
        kind = f"(_ BitVec {w})"
        self.lines.append(
            f"(declare-const {name} {kind})"
            if rhs is None
            else f"(define-fun {name} () {kind} {rhs})"
        )
        return name

    def script(self, predicates, values=()):
        lines = list(self.lines)
        for condition in predicates:
            lines.extend(["(push 1)", f"(assert {condition})", "(check-sat)"])
            if values:
                lines.append("(get-value (" + " ".join(values) + "))")
            lines.append("(pop 1)")
        return "\n".join(lines + ["(exit)", ""])

    def check(self, tools, predicates, both=False):
        script = self.script(predicates)
        return solve(tools, script, len(predicates), both)

    def model(self, tools, predicate, names):
        script = self.script([predicate], names.values())
        answer = tools.call(["z3", "-in", "-smt2"], stdin=script, limit=45)
        found = dict(re.findall(r"\((v[0-9]+)\s+#([xb][0-9a-fA-F]+)\)", answer))
        require(
            answer.startswith("sat\n") and set(found) == set(names.values()), "incomplete SMT model"
        )
        return {k: int("0" + found[v], 0) for k, v in names.items()}


class Cut:
    def __init__(self, f, graph, site, group=()):
        self.site = site
        self.f = f
        w = self.width = len(graph.y(site))
        self.a, self.b = f.fresh(w), f.fresh(w)
        shared = {s: f.fresh(len(graph.y(s))) for s in group if s != site}
        self.left = Frame(f, graph, {**shared, site: self.a})
        self.right = Frame(f, graph, {**shared, site: self.b})
        self.diff = self.left.different(self.right)

    def visible(self, k=0):
        return all_of([same_low(self.a, self.b, k), self.diff])

    def toggle(self, i):
        return all_of([f"(= (bvxor {self.a} {self.b}) {bv(1 << i, self.width)})", self.diff])


def solve(tools, script, n, both=False):
    require(len(script) <= 16_000_000 and n > 0, "SMT budget")
    solvers = [["z3", "-in", "-smt2"]]
    if both:
        solvers.append(["cvc5", "--lang", "smt2", "--incremental"])
    previous = None
    for argv in solvers:
        statuses = tools.call(argv, stdin=script, limit=120 if both else 45).split()
        require(len(statuses) == n and set(statuses) <= {"sat", "unsat"}, "uncertain SMT answer")
        require(previous is None or statuses == previous, "SMT solvers disagree")
        previous = statuses
    return previous
