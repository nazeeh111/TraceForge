"""Rank source rewrites, account for all proposals, and re-prove every target type."""

from __future__ import annotations

import argparse
import hashlib
import random
from dataclasses import replace
from pathlib import Path

from traceforge.ir import Design, Rule, cost, digest, encode, require
from traceforge.semantics import evaluate

from .common import Clock, atomic, read, sha, write
from .expert import experts
from .grammar import ACTIONS, W, rule_for
from .oracle import A, B, check_batch, legal, mismatch, pack_rows, verify_split

SLOTS = 3
TYPES = [(w, signed) for w in (8, 16, 32) for signed in (False, True)]
COST_ORDER = sorted(range(len(ACTIONS)), key=lambda i: (cost(ACTIONS[i]), i))
FIXED = ("expert", "cheap", "full", "simulate", "cegis", "unfitted")


def programs():
    return [Design.read(r["design"]) for r in read("data/discovery.json")["rows"]]


def sample(d, n):
    rng = random.Random(876)
    return [{"x": int(A[i]), "y": int(B[i])} for i in rng.sample(legal(d.legal).tolist(), n)]


def simulator(d):
    """A strong cheap search control. All candidates see eight common legal probes."""
    probes = sample(d, 8)

    def values(t):
        return [evaluate(t, p, W, False) for p in probes]

    target = values(d.outputs[0][1])
    return sorted(
        COST_ORDER,
        key=lambda i: sum(a != b for a, b in zip(values(ACTIONS[i]), target, strict=True)),
    )


def neural(tag):
    import torch
    from safetensors.torch import load_file

    from .train import fingerprint, model, policy, setup, tokens

    setup()
    net = model()
    if tag != "unfitted":
        p = Path("checkpoints") / f"{tag}.safetensors"
        rec = read(f"results/fits/{tag}.json")
        require(sha(p) == rec["sha256"] and rec["plan"]["source"] == fingerprint(), "unsealed fit")
        net.load_state_dict(load_file(p))
    net.eval()
    rows = read("data/discovery.json")["rows"]
    clock = Clock()
    with torch.no_grad():
        x = torch.tensor([tokens(r) for r in rows], dtype=torch.long)
        scores = torch.cat([policy(net, block) for block in x.split(64)])
        require(torch.isfinite(scores).all().item(), "invalid logits")
        ranks = torch.argsort(scores, dim=1, descending=True, stable=True).tolist()
    return ranks, clock.elapsed()


def trial(d, order, slots, adaptive=False):
    require(sorted(order) == list(range(len(ACTIONS))), "bad ranking")
    choices = list(order)
    attempts = []
    good = []
    eliminated = set()
    for _ in range(slots):
        a = next((a for a in choices if a not in eliminated), choices[0])
        choices.remove(a)
        ref = mismatch(d, a)
        if ref is not None:
            status = "refuted"
            if adaptive:
                eliminated.update(
                    i
                    for i in choices
                    if evaluate(ACTIONS[i], ref["inputs"], W, False) != ref["expected"]
                )
        elif cost(ACTIONS[a]) >= cost(d.outputs[0][1]):
            status = "no_cost_drop"
        else:
            status = "equivalent"
            good.append(a)
        attempts.append({"action": a, "status": status, "refutation": ref})
    selected = min(good, key=lambda a: (cost(ACTIONS[a]), a)) if good else None
    return {"id": d.name, "attempts": attempts, "selected": selected}


def instantiate(r):
    return [r] + [
        replace(r, width=w, signed=s, name=r.name + ("_s" if s else "_u") + str(w))
        for w, s in TYPES
    ]


