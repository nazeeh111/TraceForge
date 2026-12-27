"""Exact small-domain formal oracle and logged feedback. No simulation-based acceptance."""

from __future__ import annotations

import gzip
import hashlib
import json
import random
from functools import lru_cache
from itertools import islice

import numpy as np

from traceforge.ir import Design, Rule, encode, require
from traceforge.proof import Query, run
from traceforge.semantics import evaluate

from .common import Clock, atomic, read, sha, stamp, write
from .grammar import ACTIONS, GUARDS, W, rule_for

QUERIES = 12
LOG = "data/feedback.jsonl.gz"
M = (1 << W) - 1
XY = np.arange(1 << (2 * W), dtype=np.int64)
A = XY >> W
B = XY & M


def vector(t):
    if isinstance(t, int):
        return np.full_like(A, t)
    if isinstance(t, str):
        return {"x": A, "y": B}[t]
    op = t[0]
    x = vector(t[1])
    if op == "neg":
        return -x & M
    if op == "not":
        return ~x & M
    y = vector(t[2])
    if op == "and":
        return x & y
    if op == "or":
        return x | y
    if op == "xor":
        return x ^ y
    if op == "shl":
        return (x << y) & M
    if op == "mul":
        return (x * y) & M
    if op == "add":
        return (x + y) & M
    if op == "sub":
        return (x - y) & M
    if op == "eq":
        return x == y
    raise ValueError(op)


@lru_cache(maxsize=16)
def legal(conditions):
    valid = np.ones(A.shape, dtype=bool)
    for p in conditions:
        valid &= vector(p)
    ids = np.flatnonzero(valid)
    require(len(ids) > 1, "vacuous domain")
    return ids


def mismatch(d, action):
    """Return a concrete refutation or exhaust the entire legal truth table."""
    lhs = d.outputs[0][1]
    rhs = ACTIONS[action]
    ids = legal(d.legal)
    target = vector(lhs)
    out = vector(rhs)
    diff = out[ids] != target[ids]
    if not diff.any():
        return None
    idx = ids[int(diff.argmax())]
    env = {"x": int(A[idx]), "y": int(B[idx])}
    a, b = (evaluate(t, env, W, False) for t in (lhs, rhs))
    require(
        a != b
        and a == target[idx]
        and b == out[idx]
        and all(evaluate(p, env, W, False) for p in d.legal),
        "unreplayable counterexample",
    )
    return dict(inputs=env, expected=a, actual=b, xor=a ^ b)


def pack_rows(rows):
    return gzip.compress(
        ("".join(encode(r) + "\n" for r in rows)).encode(), compresslevel=6, mtime=0
    )


def unpack(path):
    with gzip.open(path, "rt") as f:
        return [json.loads(line) for line in f]


def verify_split():
    hashes = read("data/split.json")
    require(
        set(hashes) == {"data/" + f + ".json" for f in ("screen", "fit", "discovery", "bank")}
        and stamp(hashes) == hashes,
        "changed split",
    )
    require(
        encode(read("data/bank.json")) == encode({"actions": ACTIONS, "contracts": GUARDS}),
        "changed bank",
    )


def check_batch(rules):
    """Batch fresh QF_BV obligations, scoped with reset. Never trust candidate predicates as results."""
    parts = []
    for r in rules:
        rule = Rule.read(r.data())
        q = Query(rule.width, rule.signed, ("x", "y"))
        domain = q.domain(rule.when)
        parts.append(
            q.header
            + f"(assert {domain})\n(check-sat)\n"
            + f"(assert (distinct {q.term(rule.lhs)} {q.term(rule.rhs)}))\n(check-sat)\n(reset)\n"
        )
    source = "".join(parts)
    answers = run(["z3", "-in", "-smt2"], stdin=source, seconds=300).splitlines()
    require(len(answers) == 2 * len(rules), "incomplete batch proof")
    return source, [(answers[i], answers[i + 1]) for i in range(0, len(answers), 2)]


def proof_groups(entries, chunk=80):
    it = iter(entries)
    while batch := list(islice(it, chunk)):
        yield batch, check_batch(batch)


def make_feedback():
    verify_split()
    clock = Clock()
    rng = random.Random(490219)
    rows = []
    positive = []
    for row in read("data/fit.json")["rows"]:
        d = Design.read(row["design"])
        hits = []
        for a in rng.sample(range(len(ACTIONS)), QUERIES):
            witness = mismatch(d, a)
            if witness is None:
                positive.append(rule_for(d, a))
            hits.append({"action": a, "refutation": witness})
        rows.append({"task": d.name, "queries": hits})
    # The universal-success class is cross-checked by SMT. A false negative must
    # instead carry a concrete, scalar-checked input proving the difference.
    proofs = []
    for batch, (source, ans) in proof_groups(positive):
        require(all(a == ("sat", "unsat") for a in ans), "invalid exhaustive success")
        proofs.append({"n": len(batch), "smt2_sha256": hashlib.sha256(source.encode()).hexdigest()})
    atomic(LOG, pack_rows(rows))
    cost_log = {
        "oracle": clock.elapsed(),
        "rows": len(rows),
        "queries": len(rows) * QUERIES,
        "successes": len(positive),
        "tasks_with_success": sum(any(q["refutation"] is None for q in r["queries"]) for r in rows),
        "batches": proofs,
        "feedback_sha256": sha(LOG),
    }
    write("results/feedback.json", cost_log)
    print({k: v for k, v in cost_log.items() if k != "batches"})


if __name__ == "__main__":
    make_feedback()
