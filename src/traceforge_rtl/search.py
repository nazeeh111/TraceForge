"""Deterministic proposals. Solver projections depend only on the original module."""

from __future__ import annotations

from itertools import combinations
from pathlib import Path

from .common import Refuse, digest, read, require
from .guards import controls, guard, narrow, to_smt
from .logic import Cut, Formula, all_of, bv, neq
from .portable import compile_rule, instantiate, shape
from .recode import infer

LEARNED_SHA = "b5b0ecee1ccd20cc84d6e4a70a555824e561342fb1682237968dfaab63332b1f"


def learned_add():
    """Only a supported frozen proposal can enable the disjoint-add lowering."""
    path = Path(__file__).with_name("learned.json")
    require(digest(path.read_bytes()) == LEARNED_SHA, "changed learned artifact")
    r = read(path)
    require(
        r["overflow"] == "wrap"
        and r["lhs"] == ["add", "x", "y"]
        and r["rhs"] == ["or", "x", "y"]
        and r["when"] == [["eq", ["and", "x", "y"], 0]],
        "unsupported learned schema",
    )
    return r["name"]


def gates(g, tools, sites, notes, library=None):
    # One backward traversal per candidate group, followed by a SAT test for
    # exclusivity. There need not be a common mux or even a common output.
    tested = 0
    for kind in ("product", "sum"):
        members = [s for s in sites if (g.cells[s]["type"] == "$mul") == (kind == "product")]
        if len(members) < 2:
            continue
        f = Formula(g)
        trials = []
        for n in (4, 3, 2):
            for group in combinations(members, n):
                if tested >= 64:
                    break
                if any(not g.parents[s].isdisjoint(group) for s in group):
                    continue
                if library is not None and not any(
                    row["inputs"] == shape(g, group) for row in library["rules"]
                ):
                    continue
                tested += 1
                info = controls(g, group)
                if len(info) != n:
                    continue
                keep = [info[s][0] for s in group]
                sel = [info[s][1] for s in group]
                active = [to_smt(x, f.base) for x in sel]
                overlap = [all_of(pair) for pair in combinations(active, 2)]
                trials.append(
                    (
                        dict(rule="share-" + kind, sites=list(group), keep=keep, selectors=sel),
                        active,
                        overlap,
                    )
                )
        if trials:
            statuses = iter(f.check(tools, [q for _, a, b in trials for q in a + b]))
            for plan, a, b in trials:
                answer = [next(statuses) for _ in a + b]
                if answer == ["sat"] * len(a) + ["unsat"] * len(b):
                    yield plan
                elif len(notes) < 32:
                    notes.append(
                        dict(sites=plan["sites"], reason="inactive or overlapping selectors")
                    )


def projection(f, tools, visible, name, w):
    # Enumerate the entire observable domain of one operand up to four values.
    # The fifth model means no small table was established. Never use a sample.
    values = []
    for _ in range(5):
        condition = all_of([visible] + [neq(name, bv(n, w)) for n in values])
        if f.check(tools, [condition]) == ["unsat"]:
            return sorted(values), True
        if len(values) == 4:
            break
        n = f.model(tools, condition, dict(value=name))["value"]
        require(n not in values, "duplicate projection witness")
        values.append(n)
    return sorted(values), False


def mul_plans(g, s, tools, cut, xy, highest):
    f, w = cut.f, cut.width
    # Start at the highest bit with an observable toggle. Later prove exactly
    # how far down the replacement reaches, including non-contiguous aliases.
    visible = cut.visible(highest)
    ranges = [(v, k, sign) for v in xy for k in range(1, w) for sign in (False, True)]
    result = f.check(
        tools, [all_of([visible, neq(v, narrow(v, w, k, sign))]) for v, k, sign in ranges]
    )
    sizes = []
    for v in xy:
        sizes.append(
            next(
                (
                    [k, sign]
                    for (word, k, sign), r in zip(ranges, result)
                    if v == word and r == "unsat"
                ),
                [w, False],
            )
        )
    pins = g.cells[s]["connections"]
    for i, p in enumerate("AB"):
        if all(isinstance(b, str) for b in pins[p]):
            continue
        values, complete = projection(f, tools, visible, xy[i], w)
        if complete and values:
            yield dict(rule="visible-values", sites=[s], operand=i, values=values)
        elif not complete:
            native = min(w, len(pins[p]))
            spec = infer(f, tools, visible, xy[i], w, native, values)
            if spec and spec[1] < min(native, sizes[i][0]):
                yield dict(rule="affine-product", sites=[s], operand=i, encoding=spec)
    if any(k < min(len(pins[p]), w) for (k, _), p in zip(sizes, "AB")):
        yield dict(rule="narrow-product", sites=[s], sizes=sizes)


