"""Discovery with identical source tasks, proposal slots and certification for five arms."""

from __future__ import annotations

import argparse
from pathlib import Path

import torch
from safetensors.torch import load_file

from study import search as prior
from study import train
from study.common import Clock, atomic, read, sha, write
from study.grammar import rule_for
from study.oracle import pack_rows
from traceforge.ir import require

from .refit import ROOT, TAGS, plan


def rank(path, rows):
    net = train.model()
    net.load_state_dict(load_file(path))
    net.eval()
    clock = Clock()
    with torch.no_grad():
        inputs = torch.tensor([train.tokens(r) for r in rows], dtype=torch.long)
        scores = torch.cat([train.policy(net, part) for part in inputs.split(64)])
        require(torch.isfinite(scores).all().item(), "nonfinite logits")
        orders = torch.argsort(scores, dim=1, descending=True, stable=True).tolist()
    return orders, clock.elapsed()


def run(root, tag, sources, rows, ds):
    model = root / "checkpoints" / (tag + ".safetensors")
    fit = read(root / "results/fits" / (tag + ".json"))
    require(sha(model) == fit["sha256"] and fit["plan"]["source"] == sources, "wrong model")
    dest = root / "results/search" / (tag + ".json")
    trials = root / "results/search" / (tag + ".jsonl.gz")
    library = root / "rules" / (tag + ".json")
    plan_id = dict(
        weights=sha(model), ranker=sha(__file__), labels=sha(root / "results/prepare.json")
    )
    if dest.exists():
        saved = read(dest)
        require(
            saved["plan"] == plan_id
            and saved["library"] == sha(library)
            and saved["attempts"] == sha(trials),
            "changed search job",
        )
        for k, v in saved["proof_ids"].items():
            require(sha(root / "proofs/rules" / (k + ".json")) == v, "changed proof")
        return saved
    t = Clock()
    orders, inference = rank(model, rows)
    events = []
    selected = []
    for d, order in zip(ds, orders, strict=True):
        e = prior.trial(d, order, prior.SLOTS)
        events.append(e)
        if e["selected"] is not None:
            selected.append(rule_for(d, e["selected"]))
    trial_cost = t.elapsed()
    checks = []
    rules = []
    proof_ids = {}
    for r in selected:
        record = prior.certify(r, root)
        proof_ids[r.name] = sha(root / "proofs/rules" / (r.name + ".json"))
        checks.append(record["cost"])
        variants = prior.instantiate(r)[1:]
        for inst, answer in zip(variants, record["obligations"][1:], strict=True):
            if answer["counterexample"] == "unsat":
                rules.append(inst.data())
    atomic(trials, pack_rows(events))
    write(library, rules)
    if not tag.startswith("uniform-"):
        require(
            sha(library) == sha("rules/" + tag + ".json")
            and sha(trials) == sha("results/search/" + tag + ".jsonl.gz"),
            "failed policy replication",
        )
    preparation = read(root / "results/prepare.json")["cost"]
    training = prior.add_cost(preparation, fit["cost"])
    proof_cost = prior.add_cost(*checks)
    result = dict(
        policy=tag,
        plan=plan_id,
        source_rules=len(selected),
        typed_rules=len(rules),
        typed_rejects=len(prior.TYPES) * len(selected) - len(rules),
        slots=sum(len(e["attempts"]) for e in events),
        refuted=sum(a["status"] == "refuted" for e in events for a in e["attempts"]),
        inference=inference,
        fit_and_labels=training,
        proposal_and_trials=trial_cost,
        certification=proof_cost,
        discovery=prior.add_cost(training, trial_cost, proof_cost),
        attempts=sha(trials),
        library=sha(library),
        proof_ids=proof_ids,
    )
    write(dest, result)
    print(tag, len(selected), len(rules), result["discovery"], flush=True)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--available", action="store_true", help="only finished fits")
    args = ap.parse_args()
    train.setup()
    src = plan()
    rows = read("data/discovery.json")["rows"]
    ds = prior.programs()
    for tag in TAGS:
        if args.available and not (args.root / "results/fits" / (tag + ".json")).exists():
            continue
        run(args.root, tag, src, rows, ds)


if __name__ == "__main__":
    main()
