"""Regenerate rule and site obligations. A proposal cannot provide its own proof."""

from __future__ import annotations

from itertools import combinations

from .common import Refuse, require
from .guards import bits, guard, narrow
from .logic import Cut, Formula, Frame, all_of, any_of, bv, extract, ite, neq, resize, same_low
from .patch import patch
from .recode import predict


def law(f, plan, i, op, w):
    """An input-independent word theorem, specialized at the actual width."""
    x, y = f.fresh(w), f.fresh(w)
    original = f"(bv{op[1:]} {x} {y})"
    rule = plan["rule"]
    if rule.startswith("share-"):
        require(rule == ("share-product" if op == "$mul" else "share-sum"), "bad share type")
        if op == "$sub":
            cheap = f"(bvadd (bvadd {x} (bvnot {y})) {bv(1, w)})"
            reversed_order = f"(bvadd (bvadd (bvnot {y}) {x}) {bv(1, w)})"
            return any_of([neq(original, c) for c in (cheap, reversed_order)])
        return neq(original, f"(bv{op[1:]} {y} {x})")
    active = guard(plan, i, x, y, w)
    if rule == "disjoint-add":
        require(op == "$add", "wrong learned rule")
        cheap = f"(bvor {x} {y})"
    elif rule == "contained-sub":
        require(op == "$sub", "wrong subtraction rule")
        cheap = f"(bvxor {x} {y})"
    elif rule == "visible-values":
        values = plan["values"]
        require(
            op == "$mul"
            and 1 <= len(values) <= 4
            and sorted(set(values)) == values
            and all(type(n) is int and 0 <= n < 1 << w for n in values),
            "invalid coefficient set",
        )
        key, other = (x, y) if plan["operand"] == 0 else (y, x)
        cheap = f"(bvmul {other} {bv(values[0], w)})"
        for n in values[1:]:
            cheap = ite(f"(= {key} {bv(n, w)})", f"(bvmul {other} {bv(n, w)})", cheap)
    elif rule == "affine-product":
        start, k, sign, m, c = plan["encoding"]
        require(
            op == "$mul"
            and type(sign) is bool
            and 1 <= k < w
            and 0 <= start <= w - k
            and all(type(v) is int and abs(v) < 1 << w for v in (m, c)),
            "invalid encoding",
        )
        # Parameterize every admitted coefficient by a free word. Prove
        # distributivity at this width. The site proof must still show that
        # the inferred projection, including offset and sign, actually holds.
        encoded = predict(x, w, plan["encoding"])
        base = resize(extract(x, start + k - 1, start), k, w, sign)
        expanded = f"(bvadd (bvmul {bv(m, w)} (bvmul {y} {base})) (bvmul {y} {bv(c, w)}))"
        return neq(f"(bvmul {y} {encoded})", expanded)
    elif rule == "narrow-product":
        require(
            op == "$mul"
            and len(plan["sizes"]) == 2
            and all(
                type(k) is int and 1 <= k <= w and type(sign) is bool for k, sign in plan["sizes"]
            ),
            "invalid operand narrowing",
        )
        a, b = [narrow(v, w, k, sign) for v, (k, sign) in zip([x, y], plan["sizes"])]
        cheap = f"(bvmul {a} {b})"
    else:
        raise Refuse("unknown rule")
    return all_of([active, neq(original, cheap)])


def obligations(g, plans):
    sites = [s for p in plans for s in p["sites"]]
    require(
        1 <= len(sites) <= 6 and len(set(sites)) == len(sites) and set(sites) <= set(g.sites()),
        "invalid targets",
    )
    require(all(g.parents[s].isdisjoint(sites) for s in sites), "dependent sites")
    edited = patch(g, plans)
    require(
        edited.ports == g.ports and edited.outputs == g.outputs and edited.ins == g.ins,
        "changed boundary",
    )
    f = Formula(g)
    other = Frame(f, edited, {})
    claims = []

    def check(name, query, expect="unsat"):
        claims.append((name, query, expect))

    for plan in plans:
        group = plan["sites"]
        sharing = plan["rule"].startswith("share-")
        if sharing:
            require(
                2 <= len(group) == len(plan["selectors"]) <= 4
                and all(g.independent(bits(expr), sites) for expr in plan["selectors"]),
                "unsafe selector",
            )
        active = []
        for i, s in enumerate(group):
            w, k = len(g.y(s)), plan["keep"][i]
            require(type(k) is int and 0 <= k < w, "invalid preserved bits")
            x, y = [f.base.word(v) for v in g.operands(s)]
            op = g.cells[s]["type"]
            gate = guard(plan, i, x, y, w, f.base)
            active.append(gate)
            old, new = f.base.word(g.y(s)), other.word(g.y(s))
            cut = Cut(f, g, s, sites)
            # Show liveness in the original context, not only with peers cut.
            actual = cut if len(sites) == 1 else Cut(f, g, s)
            tag = f"site {sites.index(s)}"
            check(tag + " word law", law(f, plan, i, op, w))
            check(tag + " reachable and observable", all_of([gate, actual.visible(k)]), "sat")
            check(tag + " active replacement", all_of([gate, neq(old, new)]))
            check(tag + " unconditional low bits", f"(not {same_low(old, new, k)})")
            check(tag + " inactive joint cut", all_of([f"(not {gate})", cut.visible(k)]))
            if k:
                check(
                    tag + " residual boundary",
                    all_of([f"(not {gate})", actual.toggle(k - 1)]),
                    "sat",
                )
        for i, (a, b) in enumerate(combinations(active, 2)):
            check(f"group {sites.index(group[0])} exclusion {i}", all_of([a, b]))
    if f.default_hits:
        check("no parallel mux selects an unknown default in any frame", any_of(f.default_hits))
    if f.onehot:
        check("every parallel mux has at most one selection", f"(not {all_of(f.onehot)})")
    check("all outputs of edited graph", f.base.different(other))
    return edited, f, claims


def certify(g, plans, tools):
    edited, f, claims = obligations(g, plans)
    queries = [q for _, q, _ in claims]
    answer = f.check(tools, queries, both=True)
    records = []
    for (name, _, expected), status in zip(claims, answer):
        require(status == expected, f"{name} expected {expected}, got {status}")
        records.append(dict(claim=name, expected=expected))
    return edited, f.script(queries), records
