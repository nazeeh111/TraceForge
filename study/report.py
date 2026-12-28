"""Rebuild all aggregates from frozen decisions, route reports and the proof ledgers."""

from __future__ import annotations

import csv
import gzip
import io
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path
from statistics import fmean, median

from traceforge.compiler import choose
from traceforge.ir import Design, Invalid, Rule, digest, require

from .common import atomic, read, sha, stamp, write
from .evaluate import MATCH, PANELS, STEPS, cost_sum, panel, stable
from .freeze import ARMS, CONSUMERS, SEEDS, check, policies
from .measure import CONFIRM, MAIN, REPEATS, make_key


def routes():
    lookup = {}
    flows = {}
    for p in sorted(Path("results/routes").glob("*.json")):
        row = read(p)
        key = row["key"]
        val = row["result"]
        require(
            digest(key) == p.stem and digest([key, val, row["cost"]]) == row["seal"],
            "route seal mismatch",
        )
        if "error" not in val:
            require(
                key["sha256"] == val["harness_sha256"]
                and val["seed"] == key["seed"]
                and val["mhz"] == key["mhz"] == 50
                and val["meets"] == (val["fmax_mhz"] >= 50),
                "misattributed report",
            )
        lookup[p.stem] = row
        flows[digest(key["flow"])] = key["flow"]
    require(len(flows) == 1, "mixed synthesis flows")
    flow = next(iter(flows.values()))
    require(stamp(flow["sources"]) == flow["sources"], "changed route backend")
    return lookup, flow


def collect():
    frozen = check()
    lookup, flow = routes()
    used = set()
    steps = {}
    libraries = {tag: {r.name: r for r in lib} for tag, lib in policies().items()}

    def routed(d, seed):
        key = digest(make_key(d, seed, flow))
        require(key in lookup, "missing route " + key + " for " + d.name)
        used.add(key)
        return key, lookup[key]

    rows = []
    for group in PANELS:
        for source in panel(group):
            design = Design.read(source["design"])
            m = stable(MATCH / (design.name + ".json"))
            require(
                m["freeze"] == frozen
                and m["design"] == digest(design.data())
                and list(m["records"]) == list(CONSUMERS),
                "invalid match records",
            )
            for tag in CONSUMERS:
                match = m["records"][tag]
                status = match["status"]
                require(status in ("unchanged", "proved", "uncertain"), "unknown proof status")
                new = None
                if status == "proved":
                    ref = match["step"]
                    path = STEPS / (ref + ".json")
                    if ref not in steps:
                        steps[ref] = (stable(path), sha(path))
                    cert, h = steps[ref]
                    require(
                        h == match["proof_sha256"]
                        and cert["freeze"] == frozen
                        and cert["status"] == status
                        and Design.read(cert["original"]) == design
                        and cert["proposal"] == cert["proof"]["site"]
                        and digest([frozen, cert["original"], cert["proposal"]]) == ref
                        and Rule.read(cert["proposal"]["rule"]) == libraries[tag][match["rule"]],
                        "wrong step",
                    )
                    new = Design.read(cert["changed"])
                    require(design.interface() == new.interface(), "changed interface")
                    proof = cert["proof"]
                    for phase in ("local", "whole"):
                        require(
                            proof[phase]["counterexample"]["result"] == "unsat", "missing proof"
                        )
                    require(
                        proof["applicability"]["violation"]["result"] == "unsat"
                        and proof["rtl"]["status"] == "proved",
                        "unconfirmed rewrite",
                    )
                for seed in [MAIN, *REPEATS] if design.name in CONFIRM else [MAIN]:
                    a, base = routed(design, seed)
                    before = base["result"]
                    after = {}
                    b = ""
                    costs = [match["cpu_and_wall"], base["cost"]]
                    pct = 0.0
                    decision = status
                    saved = 0
                    if new is not None:
                        b, candidate = routed(new, seed)
                        after = candidate["result"]
                        costs.append(candidate["cost"])
                        if "error" in before or "error" in after:
                            decision = "unmeasured"
                        else:
                            try:
                                pct = choose(before, after)
                            except Invalid:
                                decision = (
                                    "timing" if not (before["meets"] and after["meets"]) else "area"
                                )
                            else:
                                decision = "accept"
                                saved = before["cells"] - after["cells"]
                    key = match.get("rule", "")
                    rows.append(
                        dict(
                            policy=tag,
                            panel=group,
                            design=design.name,
                            family=source["family"],
                            origin=source["origin"],
                            route_seed=seed,
                            rule=key,
                            pattern=key.rsplit("_", 1)[0],
                            status=decision,
                            matches=match["matches"],
                            inapplicable=match["inapplicable"],
                            before=before.get("cells", ""),
                            after=after.get("cells", ""),
                            saved=saved,
                            gain_pct=round(pct, 10),
                            original_mhz=before.get("fmax_mhz", ""),
                            candidate_mhz=after.get("fmax_mhz", ""),
                            base_route=a,
                            trial_route=b,
                            proof=match.get("step", ""),
                            **cost_sum(*costs),
                        )
                    )
    require(used == set(lookup), "unaccounted routes")
    return rows


