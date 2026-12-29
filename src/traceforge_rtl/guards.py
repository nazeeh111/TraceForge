"""Infer control predicates for arithmetic sites, including nested masks.

The backward pass only proposes selectors. The independent two-copy check
in certify.py decides whether an edge is unobservable.
"""

from __future__ import annotations

from .common import require
from .graph import extend, param, signed
from .logic import all_of, any_of, bit, bv, extract, resize
from .recode import predict

ON, OFF = ("1",), ("0",)


def invert(expr):
    if expr in (ON, OFF):
        return OFF if expr == ON else ON
    return expr[1] if expr[0] == "!" else ("!", expr)


def join(op, *args):
    absorb, identity = (ON, OFF) if op == "|" else (OFF, ON)
    terms = {}
    for arg in args:
        if arg == absorb:
            return absorb
        if arg == identity:
            continue
        for term in arg[1:] if arg[0] == op else [arg]:
            if invert(term) in terms:
                return absorb
            terms[term] = None
    if len(terms) > 24:
        return ON
    if len(terms) <= 1:
        return next(iter(terms), identity)
    return (op, *terms)


def tree_size(expr):
    if expr[0] in {"1", "0", "b"}:
        return 1
    return 1 + sum(tree_size(t) for t in expr[1:])


def bits(expr):
    if expr[0] == "b":
        yield expr[1]
    elif expr[0] in "!&|":
        for sub in expr[1:]:
            yield from bits(sub)


def to_smt(expr, frame):
    op = expr[0]
    if op == "b":
        return bit(frame.word([expr[1]]))
    if op == "!":
        return f"(not {to_smt(expr[1], frame)})"
    if op in ("&", "|"):
        return (all_of if op == "&" else any_of)(to_smt(x, frame) for x in expr[1:])
    require(op in {"1", "0"}, "invalid selector")
    return "true" if op == "1" else "false"


def controls(g, group):
    care = {b: ON for b in g.outbits}
    result = {}

    def send(b, expr):
        if isinstance(b, int):
            merged = join("|", care.get(b, OFF), expr)
            care[b] = ON if tree_size(merged) > 96 else merged

    def control(b, positive=True):
        if not g.independent([b], group):
            return ON
        value = (b,) if isinstance(b, str) else ("b", b)
        return value if positive else invert(value)

    for name in reversed(g.order):
        c = g.cells[name]
        p = c["connections"]
        op = c["type"]
        at = [care.get(b, OFF) for b in p["Y"]]
        whole = join("|", *at)
        if name in group:
            # Keep a small unconditional residue when a low slice is tapped.
            for k in range(len(at)):
                visible = join("|", *at[k:])
                if visible not in (ON, OFF) and tree_size(visible) <= 32:
                    result[name] = (k, visible)
                    break
        if op in {"$mux", "$pmux"}:
            default = join("&", *(control(b, False) for b in p["S"]))
            for b, demand in zip(p["A"], at):
                send(b, join("&", demand, default))
            for i, s in enumerate(p["S"]):
                send(s, whole)
                for j, demand in enumerate(at):
                    send(p["B"][i * len(at) + j], join("&", demand, control(s)))
        elif op in {"$and", "$or", "$xor", "$xnor"}:
            a, b = [extend(p[k], len(at), signed(c)) for k in "AB"]
            for i, demand in enumerate(at):
                for x, y in ((a[i], b[i]), (b[i], a[i])):
                    mask = control(y, op == "$and") if op in {"$and", "$or"} else ON
                    send(x, join("&", demand, mask))
        elif op in {"$pos", "$not"}:
            for b, demand in zip(extend(p["A"], len(at), param(c, "A_SIGNED")), at):
                send(b, demand)
        else:
            for key, word in p.items():
                if key != "Y":
                    for b in word:
                        send(b, whole)
    return result


def guard(plan, i, x, y, w, frame=None):
    rule = plan["rule"]
    if rule.startswith("share-"):
        return to_smt(plan["selectors"][i], frame)
    if rule == "disjoint-add":
        return f"(= (bvand {x} {y}) {bv(0, w)})"
    if rule == "contained-sub":
        return f"(= (bvand {x} {y}) {y})"
    if rule == "visible-values":
        value = [x, y][plan["operand"]]
        return any_of(f"(= {value} {bv(n, w)})" for n in plan["values"])
    if rule == "affine-product":
        value = [x, y][plan["operand"]]
        return f"(= {value} {predict(value, w, plan['encoding'])})"
    if rule == "narrow-product":
        return all_of(
            f"(= {v} {narrow(v, w, k, sign)})" for v, (k, sign) in zip([x, y], plan["sizes"])
        )
    raise ValueError("unknown rule")


def narrow(value, w, k, sign):
    return resize(extract(value, k - 1, 0), k, w, sign)