def certify(r, base):
    """One ledger entry per selected proposal. Charge every consumer for the full check."""
    file = base / "proofs" / "rules" / (r.name + ".json")
    if file.exists():
        state = read(file)
        require(
            encode(state["source"]) == encode(r.data())
            and state["seal"] == digest({k: v for k, v in state.items() if k != "seal"}),
            "rule proof drift",
        )
        return state
    clock = Clock()
    batch = instantiate(r)
    # All supported contracts are inhabited at two or more points at every type.
    for inst in batch:
        Rule.read(inst.data())
        points = sample(Design("source", W, False, ("x", "y"), (("o", r.lhs),), r.when), 2)
        require(
            points[0] != points[1]
            and all(evaluate(g, p, inst.width, inst.signed) for g in r.when for p in points),
            "vacuous specialization",
        )
    source, verdicts = check_batch(batch)
    require(verdicts[0] == ("sat", "unsat"), "source candidate not proved")
    require(
        all(live == "sat" and bad in ("unsat", "sat") for live, bad in verdicts),
        "uncertain specialization",
    )
    state = {
        "source": r.data(),
        "smt2_sha256": hashlib.sha256(source.encode()).hexdigest(),
        "obligations": [
            {
                "name": inst.name,
                "width": inst.width,
                "signed": inst.signed,
                "domain": pair[0],
                "counterexample": pair[1],
            }
            for inst, pair in zip(batch, verdicts, strict=True)
        ],
        "cost": clock.elapsed(),
    }
    write(file, {**state, "seal": digest(state)})
    return read(file)


def add_cost(*records):
    return {k: round(sum(r[k] for r in records), 7) for k in ("cpu_s", "wall_s")}


def study_search(tag, base=Path(".")):
    verify_split()
    file = base / "results/search" / (tag + ".json")
    record = base / "results/search" / (tag + ".jsonl.gz")
    lib = base / "rules" / (tag + ".json")
    if file.exists():
        report = read(file)
        require(
            report["library"] == sha(lib) and report["attempts"] == sha(record),
            "changed search receipt",
        )
        for k in report["proof_ids"]:
            require(
                sha(base / "proofs/rules" / (k + ".json")) == report["proof_ids"][k],
                "changed proof",
            )
        return report
    # Import runtime once before timing any neural policy. Count loading each set of tensors.
    if tag not in ("expert", "cheap", "full", "simulate", "cegis"):
        from .train import setup

        setup()
    ds = programs()
    cold = Clock()
    log = []
    sources = []
    inference = add_cost()
    training = add_cost()
    if tag == "expert":
        sources = list(experts())
    else:
        if tag in ("cheap", "full", "cegis"):
            orders = [COST_ORDER] * len(ds)
        elif tag == "simulate":
            c = Clock()
            orders = [simulator(d) for d in ds]
            inference = c.elapsed()
        elif tag.startswith(("forest-", "boost-")):
            from .trees import predict

            orders, inference = predict(tag)
            training = add_cost(
                read(f"results/fits/{tag}.json")["cost"], read("results/feedback.json")["oracle"]
            )
        else:
            orders, inference = neural(tag)
            if tag != "unfitted":
                training = add_cost(
                    read(f"results/fits/{tag}.json")["cost"],
                    read("results/prepare.json")["cost"],
                    read("results/feedback.json")["oracle"],
                )
        for d, order in zip(ds, orders, strict=True):
            event = trial(d, order, len(ACTIONS) if tag == "full" else SLOTS, tag == "cegis")
            log.append(event)
            if event["selected"] is not None:
                sources.append(rule_for(d, event["selected"]))
    elapsed = cold.elapsed()
    records = []
    rules = []
    proof_ids = {}
    for r in sources:
        certificate = certify(r, base)
        proof_ids[r.name] = sha(base / "proofs/rules" / (r.name + ".json"))
        records.append(certificate["cost"])
        for inst, recorded in zip(instantiate(r)[1:], certificate["obligations"][1:], strict=True):
            if recorded["counterexample"] == "unsat":
                rules.append(inst.data())
    atomic(record, pack_rows(log))
    write(lib, rules)
    checks = add_cost(*records)
    report = {
        "policy": tag,
        "source_rules": len(sources),
        "typed_rules": len(rules),
        "typed_rejects": len(TYPES) * len(sources) - len(rules),
        "slots": sum(len(e["attempts"]) for e in log),
        "refuted": sum(a["status"] == "refuted" for e in log for a in e["attempts"]),
        "inference": inference,
        "fit_and_labels": training,
        "proposal_and_trials": elapsed,
        "certification": checks,
        "discovery": add_cost(training, elapsed, checks),
        "attempts": sha(record),
        "library": sha(lib),
        "proof_ids": proof_ids,
    }
    write(file, report)
    print(tag, len(sources), len(rules), report["refuted"], report["discovery"], flush=True)
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("tags", nargs="+")
    ap.add_argument("--root", type=Path, default=Path("."))
    args = ap.parse_args()
    for tag in args.tags:
        study_search(tag, args.root)
