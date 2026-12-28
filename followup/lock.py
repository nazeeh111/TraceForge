"""Seal the prospective comparison. Validating the ledger does not require ML libraries."""

from __future__ import annotations

import argparse
from pathlib import Path

from study import freeze as prior
from study.common import read, sha, stamp, write
from traceforge.compiler import library
from traceforge.ir import require

ROOT = Path("followup")
LOCK = ROOT / "results/frozen.json"
SEEDS = prior.SEEDS
ARMS = ("success", "binary", "witness", "random", "uniform")
DECODERS = tuple(f"{arm}-{s}" for s in SEEDS for arm in ARMS)
METHODS = (
    *prior.CONSUMERS,
    *(f"uniform-{s}" for s in SEEDS),
    *(f"expert+uniform-{s}" for s in SEEDS),
)


def policies():
    libs = prior.policies()
    for tag in DECODERS:
        libs[tag] = library(read(ROOT / "rules" / (tag + ".json")))
    for s in SEEDS:
        libs[f"expert+uniform-{s}"] = libs["expert"] + libs[f"uniform-{s}"]
    require(set(libs) == set(METHODS), "wrong policy set")
    return libs


def inventory(root=ROOT):
    primary = prior.check()
    prep = root / "results/prepare.json"
    labels = read(prep)["labels"]
    require(
        read(ROOT / "reserved.json")["primary"] == primary
        and read(ROOT / "reserved.json")["confirmation"] == sha("data/confirmation.json"),
        "input changed",
    )
    require(
        labels["queries"] == 24576
        and labels["positives"] == 263
        and stamp(labels["source"]) == labels["source"]
        and sha(root / "data/uniform.jsonl.gz") == labels["log"],
        "labels changed",
    )
    require(
        labels["mask_digest"]["uniform"] == read(root / "results/mask-audit.json")["mask_sha256"],
        "unconfirmed uniform labels",
    )
    files = [
        *labels["source"],
        prep,
        root / "data/uniform.jsonl.gz",
        root / "results/cvc5.json",
        root / "results/mask-audit.json",
        ROOT / "reserve.py",
        ROOT / "lock.py",
        ROOT / "search.py",
        ROOT / "sources.py",
        ROOT / "evaluate.py",
        "scripts/check_uniform.py",
        "scripts/analyze_feedback.py",
        "scripts/check_feedback.py",
        "scripts/check_rules.py",
        "study/evaluate.py",
        "study/report.py",
    ]
    proofs = {}
    for tag in DECODERS:
        arm, s = tag.split("-")
        fit = root / "results/fits" / (tag + ".json")
        model = root / "checkpoints" / (tag + ".safetensors")
        rec = read(fit)
        p = rec["plan"]
        require(
            rec["sha256"] == sha(model)
            and p["arm"] == arm
            and p["seed"] == int(s)
            and p["steps"] == len(rec["losses"]) == 384
            and p["batch"] == 64
            and p["source"] == labels["source"],
            "fit drift " + tag,
        )
        control = read(f"results/fits/success-{s}.json")["plan"]
        require(p["order"] == control["order"] and p["torch"] == control["torch"], "schedule drift")
        trial = root / "results/search" / (tag + ".jsonl.gz")
        lib = root / "rules" / (tag + ".json")
        search = root / "results/search" / (tag + ".json")
        entry = read(search)
        require(
            entry["slots"] == 1188
            and entry["attempts"] == sha(trial)
            and entry["library"] == sha(lib)
            and len(library(read(lib))) == entry["typed_rules"]
            and entry["plan"]
            == dict(weights=sha(model), ranker=sha(ROOT / "search.py"), labels=sha(prep)),
            "search drift " + tag,
        )
        if arm != "uniform":
            old = read(f"results/fits/{tag}.json")
            require(
                old["sha256"] == sha(model)
                and old["losses"] == rec["losses"]
                and sha(lib) == sha(f"rules/{tag}.json")
                and sha(trial) == sha(f"results/search/{tag}.jsonl.gz"),
                "failed paired replay",
            )
        for k, v in entry["proof_ids"].items():
            path = str(root / "proofs/rules" / (k + ".json"))
            require(proofs.setdefault(path, v) == v, "ambiguous source")
        files += [fit, model, search, lib, trial]
    require(proofs == stamp(proofs), "changed source proof")
    return dict(primary=primary, policies=list(METHODS), sha256=stamp([*files, *proofs]))


def check(create=False):
    expected = inventory()
    if create and not LOCK.exists():
        require(
            not (ROOT / "data/panel.json").exists() and not (ROOT / "results/matches").exists(),
            "test phase already started",
        )
        write(LOCK, expected)
    require(read(LOCK) == expected, "follow-up freeze drift")
    return sha(LOCK)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--create", action="store_true")
    print(check(ap.parse_args().create))
