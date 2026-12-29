"""Human names and reproducible primary-input counterexamples for a bad shortcut."""

from __future__ import annotations

from .common import Refuse
from .graph import extend, signed
from .logic import Formula, Frame
from .patch import patch


def typed_operand(g, c, key, depth):
    word = c["connections"][key]
    if all(isinstance(b, str) for b in word):
        kind = "sb" if signed(c) else "b"
        return f"{len(word)}'{kind}" + "".join(reversed(word))
    value = name_word(g, word, depth)
    return f"$signed({value})" if signed(c) else f"$unsigned({value})"


def name_word(g, word, depth=3):
    if all(isinstance(b, str) for b in word):
        return str(int("".join(word[::-1]), 2))
    labels = [
        n for n, v in g.module["netnames"].items() if not v["hide_name"] and v["bits"] == word
    ]
    if labels:
        return min(labels, key=lambda n: (n not in g.ins, len(n), n))
    if depth:
        s = g.source(word[0])
        if s is not None and g.y(s) == word:
            c = g.cells[s]
            p = c["connections"]
            op = c["type"]
            a = name_word(g, p["A"], depth - 1)
            if op in {"$logic_not", "$not"}:
                return ("!(" if op == "$logic_not" else "~(") + a + ")"
            operator = {
                "$eq": "==",
                "$ne": "!=",
                "$lt": "<",
                "$le": "<=",
                "$gt": ">",
                "$ge": ">=",
                "$and": "&",
                "$or": "|",
                "$logic_and": "&&",
                "$logic_or": "||",
                "$xor": "^",
            }.get(op)
            if op in {"$eq", "$ne", "$lt", "$le", "$gt", "$ge"}:
                x, y = [typed_operand(g, c, k, depth - 1) for k in "AB"]
                return f"({x} {operator} {y})"
            if operator:
                return "(" + a + " " + operator + " " + name_word(g, p["B"], depth - 1) + ")"
    for name, p in g.module["ports"].items():
        if word[0] in p["bits"]:
            j = p["bits"].index(word[0])
            if p["bits"][j : j + len(word)] == word:
                step = -1 if p.get("upto") else 1
                a = p.get("offset", 0) + (j if step > 0 else len(p["bits"]) - 1 - j)
                b = a + step * (len(word) - 1)
                return f"{name}[{b}:{a}]" if len(word) > 1 else f"{name}[{a}]"
    return f"net {word[0]} ({len(word)} bits)"


def show_selector(g, expr):
    op = expr[0]
    if op == "b":
        return name_word(g, [expr[1]])
    if op == "!":
        return "!(" + show_selector(g, expr[1]) + ")"
    if op in {"0", "1"}:
        return op
    return "(" + (" " + op + " ").join(show_selector(g, c) for c in expr[1:]) + ")"


def show_gate(g, plan, i):
    s = plan["sites"][i]
    c = g.cells[s]
    w = len(g.y(s))
    t = "s" if signed(c) else "u"
    x, y = [f"{t}{w}({name_word(g, c['connections'][k])})" for k in "AB"]
    rule = plan["rule"]
    if rule.startswith("share-"):
        return show_selector(g, plan["selectors"][i])
    if rule == "disjoint-add":
        return f"({x} & {y}) == 0"
    if rule == "contained-sub":
        return f"({x} & {y}) == {y}"
    if rule == "narrow-product":
        return " and ".join(
            f"{name} fits {'signed' if sign else 'unsigned'} {k} bits"
            for name, (k, sign) in zip((x, y), plan["sizes"])
        )
    v = [x, y][plan["operand"]]
    if rule == "visible-values":
        values = [n - (1 << w) if signed(c) and n >= 1 << (w - 1) else n for n in plan["values"]]
        return f"{v} in " + str(values)
    start, k, sign, m, c0 = plan["encoding"]
    term = f"{'s' if sign else 'u'}{k}({v} >> {start})"
    return f"{v} == {m} * {term}" + (f" {c0:+d}" if c0 else "")


def describe(g, plans):
    return [
        dict(
            **g.describe(s),
            guard=show_gate(g, p, i),
            rule=p["rule"],
            keep_low=p["keep"][i],
            **({"fused_low": True} if p.get("fused_low") else {}),
            overflow="wrap",
            operands_named=[name_word(g, g.cells[s]["connections"][k]) for k in "AB"],
        )
        for p in plans
        for i, s in enumerate(p["sites"])
    ]


def witness(g, plan, tools):
    """Compare true output words, without arbitrary internal cuts."""
    naive = dict(plan, keep=[0] * len(plan["sites"]))
    changed = patch(g, [naive])
    f = Formula(g)
    other = Frame(f, changed, {})
    wrong = f.base.different(other)
    if f.check(tools, [wrong]) != ["sat"]:
        return None
    variables = {"i." + n: v for n, v in f.pi.items()}
    for key, frame in (("a", f.base), ("b", other)):
        for name, p in g.outputs.items():
            variables[key + "." + name] = f.fresh(len(p), frame.outputs[name])
    values = f.model(tools, wrong, variables)
    return dict(
        shortcut=naive,
        inputs={n: values["i." + n] for n in f.pi},
        mismatches={
            n: dict(original=values["a." + n], shortcut=values["b." + n])
            for n in g.outputs
            if values["a." + n] != values["b." + n]
        },
    )


def nearby_constants(g, s):
    """A comparison is a hypothesis, never an assumed input restriction."""
    c = g.cells[s]
    for d in g.cells.values():
        if d["type"] not in {"$eq", "$ne"}:
            continue
        p = d["connections"]
        for key, lit in (("A", "B"), ("B", "A")):
            if not all(isinstance(b, str) for b in p[lit]):
                continue
            for i, field in enumerate("AB"):
                pins = c["connections"][field]
                if p[key][: len(pins)] == pins and any(isinstance(b, int) for b in pins):
                    w = len(g.y(s))
                    val = extend(p[lit][: len(pins)], w, signed(c))
                    yield dict(
                        rule="visible-values",
                        sites=[s],
                        operand=i,
                        values=[int("".join(val[::-1]), 2)],
                        keep=[0],
                    )


def illustrations(g, tools, options, notes):
    # A diagnostic can time out independently. It cannot approve a rewrite.
    guesses = []
    for group in options[:2]:
        guesses.extend(p for p in group if any(p["keep"]))
    for s in g.sites()[:12]:
        if not any(s in p["sites"] for group in options for p in group):
            if g.cells[s]["type"] == "$mul":
                guesses.extend(nearby_constants(g, s))
            else:
                add = g.cells[s]["type"] == "$add"
                guesses.append(
                    dict(rule="disjoint-add" if add else "contained-sub", sites=[s], keep=[0])
                )
    seen = set()
    results = []
    for p in guesses[:5]:
        key = tuple(p["sites"])
        if key in seen:
            continue
        seen.add(key)
        try:
            example = witness(g, p, tools)
            if example:
                results.append(example)
        except Refuse as exc:
            notes.append(dict(sites=list(key), reason=f"diagnostic unavailable. {exc}"))
    return results
