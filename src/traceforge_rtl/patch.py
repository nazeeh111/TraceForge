"""Materialize a proposed rewrite using standard RTLIL cells and exact bit IDs."""

from __future__ import annotations

from copy import deepcopy

from .common import require
from .graph import Graph, constant, extend


class Builder:
    def __init__(self, g):
        self.before = g
        self.data = deepcopy(g.design)
        self.module = self.data["modules"][g.top]
        self.cells = self.module["cells"]
        nets = [b for n in self.module["netnames"].values() for b in n["bits"] if type(b) is int]
        self.next_id = 1 + max([*g.driver, *nets])
        self.next_name = 0
        self.cache = {}

    def binary(self, op, a, b=None, *, width=None, select=None, target=None, sign=False):
        out = len(a) if width is None else width
        pins = {"A": a}
        if b is not None:
            pins["B"] = b
        if select is not None:
            pins["S"] = select
            params = dict(WIDTH=out)
        else:
            params = dict(Y_WIDTH=out)
            for key, value in pins.items():
                params[key + "_WIDTH"] = len(value)
                params[key + "_SIGNED"] = int(sign)
        internal = target is None
        if internal:
            target = list(range(self.next_id, self.next_id + out))
            self.next_id += out
        require(len(target) == out, "mistyped edit")
        pins["Y"] = target
        self.next_name += 1
        name = "$traceforge$" + str(self.next_name)
        require(name not in self.cells, "cell name conflict")
        if internal:
            bus = name + "_Y"
            require(bus not in self.module["netnames"], "wire name conflict")
            self.module["netnames"][bus] = dict(hide_name=1, bits=target, attributes={})
        self.cells[name] = dict(
            hide_name=1,
            type="$" + op,
            attributes={},
            parameters={k: format(v, "032b") for k, v in params.items()},
            port_directions={k: "output" if k == "Y" else "input" for k in pins},
            connections=pins,
        )
        return target

    def predicate(self, expr):
        op = expr[0]
        if op == "b":
            return [expr[1]]
        if op in ("1", "0"):
            return [op]
        key = repr(expr)
        if key not in self.cache:
            x = self.predicate(expr[1])
            if op == "!":
                x = self.binary("not", x)
            else:
                require(op in ("&", "|"), "unknown predicate")
                for other in expr[2:]:
                    x = self.binary("and" if op == "&" else "or", x, self.predicate(other))
            self.cache[key] = x
        return self.cache[key]

    def mux(self, s, a, b):
        return a if a == b else self.binary("mux", a, b, select=s)

    def select(self, conditions, values):
        value = values[0]
        for s, x in zip(conditions[1:], values[1:]):
            value = self.mux(s, value, x)
        return value

    def scale(self, a, n):
        w = len(a)
        if n == 0:
            return constant(0, w)
        if n.bit_count() == 1:
            k = n.bit_length() - 1
            return (["0"] * k + a)[:w]
        if n == (1 << w) - 1:
            return self.binary("neg", a)
        if n > 1 << (w - 1):
            return self.binary("neg", self.scale(a, (1 << w) - n))
        return self.binary("mul", a, constant(n, w))

    def product(self, plan, x, y):
        if plan["rule"] == "visible-values":
            k, z = (x, y) if plan["operand"] == 0 else (y, x)
            values = plan["values"]
            result = self.scale(z, values[0])
            for n in values[1:]:
                s = self.binary("eq", k, constant(n, len(k)), width=1)
                result = self.mux(s, result, self.scale(z, n))
            return result
        if plan["rule"] == "affine-product":
            key, other = (x, y) if plan["operand"] == 0 else (y, x)
            start, k, sign, m, c = plan["encoding"]
            w = len(key)
            core = self.binary("mul", other, key[start : start + k], width=w, sign=sign)
            scaled = self.scale(core, m % (1 << w))
            return self.binary("add", scaled, self.scale(other, c % (1 << w))) if c else scaled
        sizes = plan["sizes"]
        sign = any(t[1] for t in sizes)
        a, b = [
            extend(v[:k], k + int(sign and not signed), signed)
            for v, (k, signed) in zip([x, y], sizes)
        ]
        return self.binary("mul", a, b, width=len(x), sign=sign)

    def share(self, plan):
        g = self.before
        group = plan["sites"]
        w = max(len(g.y(s)) for s in group)
        ops = [g.cells[s]["type"] for s in group]
        conds = [self.predicate(expr) for expr in plan["selectors"]]
        pairs = [[extend(v, w) for v in g.operands(s)] for s in group]
        # Orient reversed subtracts so the two data buses need no selector.
        # Negate only the selected subtrahend with one's complement plus cin.
        x, y = pairs[0]
        left, right, flip_a, flip_b = [], [], [], []
        for (a, b), op in zip(pairs, ops):
            swap = int(a == y) + int(b == x) > int(a == x) + int(b == y)
            left.append(b if swap else a)
            right.append(a if swap else b)
            flip_a.append([str(int(swap and op == "$sub"))])
            flip_b.append([str(int(not swap and op == "$sub"))])
        a, b = self.select(conds, left), self.select(conds, right)
        if all(op == "$mul" for op in ops):
            return self.binary("mul", a, b)
        require(all(op in {"$add", "$sub"} for op in ops), "incompatible group")
        if all(op == "$sub" for op in ops) and all(v == ["0"] for v in flip_a):
            return self.binary("sub", a, b)
        ca, cb = self.select(conds, flip_a), self.select(conds, flip_b)
        if ca != ["0"]:
            a = self.binary("xor", a, ca * w)
        if cb != ["0"]:
            b = self.binary("xor", b, cb * w)
        c = self.binary("add", a, b)
        if ca == cb == ["0"]:
            return c
        cin = cb if ca == ["0"] else ca if cb == ["0"] else self.binary("or", ca, cb)
        return self.binary("add", c, cin)

    def apply(self, plan):
        rule = plan["rule"]
        g = self.before
        group = plan["sites"]
        if rule.startswith("share-"):
            new = self.share(plan)
        else:
            require(len(group) == 1, "invalid local edit")
            x, y = g.operands(group[0])
            if rule in ("disjoint-add", "contained-sub"):
                new = self.binary("or" if rule == "disjoint-add" else "xor", x, y)
            else:
                new = self.product(plan, x, y)
        for s, k in zip(group, plan["keep"], strict=True):
            old = self.cells.pop(s)
            w = len(g.y(s))
            require(0 <= k < w <= len(new), "invalid residual")
            low = []
            # If the new word itself computes an exact residue, one producer
            # suffices. The verifier still checks the entire original prefix.
            if plan.get("fused_low"):
                k = 0
            if k:
                x, y = g.operands(s)
                low = self.binary(old["type"][1:], x[:k], y[:k])
            # Keep every user's bit identity, including hidden taps and aliases.
            self.binary("pos", low + new[k:w], target=g.y(s))


def patch(graph, plans):
    b = Builder(graph)
    for plan in plans:
        b.apply(plan)
    return Graph(b.data, graph.top)