def single(g, s, tools, notes, library=None):
    f = Formula(g)
    cut = Cut(f, g, s)
    w = cut.width
    xy = [f.fresh(w, f.base.word(v)) for v in g.operands(s)]
    op = g.cells[s]["type"]
    if library is not None:
        options = instantiate(library, g, s)
        if not options:
            return
    elif op == "$mul":
        live = f.check(tools, [cut.toggle(i) for i in range(w)])
        if "sat" not in live:
            notes.append(dict(sites=[s], reason="no sensitizable bit"))
            return
        highest = max(i for i, r in enumerate(live) if r == "sat")
        options = list(mul_plans(g, s, tools, cut, xy, highest))
    else:
        rule = "disjoint-add" if op == "$add" else "contained-sub"
        options = [dict(rule=rule, sites=[s])]
        if op == "$add":
            options[0]["origin"] = learned_add()
    if not options:
        notes.append(dict(sites=[s], reason="no bounded coefficient set or narrower range proved"))
    for plan in options:
        gate = guard(plan, 0, *xy, w)
        outside = f"(not {gate})"
        blocked = [all_of([cut.toggle(i), outside]) for i in range(w)]
        results = f.check(tools, blocked)
        k = max([i + 1 for i, r in enumerate(results) if r == "sat"] or [0])
        if k == w or f.check(tools, [all_of([cut.visible(k), gate])]) != ["sat"]:
            row = dict(sites=[s], rule=plan["rule"], reason="an exposed bit blocks the rule")
            if k and len(notes) < 8:
                row["counterexample"] = f.model(
                    tools,
                    blocked[k - 1],
                    {
                        **{"input." + n: v for n, v in f.pi.items()},
                        "cut_left": cut.a,
                        "cut_right": cut.b,
                    },
                )
            notes.append(row)
            continue
        plan["keep"] = [k]
        yield plan


def savings(g, plan):
    total = 0
    for s, k in zip(plan["sites"], plan["keep"]):
        w = len(g.y(s))
        total += w * w - k * k if g.cells[s]["type"] == "$mul" else w - k
    if plan["rule"].startswith("share-"):
        w = max(len(g.y(s)) for s in plan["sites"])
        total -= w * w if plan["rule"] == "share-product" else w
    if plan["rule"] == "narrow-product":
        total -= plan["sizes"][0][0] * plan["sizes"][1][0]
    if plan["rule"] == "visible-values":
        total -= 2 * len(plan["values"])
    if plan["rule"] == "affine-product":
        total -= plan["encoding"][1] * len(g.y(plan["sites"][0]))
    return total


def carries_residue(plan):
    """Cheap sufficient conditions. The separate unconditional low-bit proof is mandatory."""
    if len(plan["sites"]) != 1 or not plan["keep"][0]:
        return False
    k = plan["keep"][0]
    if plan["rule"] == "affine-product":
        j, d, _, m, c = plan["encoding"]
        return j == 0 and d >= k and (m - 1) % (1 << k) == 0 and c % (1 << k) == 0
    if plan["rule"] == "narrow-product":
        return min(d for d, _ in plan["sizes"]) >= k
    return False


def discover(g, tools, notes, max_sites=12, learned=True, library=None, compact=True):
    sites = sorted(g.sites(), key=lambda s: (g.cells[s]["type"] != "$mul", -len(g.y(s)), s))[
        :max_sites
    ]
    large = len(g.sites()) > len(sites)
    if large:
        # Preserve siblings at a shared arithmetic stage. Lexicographic
        # source order can exhaust the budget on one opcode in an unroll.
        sites = sorted(g.sites(), key=lambda s: (-len(g.y(s)), len(g.parents[s]), s))[:max_sites]
    if large:
        notes.append(dict(reason="site budget", visited=sites))
    proposals = list(gates(g, tools, sites, notes, library))
    if library is not None:
        proposals = [p for p in proposals if compile_rule(g, p) in library["rules"]]
    if large and proposals:
        notes.append(dict(reason="prioritized disjoint groups before costly local search"))
        sites = []
    for s in sites:
        if not learned and g.cells[s]["type"] == "$add":
            continue
        try:
            proposals.extend(single(g, s, tools, notes, library))
        except Refuse as exc:
            notes.append(dict(sites=[s], reason=str(exc)))
            if large:
                notes.append(dict(reason="bounded remaining search after an uncertain query"))
                break
    if compact:
        for p in proposals:
            if carries_residue(p):
                p["fused_low"] = True
    proposals.sort(key=lambda p: -savings(g, p))
    # Try a non-interacting set first, then the individual alternatives. All
    # joint edits face fresh proofs with their peers independently perturbed.
    used, pack = set(), []
    for p in proposals:
        group = set(p["sites"])
        if len(group) + len(used) > 6 or not used.isdisjoint(group):
            continue
        if any(not g.parents[x].isdisjoint(group | used) for x in group | used):
            continue
        used.update(group)
        pack.append(p)
    return ([pack] if len(pack) > 1 else []) + [[p] for p in proposals]
