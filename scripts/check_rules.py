#!/usr/bin/env python3
"""Rebuild the library in cvc5. Does not import TraceForge, trust SMT files or use model code."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

ARITY = {
    **dict.fromkeys("add sub mul and or xor shl shr sar".split(), 2),
    "not": 1,
    "neg": 1,
    "iflt": 4,
    "ifeq": 4,
}
SHIFTS = {"shl": "bvshl", "shr": "bvlshr", "sar": "bvashr"}


def demand(test, message):
    if not test:
        raise ValueError(message)


def unique(items):
    d = dict(items)
    demand(len(d) == len(items), "duplicate key")
    return d


def load(path):
    return json.loads(path.read_text(), object_pairs_hook=unique)


def obligation(r):
    demand(set(r) == set("name width signed overflow lhs rhs when".split()), "bad schema")
    n = r["width"]
    signed = r["signed"]
    demand(
        type(n) is int and 2 <= n <= 32 and type(signed) is bool and r["overflow"] == "wrap",
        "bad type",
    )
    demand(type(r["lhs"]) is list and r["lhs"] != r["rhs"], "degenerate rule")
    env = {}

    def term(t, prefix, binding=False):
        if type(t) is int:
            demand(0 <= t < 2**n, "out of range")
            return "#b" + format(t, f"0{n}b")
        if isinstance(t, str):
            demand(re.fullmatch(r"[a-zA-Z]\w*", t) and (binding or t in env), "bad variable")
            return prefix + str(env.setdefault(t, len(env)))
        demand(type(t) is list and len(t) > 0 and ARITY.get(t[0]) == len(t) - 1, "bad expression")
        op = t[0]
        args = [term(c, prefix, binding) for c in t[1:]]
        if op in ("ifeq", "iflt"):
            pred = "=" if op == "ifeq" else ("bvsgt" if signed else "bvugt")
            return f"(ite ({pred} {args[1]} {args[0]}) {args[2]} {args[3]})"
        if op in SHIFTS:
            demand(type(t[2]) is int and 0 <= t[2] < n, "bad shift")
        if op == "neg":
            return f"(bvsub {term(0, prefix)} {args[0]})"
        if op == "sub":
            return f"(bvadd {args[0]} (bvneg {args[1]}))"
        if op == "not":
            return f"(bvxor {args[0]} {term(2**n - 1, prefix)})"
        return "(" + SHIFTS.get(op, "bv" + op) + " " + " ".join(args) + ")"

    lhs = term(r["lhs"], "a", True)
    rhs = term(r["rhs"], "a")
    demand(1 <= len(env) <= 8, "bad arity")

    def guard(prefix):
        terms = ["true"]
        demand(type(r["when"]) is list and len(r["when"]) <= 16, "bad guard")
        for op, x, y in r["when"]:
            p = {
                "eq": "=",
                "ne": "distinct",
                "lt": "bvsgt" if signed else "bvugt",
                "le": "bvsge" if signed else "bvuge",
            }[op]
            terms.append(f"({p} {term(y, prefix)} {term(x, prefix)})")
        return "(and true " + " ".join(terms) + ")"

    lines = ["(push 1)"]
    for p in ("a", "b"):
        for i in range(len(env)):
            lines.append(f"(declare-fun {p}{i} () (_ BitVec {n}))")
    different = "(or false " + " ".join(f"(not (= a{i} b{i}))" for i in range(len(env))) + ")"
    # The duplicate environment establishes a non-singleton domain. The
    # disequality is popped before checking the entire guard, even for b=a.
    lines += [
        f"(assert {guard('a')})",
        "(push 1)",
        f"(assert {guard('b')})",
        f"(assert {different})",
        "(check-sat)",
        "(pop 1)",
        f"(assert (not (= {lhs} {rhs})))",
        "(check-sat)",
        "(pop 1)",
    ]
    return "\n".join(lines) + "\n"


def audit(rules):
    total = 0
    hasher = hashlib.sha256()
    for pos in range(0, len(rules), 24):
        batch = rules[pos : pos + 24]
        source = "(set-logic QF_BV)\n" + "".join(map(obligation, batch)) + "(exit)\n"
        hasher.update(source.encode())
        p = subprocess.run(
            ["cvc5", "--lang", "smt2", "--incremental"],
            input=source,
            text=True,
            capture_output=True,
            timeout=240,
        )
        demand(p.returncode == 0, (p.stderr + p.stdout)[-500:])
        answers = p.stdout.strip().splitlines()
        demand(len(answers) == 2 * len(batch), "missing cvc5 results")
        for i, r in enumerate(batch):
            pair = answers[2 * i : 2 * i + 2]
            demand(pair == ["sat", "unsat"], f"{r['name']} failed with {pair}")
            total += 1
    demand(total > 0, "no rules")
    return dict(count=total, obligations_sha256=hasher.hexdigest())


def collect(paths):
    seen = {}
    for file in sorted(paths):
        raw = load(file)
        demand(isinstance(raw, list), "expected a rule list")
        for r in raw:
            key = r["name"]
            demand(seen.setdefault(key, r) == r, "conflicting definitions")
    return [seen[k] for k in sorted(seen)]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("libraries", nargs="+", type=Path)
    ap.add_argument(
        "--sources", type=Path, help="also check five-bit source records under this directory"
    )
    args = ap.parse_args()
    rules = collect(args.libraries)
    if args.sources:
        rules.extend(load(p)["source"] for p in sorted(args.sources.glob("*.json")))
    result = audit(rules)
    result["version"] = subprocess.check_output(["cvc5", "--version"], text=True).splitlines()[0]
    print(json.dumps(result, indent=2))
