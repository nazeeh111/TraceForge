"""Warm one-task reacquisition versus reusing the same frozen rule.

The counterfactual is intentionally given the exact discovery parent. Matching,
guard checks, independent proofs and manufacturing the design are common to
both paths. This never converts saved logic cells into seconds.
"""

from __future__ import annotations

import csv
import gzip
import math
from pathlib import Path
from statistics import fmean, median

import torch
from safetensors.torch import load_file

from traceforge.ir import Design, digest, require

from .common import Clock, read, sha, write
from .freeze import SEEDS, check
from .grammar import rule_for
from .measure import MAIN
from .oracle import unpack
from .search import trial
from .train import ARMS, SLOTS, model, policy, setup, tokens

BLOCKS = 7
LOOPS = 12


def ceil_count(fixed, delta):
    return math.ceil(fixed / delta) if delta > 0 else None


@torch.no_grad()
def repeat(tag, rows, parents):
    hits = [
        r
        for r in rows
        if r["policy"] == tag and r["status"] == "accept" and int(r["route_seed"]) == MAIN
    ]
    search = read(f"results/search/{tag}.json")
    total = search["discovery"]["cpu_s"]
    extra = total - search["fit_and_labels"]["cpu_s"]
    result = {
        "policy": tag,
        "hits": len(hits),
        "inclusive_cpu_s": total,
        "after_fit_cpu_s": extra,
        "uses": None,
        "uses_if_already_fit": None,
    }
    if not hits:
        return result
    path = Path("checkpoints") / (tag + ".safetensors")
    require(sha(path) == read(f"results/fits/{tag}.json")["sha256"], "wrong checkpoint")
    net = model().eval()
    net.load_state_dict(load_file(path))
    events = {r["id"]: r for r in unpack(f"results/search/{tag}.jsonl.gz")}
    work = []
    for hit in hits:
        task = "cone_" + hit["pattern"][1:15]
        row = parents[task]
        d = Design.read(row["design"])
        event = events[task]
        require(rule_for(d, event["selected"]).name == hit["pattern"], "broken rule provenance")
        work.append((row, d, event))

    def online(row, d):
        features = torch.tensor([tokens(row)], dtype=torch.long)
        actions = torch.argsort(policy(net, features)[0], descending=True, stable=True).tolist()
        return trial(d, actions, SLOTS)

    def one(online_mode):
        start = Clock()
        output = []
        for _ in range(LOOPS):
            for row, d, event in work:
                output.append(online(row, d) if online_mode else events[d.name])
        elapsed = start.elapsed()
        require(output == [e for _, _, e in work] * LOOPS, "re-ranking changes the decision")
        return {k: v / len(output) for k, v in elapsed.items()}

    for row, d, event in work:
        require(online(row, d) == event, "one-at-a-time mismatch")
    samples = []
    for i in range(BLOCKS):
        if i % 2:
            a, b = one(True), one(False)
        else:
            b, a = one(False), one(True)
        samples.append({"online": a, "cached": b, "delta_cpu_s": a["cpu_s"] - b["cpu_s"]})
    differences = [s["delta_cpu_s"] for s in samples]
    delta = median(differences)
    result.update(
        samples=samples,
        median_delta_cpu_s=delta,
        uses=ceil_count(total, delta),
        uses_if_already_fit=ceil_count(extra, delta),
        source_ids=[d.name for _, d, _ in work],
        observed_hit_cpu_s=fmean(float(r["cpu_s"]) for r in hits),
        bracket=[ceil_count(total, d) for d in (max(differences), min(differences))],
    )
    return result


def main():
    frozen = check()
    setup()
    parents = {r["design"]["name"]: r for r in read("data/discovery.json")["rows"]}
    with gzip.open("results/designs.csv.gz", "rt") as f:
        rows = list(csv.DictReader(f))
    plan = {
        "freeze": frozen,
        "rows": sha("results/designs.csv.gz"),
        "source": sha(__file__),
        "blocks": BLOCKS,
        "loops": LOOPS,
    }
    dest = Path("results/recovery.json")
    run = {"plan": plan, "records": {}}
    if dest.exists():
        run = read(dest)
        require(run["plan"] == plan and run["seal"] == digest(run["records"]), "recovery drift")
    for seed in SEEDS:
        for a in ARMS:
            tag = f"{a}-{seed}"
            if tag not in run["records"]:
                result = repeat(tag, rows, parents)
                print(
                    tag, result["hits"], result["uses"], result["uses_if_already_fit"], flush=True
                )
                run["records"][tag] = result
                run["seal"] = digest(run["records"])
                write(dest, run)


if __name__ == "__main__":
    main()
