"""Measure the marginal cost of regenerating a source choice on the second panel."""

from __future__ import annotations

import argparse
import csv
import gzip
import math
from pathlib import Path
from statistics import fmean, median

import torch
from safetensors.torch import load_file

from study.common import Clock, read, sha, write
from study.grammar import rule_for
from study.oracle import unpack
from study.search import SLOTS, trial
from study.train import model, policy, setup, tokens
from traceforge.ir import Design, digest, require

from .lock import DECODERS, ROOT, check

BLOCKS = 7
LOOPS = 12


def count(price, delta):
    return math.ceil(price / delta) if delta > 0 else None


@torch.no_grad()
def price(tag, hits, sources):
    report = read(ROOT / f"results/search/{tag}.json")
    net = model()
    net.load_state_dict(load_file(ROOT / f"checkpoints/{tag}.safetensors"))
    net.eval()
    total = report["discovery"]["cpu_s"]
    after_fit = total - report["fit_and_labels"]["cpu_s"]
    base = dict(
        policy=tag,
        hits=len(hits),
        inclusive_cpu_s=total,
        after_fit_cpu_s=after_fit,
        uses=None,
        uses_if_already_fit=None,
    )
    if not hits:
        return base
    events = {e["id"]: e for e in unpack(ROOT / f"results/search/{tag}.jsonl.gz")}
    pairs = []
    for h in hits:
        source = sources["cone_" + h["pattern"][1:15]]
        d = Design.read(source["design"])
        require(rule_for(d, events[d.name]["selected"]).name == h["pattern"], "wrong parent")
        pairs.append((source, d))

    def direct(row, d):
        scores = policy(net, torch.tensor([tokens(row)], dtype=torch.long))[0]
        order = torch.argsort(scores, descending=True, stable=True).tolist()
        return trial(d, order, SLOTS)

    expected = [events[d.name] for _, d in pairs]
    require([direct(r, d) for r, d in pairs] == expected, "unreproducible choices")

    def run(online):
        t = Clock()
        observed = []
        for _ in range(LOOPS):
            for row, d in pairs:
                observed.append(direct(row, d) if online else events[d.name])
        cost = t.elapsed()
        require(observed == expected * LOOPS, "changed online decisions")
        return {k: v / len(observed) for k, v in cost.items()}

    samples = []
    for n in range(BLOCKS):
        if n % 2:
            online, cached = run(True), run(False)
        else:
            cached, online = run(False), run(True)
        samples.append(
            {"online": online, "cached": cached, "delta_cpu_s": online["cpu_s"] - cached["cpu_s"]}
        )
    differences = [s["delta_cpu_s"] for s in samples]
    delta = median(differences)
    base.update(
        samples=samples,
        median_delta_cpu_s=delta,
        uses=count(total, delta),
        uses_if_already_fit=count(after_fit, delta),
        source_ids=[d.name for _, d in pairs],
        observed_hit_cpu_s=fmean(float(r["cpu_s"]) for r in hits),
        bracket=[count(total, x) for x in (max(differences), min(differences))],
    )
    return base


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=ROOT / "results/recovery.json")
    dest = ap.parse_args().out
    require(
        dest == ROOT / "results/recovery.json" or Path(".work").resolve() in dest.resolve().parents,
        "unexpected destination",
    )
    setup()
    rows_path = ROOT / "results/designs.csv.gz"
    plan = dict(
        freeze=check(), rows=sha(rows_path), source=sha(__file__), blocks=BLOCKS, loops=LOOPS
    )
    with gzip.open(rows_path, "rt") as inp:
        profitable = [
            r for r in csv.DictReader(inp) if r["status"] == "accept" and r["route_seed"] == "19"
        ]
    sources = {r["design"]["name"]: r for r in read("data/discovery.json")["rows"]}
    rec = dict(plan=plan, records={})
    if dest.exists():
        rec = read(dest)
        require(
            rec["plan"] == plan and digest(rec["records"]) == rec["seal"],
            "invalid recovery checkpoint",
        )
    for tag in DECODERS:
        if tag in rec["records"]:
            continue
        hits = [r for r in profitable if r["policy"] == tag]
        item = price(tag, hits, sources)
        rec["records"][tag] = item
        rec["seal"] = digest(rec["records"])
        write(dest, rec)
        print(tag, item["hits"], item["uses"], item["uses_if_already_fit"], flush=True)


if __name__ == "__main__":
    main()
