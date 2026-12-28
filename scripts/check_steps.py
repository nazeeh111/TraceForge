"""Independent site and full-design replay for all measured consumers, including rejections.

Run as python -m scripts.check_steps from the checkout. Uses the independent SMT word
encoder and the typed rule audit. No compiler, training, study or report imports.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections import Counter
from pathlib import Path

from scripts.check_mapped import check, digest, ledger, read, word
from scripts.check_rules import obligation

PRIMARY = Path(".")
SUPPLEMENT = Path("followup")


COMMUTES = {"add", "and", "or", "mul", "xor"}


def norm(t, w):
    if not isinstance(t, list):
        return t
    op = t[0]
    terms = [norm(x, w) for x in t[1:]]
    if op == "sub" and terms[0] == 0:
        return ["neg", terms[1]]
    if op == "xor" and 2**w - 1 in terms:
        terms.remove(2**w - 1)
        return ["not", terms[0]]
    return [op, *terms]


def solutions(pattern, subject, bound):
    """Backtrack on pairs of arguments at the current node, preserving repeated variables."""
    if isinstance(pattern, str):
        if pattern not in bound or bound[pattern] == subject:
            yield {**bound, pattern: subject}
        return
    if type(pattern) is int:
        if subject == pattern:
            yield bound
        return
    if not isinstance(subject, list) or pattern[0] != subject[0]:
        return
    args = subject[1:]
    for order in [args, args[::-1]] if pattern[0] in COMMUTES else [args]:
        partial = [bound]
        for term, actual in zip(pattern[1:], order, strict=True):
            partial = [new for d in partial for new in solutions(term, actual, d)]
        yield from partial


def names(x):
    if isinstance(x, str):
        return {x}
    if type(x) is int:
        return set()
    return set().union(*(names(a) for a in x[1:]))


def bind(t, params):
    if type(t) is int:
        return t
    if isinstance(t, str):
        return params[t]
    return [t[0], *(bind(child, params) for child in t[1:])]


def update(term, path, value):
    if not path:
        return value, term
    i = path[0]
    check(isinstance(term, list) and type(i) is int and 1 <= i < len(term), "invalid path")
    tree = term.copy()
    tree[i], match = update(tree[i], path[1:], value)
    return tree, match


def site(before, proposal, after):
    """Prove the concrete pattern match, instantiated guard and complete result.

    Each measured caller admits every raw input. Avoid importing *any* additional
    assumption from a model, ground truth report, proposed output or previous solve.
    """
    check(not before["legal"], "unsupported consumer restriction")
    check(before["overflow"] == "wrap" and type(before["signed"]) is bool, "bad caller")
    outputs = before["outputs"]
    check(list(outputs) == list(after["outputs"]), "output names or order changed")
    w, sg = before["width"], before["signed"]
    r = proposal["rule"]
    params = proposal["bindings"]
    check((w, sg, "wrap") == (r["width"], r["signed"], r["overflow"]), "rule type mismatch")
    check(names(r["lhs"]) == set(params), "missing binding")
    env = {n: f"v{i}" for i, n in enumerate(before["inputs"])}
    check(all(names(t) <= env.keys() for t in params.values()), "unbound consumer name")
    port = proposal["port"]
    new = bind(r["rhs"], params)
    check(new == proposal["replacement"], "replacement is not the rule instance")
    replacement, subtree = update(outputs[port], proposal["path"], new)
    check(
        any(
            digest(binding) == digest(params)
            for binding in solutions(norm(r["lhs"], w), norm(subtree, w), {})
        ),
        "binding cannot be obtained by structural matching",
    )
    expected = {**before, "outputs": {**outputs, port: replacement}}
    check(digest(expected) == digest(after), "unrelated change or interface mismatch")
    check(digest(expected) != digest(before), "trivial replacement")

    def term(t):
        return word(t, w, sg, env)

    lines = [f"(declare-const {v} (_ BitVec {w}))" for v in env.values()]
    terms = [f"(= {term(subtree)} {term(bind(r['lhs'], params))})"]
    rel = {
        "eq": "=",
        "ne": "distinct",
        "lt": "bvslt" if sg else "bvult",
        "le": "bvsle" if sg else "bvule",
    }
    for predicate in r["when"]:
        cmpop, a, b = bind(predicate, params)
        terms.append(f"({rel[cmpop]} {term(a)} {term(b)})")
    terms += [f"(= {term(t)} {term(after['outputs'][k])})" for k, t in outputs.items()]
    lines.append("(assert (not (and " + " ".join(terms) + ")))")
    # A model can indicate a bad binding, a failed guard or a changed output. Any
    # of these makes the recorded site unacceptable to this checker.
    return "\n".join(["(push 1)", *lines, "(check-sat)", "(pop 1)"]) + "\n"


def solve(cases):
    source = "(set-logic QF_BV)\n" + "".join(cases) + "(exit)\n"
    p = subprocess.run(
        ["cvc5", "--lang", "smt2", "--incremental"],
        input=source,
        text=True,
        capture_output=True,
        timeout=600,
    )
    check(p.returncode == 0 and not p.stderr.strip(), "cvc5 failed " + p.stderr[-400:])
    return p.stdout.strip().splitlines(), source.encode()


def audit(root, panels):
    designs = {
        r["design"]["name"]: r["design"]
        for p in panels
        for r in read(root / f"data/{p}.json")["rows"]
    }
    libraries = {}
    for directory in {PRIMARY, root}:
        for path in (directory / "rules").glob("*.json"):
            for r in read(path):
                check(libraries.setdefault(r["name"], r) == r, "conflicting definitions")
    steps = {p.stem: read(p) for p in (root / "proofs/steps").glob("*.json")}
    decisions = ledger(root, designs, steps)
    counts = Counter(decisions=len(decisions))
    sha = hashlib.sha256()
    for p in sorted((root / "proofs/steps").glob("*.json")):
        receipt = read(p)
        check(receipt.pop("seal") == digest(receipt), "receipt checksum")
        d = designs[receipt["original"]["name"]]
        check(receipt["original"] == d, "wrong caller")
        prop = receipt["proposal"]
        check(p.stem == digest([receipt["freeze"], d, prop]), "incorrect identity")
        r = prop["rule"]
        check(libraries[r["name"]] == r, "foreign rule")
        # Independently require two legal assignments and prove the rule for all of them.
        instances = site(d, prop, receipt["changed"])
        verdicts, query = solve([obligation(r), instances])
        check(verdicts == ["sat", "unsat", "unsat"], f"unproved step {p} {verdicts}")
        sha.update(query)
        counts["steps"] += 1
        counts["guarded"] += int(bool(r["when"]))
        counts["multi_output"] += int(len(d["outputs"]) > 1)
    return {**counts, "queries_sha256": sha.hexdigest()}


if __name__ == "__main__":
    result = {
        "primary": audit(PRIMARY, ["screen", "confirmation"]),
        "followup": audit(SUPPLEMENT, ["panel"]),
    }
    check((result["primary"]["steps"], result["followup"]["steps"]) == (62, 17), "inventory")
    print(json.dumps(result, indent=2))
