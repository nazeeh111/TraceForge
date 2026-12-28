"""Read the follow-up evidence from disk without importing the learner, compiler or CAD flow."""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from functools import cache
from pathlib import Path
from statistics import fmean

from scripts.analyze_feedback import BANK, cost, truths
from scripts.audit import check, close, key, read, score, sealed, sha
from scripts.check_corpus import family, upstream
from scripts.check_feedback import rows

ROOT = Path("followup")
S = (11, 23, 37, 53, 71)
ARMS = ("success", "binary", "witness", "random", "uniform")
DECS = {a + "-" + str(s) for s in S for a in ARMS}


def audit_libraries(tags):
    targets = {}
    prices = {}
    source = {r["design"]["name"]: r["design"] for r in read("data/discovery.json")["rows"]}
    bad = {n: truths(d)[2] for n, d in source.items()}
    for tag in tags:
        if "+" in tag:
            left, right = tag.split("+")
            targets[tag] = targets[left] | targets[right]
            prices[tag] = prices[left] + prices[right]
            continue
        if tag == "empty":
            targets[tag] = {}
            prices[tag] = 0
            continue
        root = ROOT if tag in DECS else Path(".")
        rules = read(root / f"rules/{tag}.json")
        targets[tag] = {r["name"]: r for r in rules}
        rec = read(root / f"results/search/{tag}.json")
        prices[tag] = rec["discovery"]["cpu_s"]
        if tag not in DECS:
            continue
        arm, seed = tag.split("-")
        fit = read(root / f"results/fits/{tag}.json")
        base = read(f"results/fits/success-{seed}.json")
        for k in ("seed", "steps", "batch", "order", "torch"):
            check(fit["plan"][k] == base["plan"][k], "unpaired schedule " + tag)
        check(len(fit["losses"]) == 384 and fit["plan"]["arm"] == arm, "wrong fit")
        check(fit["sha256"] == sha(root / f"checkpoints/{tag}.safetensors"), "weights disagree")
        prepare = read(root / "results/prepare.json")
        check(fit["plan"]["source"] == prepare["labels"]["source"], "changed preparation")
        log = rows(root / f"results/search/{tag}.jsonl.gz")
        check(list(source) == [e["id"] for e in log], "missing discovery case")
        parents = []
        failures = 0
        for e in log:
            name = e["id"]
            proposed = [a["action"] for a in e["attempts"]]
            check(len(proposed) == len(set(proposed)) == 3, "wrong proposal budget")
            candidates = []
            for event in e["attempts"]:
                a = event["action"]
                discrepancy = bad[name][a]
                accepted = cost(BANK[a]) < cost(source[name]["outputs"]["o"])
                if discrepancy:
                    status = "refuted"
                    v = event["refutation"]["inputs"]
                    index = 32 * v["x"] + v["y"]
                    check((1 << index) == (discrepancy & -discrepancy), "invalid discrepancy")
                    failures += 1
                elif accepted:
                    status = "equivalent"
                    candidates.append(a)
                else:
                    status = "no_cost_drop"
                check(event["status"] == status, "unexpected proof status")
            chosen = min(candidates, key=lambda i: (cost(BANK[i]), i), default=None)
            check(e["selected"] == chosen, "selection drift")
            if chosen is not None:
                parents.append("r" + name[5:] + "a" + str(chosen) + "_u5")
        check(parents == list(rec["proof_ids"]) and failures == rec["refuted"], "wrong sources")
        cpu = fit["cost"]["cpu_s"] + prepare["cost"]["cpu_s"] + rec["proposal_and_trials"]["cpu_s"]
        admitted = []
        for parent, expected in rec["proof_ids"].items():
            proof = root / f"proofs/rules/{parent}.json"
            check(sha(proof) == expected, "unrecognized proof")
            artifact = sealed(str(proof))
            cpu += artifact["cost"]["cpu_s"]
            r = artifact["source"]
            d = source["cone_" + parent[1:15]]
            index = int(parent[16:-3])
            check(
                r["lhs"] == d["outputs"]["o"]
                and r["when"] == d["legal"]
                and r["rhs"] == BANK[index],
                "incorrect source rule",
            )
            for item in artifact["obligations"][1:]:
                if item["counterexample"] == "unsat":
                    admitted.append({**r, **{k: item[k] for k in ("name", "width", "signed")}})
        check(admitted == rules, "unadmitted rule")
        close(prices[tag], cpu)
    return targets, prices


