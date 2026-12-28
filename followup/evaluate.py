"""Run the locked libraries, whole-design proofs and registered route measurements.

No model imports. The original study's compiler, site selection and backend stay fixed.
"""

from __future__ import annotations

import argparse
import gzip
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from statistics import fmean, median

from study import evaluate as chooser
from study import measure
from study.common import atomic, read, sha, stamp, write
from study.evaluate import cost_sum, stable
from study.report import csv_bytes, paired
from traceforge.compiler import choose
from traceforge.ir import Design, Invalid, digest, require

from .lock import ARMS, DECODERS, METHODS, ROOT, SEEDS, check, policies
from .sources import PANEL


@contextmanager
def separate_cache(out):
    # Reuse the frozen assessor in this single coordinator process. Route workers accept
    # explicit job paths. Restore the original inventory and destinations even on failure.
    old = chooser.CONSUMERS, chooser.MATCH, chooser.STEPS
    chooser.CONSUMERS, chooser.MATCH, chooser.STEPS = (
        METHODS,
        out / "results/matches",
        out / "proofs/steps",
    )
    try:
        yield
    finally:
        chooser.CONSUMERS, chooser.MATCH, chooser.STEPS = old


def proposals(rows, key, libs, out):
    programs = {}
    with separate_cache(out):
        for i, row in enumerate(rows, 1):
            d = Design.read(row["design"])
            programs[digest(d.data())] = d.data()
            result = chooser.assess(d, libs, key)
            for rec in result["records"].values():
                if rec["status"] == "proved":
                    st = stable(chooser.STEPS / (rec["step"] + ".json"))
                    require(
                        st["freeze"] == key and digest(st["original"]) == digest(d.data()),
                        "step against different source",
                    )
                    programs[digest(st["changed"])] = st["changed"]
            if i % 10 == 0 or i == len(rows):
                print(i, "sources,", len(programs), "unique implementations", flush=True)
    return list(programs.values())


def seeds(name, repeats):
    return (measure.MAIN, *measure.REPEATS) if name in repeats else (measure.MAIN,)


def route(programs, repeats, workers, out):
    flow = dict(
        versions=measure.versions(),
        sources=stamp(["src/traceforge/rtl.py", "src/traceforge/proof.py"]),
    )
    ref = next(Path("results/routes").glob("*.json"))
    require(read(ref)["key"]["flow"] == flow, "use the original backend versions and code")
    where = out / "results/routes"
    requests = {}
    for data in programs:
        d = Design.read(data)
        for seed in seeds(d.name, repeats):
            ident = digest(measure.make_key(d, seed, flow))
            requests[ident] = (data, seed, flow, where)
    print(len(requests), "route jobs", flush=True)
    require({p.stem for p in where.glob("*.json")} <= requests.keys(), "stale routes")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for i, result in enumerate(pool.map(measure.measure_one, requests.values()), 1):
            if result != "cache":
                print(i, result, flush=True)
    require({p.stem for p in where.glob("*.json")} == requests.keys(), "missing routes")
    return flow


def observations(rows, repeats, flow, key, out):
    records = []
    links = {}
    visited = set()

    def route_for(data, seed):
        ref = (digest(data), seed)
        if ref not in links:
            ident = digest(measure.make_key(Design.read(data), seed, flow))
            job = read(out / "results/routes" / (ident + ".json"))
            k, result, elapsed = job["key"], job["result"], job["cost"]
            require(digest(k) == ident and job["seal"] == digest([k, result, elapsed]), "bad route")
            if "error" not in result:
                require(
                    k["sha256"] == result["harness_sha256"]
                    and result["seed"] == seed
                    and result["mhz"] == 50,
                    "misattributed route",
                )
            visited.add(ident)
            links[ref] = (ident, result, elapsed)
        return links[ref]

    for row in rows:
        data = row["design"]
        name = data["name"]
        matches = stable(out / "results/matches" / (name + ".json"))
        require(matches["freeze"] == key and matches["design"] == digest(data), "different input")
        for tag, m in matches["records"].items():
            trial = None
            if m["status"] == "proved":
                p = out / "proofs/steps" / (m["step"] + ".json")
                st = stable(p)
                require(
                    sha(p) == m["proof_sha256"]
                    and st["original"] == data
                    and st["freeze"] == key
                    and st["status"] == "proved",
                    "missing proof",
                )
                trial = st["changed"]
            for seed in seeds(name, repeats):
                base, before, charge = route_for(data, seed)
                costs = [charge, m["cpu_and_wall"]]
                status = m["status"]
                other = ""
                after = {}
                saved = gain = 0
                if trial is not None:
                    other, after, extra = route_for(trial, seed)
                    costs.append(extra)
                    if "error" in before or "error" in after:
                        status = "unmeasured"
                    else:
                        try:
                            gain = choose(before, after)
                        except Invalid:
                            status = (
                                "timing" if not (before["meets"] and after["meets"]) else "area"
                            )
                        else:
                            status = "accept"
                            saved = before["cells"] - after["cells"]
                rule = m.get("rule", "")
                records.append(
                    dict(
                        policy=tag,
                        design=name,
                        route_seed=seed,
                        rule=rule,
                        pattern=rule.rsplit("_", 1)[0],
                        status=status,
                        matches=m["matches"],
                        inapplicable=m["inapplicable"],
                        before=before.get("cells", ""),
                        after=after.get("cells", ""),
                        original_mhz=before.get("fmax_mhz", ""),
                        candidate_mhz=after.get("fmax_mhz", ""),
                        saved=saved,
                        gain_pct=round(gain, 10),
                        base_route=base,
                        trial_route=other,
                        proof=m.get("step", ""),
                        **cost_sum(*costs),
                    )
                )
    require(visited == {p.stem for p in (out / "results/routes").glob("*.json")}, "unused route")
    return records


