"""Audit the recovery denominator from paired timings and design-level hits."""

from __future__ import annotations

import csv
import gzip
import json
import math
from pathlib import Path
from statistics import fmean, median

from scripts.audit import check, close, key, read, sha


def audit(root, arms):
    receipt = read(root / "results/recovery.json")
    expected = {f"{a}-{s}" for a in arms for s in (11, 23, 37, 53, 71)}
    pricing = receipt["records"]
    check(
        receipt["seal"] == key(pricing) and set(pricing) == expected, "incomplete recovery survey"
    )
    plan = receipt["plan"]
    source = "study/amortize.py" if root == Path(".") else "followup/recovery.py"
    data = root / "results/designs.csv.gz"
    check(
        plan
        == dict(
            rows=sha(data),
            freeze=sha(root / "results/frozen.json"),
            loops=12,
            blocks=7,
            source=sha(source),
        ),
        "recovery protocol changed",
    )
    with gzip.open(data, "rt") as f:
        accepted = [
            r for r in csv.DictReader(f) if r["route_seed"] == "19" and r["status"] == "accept"
        ]
    measured = cases = 0
    for tag, r in pricing.items():
        hits = [h for h in accepted if h["policy"] == tag]
        check(r["hits"] == len(hits) and r["policy"] == tag, "demand mismatch")
        record = read(root / f"results/search/{tag}.json")
        up = record["discovery"]["cpu_s"]
        post = up - record["fit_and_labels"]["cpu_s"]
        close(up, r["inclusive_cpu_s"])
        close(post, r["after_fit_cpu_s"])
        if not hits:
            check(
                r["uses"] is None and r["uses_if_already_fit"] is None and "samples" not in r,
                "recovery claimed without demand",
            )
            continue
        measured += 1
        cases += len(hits)
        check(r["source_ids"] == ["cone_" + h["pattern"][1:15] for h in hits], "wrong parents")
        close(r["observed_hit_cpu_s"], fmean(float(h["cpu_s"]) for h in hits))
        delta = []
        check(len(r["samples"]) == 7, "wrong timing block count")
        for sample in r["samples"]:
            for channel in ("cached", "online"):
                for k in ("cpu_s", "wall_s"):
                    v = sample[channel][k]
                    check(v >= 0 and math.isfinite(v), "invalid timing sample")
            saving = sample["online"]["cpu_s"] - sample["cached"]["cpu_s"]
            close(saving, sample["delta_cpu_s"])
            delta.append(saving)
        mid = median(delta)
        close(mid, r["median_delta_cpu_s"])

        def minimum(t, d):
            return math.ceil(t / d) if d > 0 else None

        check(
            r["bracket"] == [minimum(up, max(delta)), minimum(up, min(delta))]
            and minimum(up, mid) == r["uses"]
            and minimum(post, mid) == r["uses_if_already_fit"],
            "wrong break-even cost",
        )
    return dict(
        fits=len(expected),
        profitable_policies=measured,
        profitable_design_uses=cases,
        blocks=measured * 7,
        reacquisitions=cases * 7 * 12,
    )


if __name__ == "__main__":
    controls = ("success", "binary", "witness", "random")
    print(
        json.dumps(
            {
                "primary": audit(Path("."), controls),
                "followup": audit(Path("followup"), (*controls, "uniform")),
            },
            indent=2,
        )
    )
