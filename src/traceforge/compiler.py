"""Deterministic matcher, obligation construction and transactional deployment."""

from __future__ import annotations

import itertools
from dataclasses import dataclass

from .ir import Design, Rule, cost, encode, match, require, sites, subst
from .proof import Query, applicable, prove_rule, whole
from .rtl import check_rtl, route, verilog
from .semantics import evaluate

COMM = {"add", "or", "and", "xor", "mul"}


def normalize(t, width):
    if not isinstance(t, tuple):
        return t
    op, *children = t
    a = [normalize(i, width) for i in children]
    if op == "sub" and a[0] == 0:
        return ("neg", a[1])
    if op == "xor" and (1 << width) - 1 in a:
        return ("not", a[1 - a.index((1 << width) - 1)])
    return (op, *a)


def orientations(t):
    if not isinstance(t, tuple):
        yield t
        return
    for kids in itertools.product(*(tuple(orientations(c)) for c in t[1:])):
        yield (t[0], *kids)
        if t[0] in COMM and kids[0] != kids[1]:
            yield (t[0], *reversed(kids))


@dataclass(frozen=True)
class Proposal:
    rule: Rule
    key: str
    path: tuple
    bindings: dict
    replacement: object
    gain: int

    def data(self):
        return dict(
            rule=self.rule.data(),
            port=self.key,
            path=self.path,
            bindings=self.bindings,
            replacement=self.replacement,
            priority=self.gain,
        )


def library(obj):
    require(type(obj) is list and len(obj) <= 4096, "expected bounded rule list")
    rules = [Rule.read(x) for x in obj]
    require(len(set(r.name for r in rules)) == len(rules), "duplicate rule name")
    return rules


def proposals(design, rules):
    """Normalize syntax for matching only. The proof always uses the untouched source."""
    index = {}
    for rule in rules:
        if (rule.width, rule.signed) != (design.width, design.signed):
            continue
        lhs = normalize(rule.lhs, rule.width)
        require(sum(n[0] in COMM for _, n in sites(lhs)) <= 8, "too many commutative nodes")
        for variant in dict.fromkeys(orientations(lhs)):
            index.setdefault(variant[0], []).append((variant, rule))
    found = {}
    for key, out in design.outputs:
        for path, original in sites(out):
            node = normalize(original, design.width)
            for lhs, r in index.get(node[0], ()):
                binding = {}
                if not match(lhs, node, binding):
                    continue
                repl = subst(r.rhs, binding)
                if repl == original:
                    continue
                p = Proposal(r, key, path, binding, repl, cost(original) - cost(repl))
                found.setdefault((key, path, r.name, encode(repl), encode(binding)), p)
                require(len(found) <= 4096, "too many matches")
    return sorted(
        found.values(), key=lambda p: (-p.gain, p.key, p.path, p.rule.name, encode(p.replacement))
    )


def may_apply(design, proposal):
    """Fast *rejection* by concrete counterexample, positive decisions require proof."""
    if not proposal.rule.when:
        return True
    conditions = tuple(subst(g, proposal.bindings) for g in proposal.rule.when)
    m = (1 << design.width) - 1
    probes = (0, m, 1, 2, 3, 7, 9, 0x55555555 & m, 0xAAAAAAAA & m)
    for i in range(len(probes) * 2):
        env = {
            n: probes[(i if i < len(probes) else i + j) % len(probes)]
            for j, n in enumerate(design.inputs)
        }

        def holds(ps):
            return all(evaluate(p, env, design.width, design.signed) for p in ps)

        if holds(design.legal) and not holds(conditions):
            return False
    # A satisfiable violation is an ordinary non-match. Any solver uncertainty
    # raises and aborts the transaction. Recheck inside the final proof anyway.
    q = Query(design.width, design.signed, design.inputs)
    s = q.ask(f"(and {q.domain(design.legal)} (not {q.domain(conditions)}))")
    return s["result"] == "unsat"


def pick(design, rules):
    for proposal in proposals(design, rules):
        if may_apply(design, proposal):
            return proposal
    return None


def verify_step(design, proposal, raw=None):
    """Re-derive every binding even if a caller constructs its own Proposal object."""
    design = Design.read(design.data())
    r = Rule.read(proposal.rule.data())
    require(proposal in proposals(design, [r]), "unmatched or altered proposal")
    local = prove_rule(r)
    require(local["counterexample"]["result"] == "unsat", "rule failed universal proof")
    guard = applicable(design, r, proposal.bindings)
    new = design.change(proposal.key, proposal.path, proposal.replacement)
    final = whole(design, new)
    rtl = check_rtl(design, raw if raw is not None else verilog(design), verilog(new))
    return new, dict(site=proposal.data(), local=local, applicability=guard, whole=final, rtl=rtl)


def choose(area_before, area_after):
    for result in (area_before, area_after):
        require(result["meets"] and result["fmax_mhz"] >= result["mhz"], "timing failure")
    require(all(area_before[k] == area_after[k] for k in ("mhz", "seed")), "different targets")
    require(0 < area_after["cells"] < area_before["cells"], "no strict area improvement")
    return 100 * (1 - area_after["cells"] / area_before["cells"])


def optimize(design, rules, raw=None, seed=19, mhz=50, steps=1):
    """One transaction. Abort on an unproved selected site, proof error or uncertain route."""
    from subprocess import SubprocessError

    original = raw if raw is not None else verilog(design)
    report = {"decision": "keep", "steps": [], "gain_pct": 0.0, "seed": seed, "mhz": mhz}
    try:
        require(1 <= steps <= 16, "steps must be 1..16")
        current = design
        text = original
        seen = {text}
        for _ in range(steps):
            hit = pick(current, rules)
            if hit is None:
                break
            current, step = verify_step(current, hit, text)
            report["steps"].append(step)
            text = verilog(current)
            require(text not in seen, "rewrite cycle")
            seen.add(text)
        require(report["steps"], "no applicable pattern")
        if len(report["steps"]) > 1:
            report["end_to_end"] = whole(design, current)
            report["rtl"] = check_rtl(design, original, text)
        report["before"] = route(design, original, seed, mhz)
        report["after"] = route(current, text, seed, mhz)
        gain = choose(report["before"], report["after"])
        report.update(decision="replace", gain_pct=gain)
        return current, text, report
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        RecursionError,
        OSError,
        SubprocessError,
    ) as exc:
        report["reason"] = str(exc)
        return design, original, report
