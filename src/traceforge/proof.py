"""Construct QF_BV queries from checked syntax. Proposals never supply assertions."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .ir import Invalid, Rule, names, require, subst
from .semantics import evaluate

BV = {o: "bv" + o for o in ("add", "sub", "neg", "mul", "not", "or", "and", "xor", "shl")}
BV.update(shr="bvlshr", sar="bvashr", eq="=", ne="distinct")


def run(args, *, cwd=None, stdin="", seconds=120):
    # CAD suite launchers may create their own data directories.
    with TemporaryDirectory(prefix="tfhome-") as home:
        p = subprocess.run(
            args,
            input=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            text=True,
            timeout=seconds,
            env={**os.environ, "HOME": home, "LC_ALL": "C"},
        )
    if p.returncode:
        raise Invalid(f"{Path(args[0]).name} failed: {(p.stderr or p.stdout)[-500:].strip()}")
    return p.stdout


def conjunction(parts):
    return "(and true " + " ".join(parts) + ")"


class Query:
    def __init__(self, width, signed, inputs):
        self.w = width
        self.signed = signed
        self.ids = {n: f"v{i}" for i, n in enumerate(inputs)}
        self.header = "(set-logic QF_BV)\n(set-option :produce-models true)\n" + "".join(
            f"(declare-const {i} (_ BitVec {width}))\n" for i in self.ids.values()
        )

    def term(self, t):
        if isinstance(t, str):
            return self.ids[t]
        if isinstance(t, int):
            return f"(_ bv{t} {self.w})"
        op, *terms = t
        args = [self.term(i) for i in terms]
        if op in ("iflt", "ifeq"):
            cond = self.term((op[2:], terms[0], terms[1]))
            return f"(ite {cond} {args[2]} {args[3]})"
        operator = ("bvs" if self.signed else "bvu") + op if op in ("lt", "le") else BV[op]
        return f"({operator} {' '.join(args)})"

    def domain(self, predicates):
        return conjunction([self.term(p) for p in predicates])

    def ask(self, condition, *, witness=False):
        source = self.header + f"(assert {condition})\n(check-sat)\n"
        res = run(["z3", "-in", "-smt2"], stdin=source, seconds=45).strip()
        require(res in ("sat", "unsat"), "uncertain solver response")
        record = {"smt2": source, "result": res}
        if witness and res == "sat":
            extra = "(get-value (" + " ".join(self.ids.values()) + "))\n"
            model = run(["z3", "-in", "-smt2"], stdin=source + extra, seconds=45)
            fields = dict(re.findall(r"\((v\d+)\s+#([xb][0-9a-fA-F]+)\)", model))
            require(
                model.startswith("sat\n") and set(fields) == set(self.ids.values()),
                "malformed model",
            )
            record["inputs"] = {n: int("0" + fields[i], 0) for n, i in self.ids.items()}
        return record


def prove_rule(rule):
    r = Rule.read(rule.data())
    q = Query(r.width, r.signed, sorted(names(r.lhs)))
    domain = q.domain(r.when)
    live = q.ask(domain, witness=bool(r.when))
    require(live["result"] == "sat", "vacuous rule")
    proof = {"inhabited": live}
    if r.when:
        same = q.domain([("eq", n, v) for n, v in live["inputs"].items()])
        other = q.ask(f"(and {domain} (not {same}))")
        require(other["result"] == "sat", "singleton guard")
        proof["second_input"] = other
    bad = q.ask(f"(and {domain} (distinct {q.term(r.lhs)} {q.term(r.rhs)}))", witness=True)
    if bad["result"] == "sat":
        env = bad["inputs"]
        a, b = [evaluate(t, env, r.width, r.signed) for t in (r.lhs, r.rhs)]
        require(
            a != b and all(evaluate(p, env, r.width, r.signed) for p in r.when),
            "inconsistent witness",
        )
        bad.update(expected=a, actual=b, differing_bits=a ^ b)
    return {**proof, "counterexample": bad}


def applicable(design, rule, env):
    require((design.width, design.signed) == (rule.width, rule.signed), "type mismatch")
    require(env.keys() == names(rule.lhs), "bad substitution")
    q = Query(design.width, design.signed, design.inputs)
    legal = q.domain(design.legal)
    live = q.ask(legal)
    require(live["result"] == "sat", "empty input domain")
    guard = q.domain([subst(p, env) for p in rule.when])
    applies = q.ask(f"(and {legal} (not {guard}))")
    require(applies["result"] == "unsat", "guard not implied at this site")
    return {"legal": live, "violation": applies}


def whole(before, after):
    require(before.interface() == after.interface(), "changed interface or legal inputs")
    q = Query(before.width, before.signed, before.inputs)
    legal = q.domain(before.legal)
    live = q.ask(legal)
    require(live["result"] == "sat", "empty input domain")
    same = q.domain(
        [("eq", a, b) for (_, a), (_, b) in zip(before.outputs, after.outputs, strict=True)]
    )
    check = q.ask(f"(and {legal} (not {same}))")
    require(check["result"] == "unsat", "design mismatch")
    return {"legal": live, "counterexample": check}
