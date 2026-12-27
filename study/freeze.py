"""Seal the complete policy set before opening the optimized consumer panel."""

from __future__ import annotations

import argparse
from pathlib import Path

from traceforge.compiler import library
from traceforge.ir import digest, require

from .common import read, sha, stamp, write

SEEDS = (11, 23, 37, 53, 71)
ARMS = ("success", "binary", "witness", "random", "forest", "boost")
STATIC = ("expert", "cheap", "full", "simulate", "cegis", "unfitted")
FITS = tuple(f"{a}-{s}" for s in SEEDS for a in ARMS)
TAGS = (*STATIC, *FITS)
CONSUMERS = ("empty", *TAGS, *(f"expert+witness-{s}" for s in SEEDS))
LOCK = Path("results/frozen.json")


def files():
    sources = [
        *Path("src/traceforge").glob("*.py"),
        *[
            Path("study") / f"{k}.py"
            for k in (
                "common",
                "search",
                "expert",
                "train",
                "oracle",
                "decoder",
                "start",
                "grammar",
                "trees",
                "import_llvm",
                "panel",
                "measure",
                "freeze",
            )
        ],
        "study/PROTOCOL.md",
        "study/FIT.md",
        "study/start/decoder.safetensors",
        "data/split.json",
        "data/feedback.jsonl.gz",
        "results/feedback.json",
        "results/prepare.json",
    ]
    sources.extend(read("data/split.json"))
    for tag in FITS:
        rep = f"results/fits/{tag}.json"
        net = (
            "checkpoints/"
            + tag
            + (".json.gz" if tag.startswith(("forest-", "boost-")) else ".safetensors")
        )
        require(sha(net) == read(rep)["sha256"], "unverified weights " + tag)
        sources.extend([net, rep])
    proof_files = {}
    for tag in TAGS:
        rep = f"results/search/{tag}.json"
        log = f"results/search/{tag}.jsonl.gz"
        paths = f"rules/{tag}.json"
        report = read(rep)
        require(
            report["library"] == sha(paths) and report["attempts"] == sha(log), "drift in " + tag
        )
        require(len(library(read(paths))) == report["typed_rules"], "truncated rules")
        for name, h in report["proof_ids"].items():
            path = f"proofs/rules/{name}.json"
            require(proof_files.setdefault(path, h) == h, "conflicting proofs")
        sources.extend([rep, log, paths])
    require(proof_files == stamp(proof_files), "proof drift")
    return sorted(map(str, sources)) + sorted(proof_files)


def paired():
    for seed in SEEDS:
        plans = [read(f"results/fits/{arm}-{seed}.json")["plan"] for arm in ARMS[:4]]
        for key in ("steps", "batch", "source", "order", "torch"):
            require(len({digest(p[key]) for p in plans}) == 1, "unpaired " + key)
        for arm, p in zip(ARMS[:4], plans, strict=True):
            require(
                (p["seed"], p["arm"], p["steps"], p["batch"]) == (seed, arm, 384, 64),
                "wrong training plan",
            )
            require(stamp(p["source"]) == p["source"], "training sources changed")
            require(read(f"results/search/{arm}-{seed}.json")["slots"] == 396 * 3, "unequal budget")
        for arm in ARMS[4:]:
            p = read(f"results/fits/{arm}-{seed}.json")["plan"]
            require(stamp(p["source"]) == p["source"], "tree sources changed")


def check():
    lock = read(LOCK)
    require(
        lock["tags"] == list(TAGS) and lock["sha256"] == stamp(files()), "frozen inputs changed"
    )
    paired()
    return sha(LOCK)


def create():
    if LOCK.exists():
        return check()
    paired()
    inputs = stamp(files())
    for r in Path("results").glob("matches*"):
        if r.exists():
            raise RuntimeError("test attempts already exist")
    write(LOCK, {"tags": TAGS, "sha256": inputs})
    return check()


def policies():
    out = {tag: library(read(f"rules/{tag}.json")) for tag in TAGS}
    out["empty"] = []
    for seed in SEEDS:
        out[f"expert+witness-{seed}"] = out["expert"] + out[f"witness-{seed}"]
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--create", action="store_true")
    opt = ap.parse_args()
    print(create() if opt.create else check())