def aggregate(rows, tag):
    if tag == "empty":
        discovery = {"source_rules": 0, "slots": 0, "refuted": 0, "discovery": cost_sum()}
    else:
        discovery = read("results/search/" + tag.split("+")[-1] + ".json")
    up = discovery["discovery"]
    if "+" in tag:
        up = cost_sum(up, read("results/search/expert.json")["discovery"])
    saved = [r for r in rows if r["status"] == "accept"]
    useful = len({r["pattern"] for r in saved})
    groups = defaultdict(list)
    for r in rows:
        groups[r["family"]].append(r["gain_pct"])
    return dict(
        policy=tag,
        designs=len(rows),
        families=len(groups),
        attempts=discovery["slots"],
        source_rules=discovery["source_rules"] + (31 if "+" in tag else 0),
        refuted=discovery["refuted"],
        proved=sum(bool(r["trial_route"]) for r in rows),
        wins=len(saved),
        useful=useful,
        saved=sum(r["saved"] for r in saved),
        mean_pct=fmean(r["gain_pct"] for r in rows),
        family_pct=fmean(fmean(g) for g in groups.values()),
        cpu_s=sum(r["cpu_s"] for r in rows),
        wall_s=sum(r["wall_s"] for r in rows),
        discovery_cpu_s=up["cpu_s"],
        discovery_wall_s=up["wall_s"],
        useful_per_cpu_s=useful / up["cpu_s"] if up["cpu_s"] else 0.0,
        avg_cpu_s=fmean(r["cpu_s"] for r in rows),
        median_cpu_s=median(r["cpu_s"] for r in rows),
    )


def paired(diff):
    n = len(diff)
    # Enumerate all n^n bootstrap tuples. These are repeated training seeds, not new designs.
    samples = sorted(fmean(x) for x in product(diff, repeat=n))
    lo, hi = (samples[int(q * (len(samples) - 1))] for q in (0.025, 0.975))
    signs = list(product((-1, 1), repeat=n))
    target = abs(sum(diff)) - 1e-10
    tail = sum(abs(sum(a * b for a, b in zip(diff, p, strict=True))) >= target for p in signs)
    return {
        "differences": diff,
        "mean": fmean(diff),
        "range": [min(diff), max(diff)],
        "descriptive_seed_bootstrap": [lo, hi],
        "two_sided_sign_flip": tail / len(signs),
    }


def csv_bytes(rows):
    text = io.StringIO()
    w = csv.DictWriter(text, fieldnames=rows[0].keys(), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return text.getvalue().encode()


def analyze(rows):
    primary = [r for r in rows if r["route_seed"] == MAIN]
    results = {}
    by_panel = []
    metrics = (
        "source_rules",
        "useful",
        "wins",
        "mean_pct",
        "family_pct",
        "saved",
        "cpu_s",
        "discovery_cpu_s",
        "useful_per_cpu_s",
    )
    for label, select in (
        ("all", lambda r: True),
        ("screen", lambda r: r["panel"] == "screen"),
        ("llvm", lambda r: r["origin"] == "llvm/llvm-project"),
        ("apps", lambda r: r["origin"] == "authored-applications"),
        ("confirmation", lambda r: r["panel"] == "confirmation"),
    ):
        panel_rows = [r for r in primary if select(r)]
        if not panel_rows:
            continue
        indexed = {
            tag: aggregate([r for r in panel_rows if r["policy"] == tag], tag) for tag in CONSUMERS
        }
        by_panel.extend({"group": label, **v} for v in indexed.values())
        arms = {}
        for name in (*ARMS, "expert+witness"):
            scores = [indexed[f"{name}-{s}"] for s in SEEDS]
            arms[name] = {m: fmean(r[m] for r in scores) for m in metrics}
        contrasts = {}
        for alt in ("success", "binary", "random", "forest", "boost"):
            contrasts[alt] = {
                m: paired([indexed[f"witness-{s}"][m] - indexed[f"{alt}-{s}"][m] for s in SEEDS])
                for m in ("mean_pct", "useful_per_cpu_s", "source_rules", "useful", "wins")
            }
        results[label] = {
            "arms": arms,
            "paired_witness_minus": contrasts,
            "fixed": {
                tag: indexed[tag]
                for tag in ("empty", "expert", "cheap", "full", "simulate", "unfitted", "cegis")
            },
        }
    routed = []
    for tag in CONSUMERS:
        subset = [r for r in rows if r["policy"] == tag and r["design"] in CONFIRM]
        require(len(subset) == len(CONFIRM) * 3, "missing repeat")
        by_name = {
            r["design"] for r in subset if r["route_seed"] == MAIN and r["status"] == "accept"
        }
        robust = sorted(
            n for n in by_name if all(r["status"] == "accept" for r in subset if r["design"] == n)
        )
        routed.append(
            dict(
                policy=tag,
                eligible=len(CONFIRM),
                main_wins=len(by_name),
                robust=len(robust),
                survivors=" ".join(robust),
            )
        )
    return results, by_panel, routed


def main():
    rows = collect()
    summary, by_panel, repeats = analyze(rows)
    main = [r for r in rows if r["route_seed"] == MAIN and r["policy"] == "empty"]
    summary["inventory"] = {
        "baseline": len(main),
        "no_clock": sum(not r["before"] for r in main),
        "misses": sum(bool(r["before"]) and r["original_mhz"] < 50 for r in main),
        "status": dict(Counter(r["status"] for r in rows)),
        "unique_routes": len(list(Path("results/routes").glob("*.json"))),
        "unique_steps": len(list(STEPS.glob("*.json"))),
    }
    atomic("results/designs.csv.gz", gzip.compress(csv_bytes(rows), compresslevel=8, mtime=0))
    atomic("results/summary.csv", csv_bytes(by_panel))
    atomic("results/repeats.csv", csv_bytes(repeats))
    write("results/analysis.json", summary)
    print(summary["inventory"])
    for k, v in summary["all"]["arms"].items():
        print(k, {a: round(b, 5) for a, b in v.items()})
    for k, v in summary["all"]["fixed"].items():
        print(k, v["wins"], v["useful"], round(v["mean_pct"], 5))


if __name__ == "__main__":
    main()