def effort(tag):
    if tag == "empty":
        return 0, 0, 0, cost_sum()
    selected = tag.split("+")[-1]
    root = ROOT if selected in DECODERS else Path(".")
    report = read(root / "results/search" / (selected + ".json"))
    count = report["source_rules"]
    discovery = report["discovery"]
    if "+" in tag:
        expert = read("results/search/expert.json")
        discovery = cost_sum(discovery, expert["discovery"])
        count += expert["source_rules"]
    return count, report["slots"], report["refuted"], discovery


def summary(records, tag, repeats, n):
    own = [r for r in records if r["policy"] == tag]
    rows = [r for r in own if r["route_seed"] == measure.MAIN]
    require(len(own) == n + len(repeats) * 2 and len(rows) == n, "wrong denominator")
    hits = [r for r in rows if r["status"] == "accept"]
    useful = len({r["pattern"] for r in hits})
    tried = [r["design"] for r in hits if r["design"] in repeats]
    robust = [d for d in tried if all(r["status"] == "accept" for r in own if r["design"] == d)]
    source, slots, refuted, cost = effort(tag)
    return dict(
        policy=tag,
        designs=n,
        source_rules=source,
        attempts=slots,
        refuted=refuted,
        proved=sum(bool(r["trial_route"]) for r in rows),
        useful=useful,
        wins=len(hits),
        saved=sum(r["saved"] for r in rows),
        mean_pct=fmean(r["gain_pct"] for r in rows),
        repeat_wins=len(tried),
        robust=len(robust),
        cpu_s=sum(r["cpu_s"] for r in rows),
        wall_s=sum(r["wall_s"] for r in rows),
        median_cpu_s=median(r["cpu_s"] for r in rows),
        discovery_cpu_s=cost["cpu_s"],
        discovery_wall_s=cost["wall_s"],
        useful_per_cpu_s=useful / cost["cpu_s"] if cost["cpu_s"] else 0.0,
    )


def analysis(table):
    columns = (
        "source_rules",
        "useful",
        "wins",
        "mean_pct",
        "saved",
        "discovery_cpu_s",
        "useful_per_cpu_s",
        "cpu_s",
        "wall_s",
    )
    results = {}
    arms = (*ARMS, "forest", "boost", "expert+witness", "expert+uniform")
    for arm in arms:
        results[arm] = {k: fmean(table[f"{arm}-{s}"][k] for s in SEEDS) for k in columns}
    contrasts = {
        arm: {
            k: paired([table[f"uniform-{s}"][k] - table[f"{arm}-{s}"][k] for s in SEEDS])
            for k in ("useful_per_cpu_s", "mean_pct", "source_rules", "useful", "wins")
        }
        for arm in ARMS
        if arm != "uniform"
    }
    return dict(means=results, paired_uniform_minus=contrasts)


def run(out, workers):
    frozen = check()
    panel = read(PANEL)
    require(panel["frozen"] == frozen and panel["rows"], "missing or incompatible panel")
    rows = panel["rows"]
    repeats = set(panel["repeats"])
    require(panel["repeats"] == [r["design"]["name"] for r in rows[:24]], "changed repeat set")
    key = digest([frozen, sha(PANEL)])
    candidates = proposals(rows, key, policies(), out)
    flow = route(candidates, repeats, workers, out)
    records = observations(rows, repeats, flow, key, out)
    table = {tag: summary(records, tag, repeats, len(rows)) for tag in METHODS}
    dest = out / "results"
    report = dict(
        frozen=frozen,
        panel=sha(PANEL),
        n=len(rows),
        methods=len(table),
        decisions=len(records),
        routes=len(list((dest / "routes").glob("*.json"))),
        steps=len(list((out / "proofs/steps").glob("*.json"))),
        status=dict(Counter(r["status"] for r in records)),
        **analysis(table),
    )
    require(check() == frozen and digest([frozen, sha(PANEL)]) == key, "input drift")
    atomic(dest / "designs.csv.gz", gzip.compress(csv_bytes(records), compresslevel=8, mtime=0))
    atomic(dest / "summary.csv", csv_bytes(list(table.values())))
    write(dest / "analysis.json", report)
    print(len(table), "policies", len(records), "decisions", report["means"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--workers", type=int, default=2)
    options = ap.parse_args()
    require(
        options.root == ROOT or Path(".work").resolve() in options.root.resolve().parents,
        "use followup or a subdirectory of .work",
    )
    run(options.root, options.workers)