def audit_panel(panel, original):
    manifest = read(ROOT / "reserved.json")
    check(
        panel["revision"] == manifest["revision"]
        and len(manifest["files"]) == 140
        and manifest["files"].keys() == panel["files"].keys(),
        "missing source records",
    )
    prior = set()
    for k in ("fit", "discovery", "screen", "confirmation"):
        for row in read("data/" + k + ".json")["rows"]:
            d = row["design"]
            prior.update(family(t, d["width"]) for t in d["outputs"].values())
    found = set()
    names = {}
    total = Counter()
    for path, m in manifest["files"].items():
        meta = panel["files"][path]
        check(meta["blob"] == m["blob"], "different Git input")
        for k in ("definitions", "parsed"):
            total[k] += meta[k]
        for k in ("earlier_family", "duplicate", "over_limit", "kept"):
            total[k] += len(meta[k])
        if original:
            p = original / (m["blob"] + ".ll")
            raw = p.read_bytes()
            check(
                len(raw) == m["bytes"]
                and sha(p) == meta["sha256"]
                and hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() == m["blob"],
                "wrong bytes",
            )
    check(dict(total) == panel["counts"], "file totals differ")
    check(
        total["parsed"]
        == sum(total[k] for k in ("earlier_family", "duplicate", "over_limit", "kept")),
        "unaccounted exclusion",
    )
    check(
        total["kept"] == len(panel["rows"]) == min(total["kept"] + total["over_limit"], 128),
        "wrong sample size",
    )
    ranks = []
    for r in panel["rows"]:
        d = r["design"]
        ident = family(d["outputs"]["out"], d["width"])
        check(ident not in prior | found, "overlap across partitions")
        found.add(ident)
        check(
            d["name"] not in names
            and r["origin"] == manifest["repo"]
            and r["license"] == manifest["license"],
            "invalid provenance",
        )
        check(r["rank"] == hashlib.sha256(r["family"].encode()).hexdigest(), "incorrect rank")
        ranks.append((r["rank"], d["name"]))
        names[d["name"]] = d
        meta = panel["files"][r["path"]]
        check(r["function"] in meta["kept"], "missing function")
        if original:
            upstream(r, (original / (meta["blob"] + ".ll")).read_text().splitlines())
    check(
        ranks == sorted(ranks) and panel["repeats"] == list(names)[:24], "wrong order or repeat set"
    )
    return names


def audit(original=None):
    lock = ROOT / "results/frozen.json"
    manifest = read(lock)
    tags = manifest["policies"]
    check(len(set(tags)) == len(tags) == 52 and DECS <= set(tags), "policy inventory")
    for item, h in manifest["sha256"].items():
        check(sha(item) == h, "drift " + item)
    primary = read("results/frozen.json")
    check(sha("results/frozen.json") == manifest["primary"], "wrong primary lock")
    for p, h in primary["sha256"].items():
        check(sha(p) == h, "primary drift " + p)
    libs, prices = audit_libraries(tags)
    panel_path = ROOT / "data/panel.json"
    panel = read(panel_path)
    check(panel["frozen"] == sha(lock), "panel did not follow the freeze")
    designs = audit_panel(panel, original)
    freeze = key([sha(lock), sha(panel_path)])
    routes = set()
    steps = set()

    @cache
    def job(route, name, seed):
        op = read(ROOT / f"results/routes/{route}.json")
        k = op["key"]
        check(
            key(k) == route and k["id"] == name and k["seed"] == seed and k["mhz"] == 50,
            "route mismatch",
        )
        check(key([k, op["result"], op["cost"]]) == op["seal"], "route seal")
        routes.add(route)
        return op["result"], op["cost"]["cpu_s"]

    matches = {n: sealed(str(ROOT / f"results/matches/{n}.json")) for n in designs}
    expected = {
        (t, n, s)
        for t in tags
        for n in designs
        for s in ((19, 7, 43) if n in panel["repeats"] else (19,))
    }
    scores = defaultdict(list)
    repeat = defaultdict(dict)
    with gzip.open(ROOT / "results/designs.csv.gz", "rt") as inp:
        for r in csv.DictReader(inp):
            tag, n, s = r["policy"], r["design"], int(r["route_seed"])
            expected.remove((tag, n, s))
            probe = matches[n]
            check(
                probe["freeze"] == freeze and probe["design"] == key(designs[n]), "match identity"
            )
            hit = probe["records"][tag]
            old, cpu = job(r["base_route"], n, s)
            cpu += hit["cpu_and_wall"]["cpu_s"]
            new = None
            status = hit["status"]
            if hit["status"] == "proved":
                iid = hit["step"]
                path = ROOT / f"proofs/steps/{iid}.json"
                proof = sealed(str(path))
                check(
                    iid == r["proof"] == key([freeze, designs[n], proof["proposal"]])
                    and sha(path) == hit["proof_sha256"]
                    and proof["original"] == designs[n]
                    and proof["proposal"]["rule"] == libs[tag][r["rule"]]
                    and proof["proof"]["rtl"]["status"] == "proved",
                    "step proof mismatch",
                )
                steps.add(iid)
                new, extra = job(r["trial_route"], n, s)
                cpu += extra
                status = (
                    "unmeasured"
                    if "error" in old or "error" in new
                    else "timing"
                    if min(old["fmax_mhz"], new["fmax_mhz"]) < 50
                    else "area"
                    if new["cells"] >= old["cells"]
                    else "accept"
                )
            else:
                check(
                    not r["trial_route"]
                    and not r["proof"]
                    and status in ("uncertain", "unchanged"),
                    "unknown attempt",
                )
            cells = score(old, new)
            check(status == r["status"] and int(r["saved"]) == cells, "wrong result")
            gain = 100 * cells / old["cells"] if cells else 0
            close(r["gain_pct"], gain)
            close(round(cpu, 7), r["cpu_s"])
            if s == 19:
                scores[tag].append((gain, r["rule"].rsplit("_", 1)[0], cells, cpu))
            if n in panel["repeats"]:
                repeat[tag, n][s] = status == "accept"
    check(not expected, "missing consumer case")
    check(
        routes == {p.stem for p in (ROOT / "results/routes").glob("*.json")}
        and steps == {p.stem for p in (ROOT / "proofs/steps").glob("*.json")},
        "orphan evidence",
    )
    table = {r["policy"]: r for r in csv.DictReader((ROOT / "results/summary.csv").open())}
    check(set(table) == set(tags), "wrong policy table")
    for tag, x in scores.items():
        summary = table[tag]
        useful = len({k for g, k, _, _ in x if g > 0})
        check(
            useful == int(summary["useful"])
            and sum(g > 0 for g, _, _, _ in x) == int(summary["wins"])
            and sum(r[2] for r in x) == int(summary["saved"]),
            "wrong credits",
        )
        close(summary["discovery_cpu_s"], prices[tag])
        close(summary["cpu_s"], sum(r[3] for r in x))
        close(summary["mean_pct"], fmean(r[0] for r in x))
        close(summary["useful_per_cpu_s"], useful / prices[tag] if prices[tag] else 0)
        check(
            int(summary["robust"]) == sum(all(repeat[tag, n].values()) for n in panel["repeats"]),
            "repeat mismatch",
        )
    detail = read(ROOT / "results/analysis.json")
    for arm, metrics in detail["means"].items():
        for k, v in metrics.items():
            close(v, fmean(float(table[arm + "-" + str(s)][k]) for s in S))
    return dict(
        freeze=sha(lock),
        designs=len(designs),
        families=len(designs),
        policies=len(tags),
        routes=len(routes),
        steps=len(steps),
        originals_reconstructed=len(designs) if original else 0,
        decisions=len(tags) * (len(designs) + 2 * len(panel["repeats"])),
        result="pass",
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--originals", type=Path, help="verified cache of reserved LLVM blobs")
    print(json.dumps(audit(ap.parse_args().originals), indent=2))
