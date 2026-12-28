#!/usr/bin/env python3
"""Independent reader of serialized evidence. Uses only the standard library.

Check the frozen inputs, paired training, discovery admissions, every deployment
and all published means. This is data validation, not an alternative SAT solver.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import math
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from statistics import mean

SEEDS = [11, 23, 37, 53, 71]
NEURAL = ["success", "binary", "witness", "random"]
LEARNED = NEURAL + ["forest", "boost"]
FIXED = ["expert", "cheap", "full", "simulate", "cegis", "unfitted"]
POLICIES = FIXED + [f"{a}-{s}" for s in SEEDS for a in LEARNED]
ALL = ["empty", *POLICIES, *["expert+witness-" + str(s) for s in SEEDS]]


def check(test, why):
    if not test:
        raise ValueError(why)


def close(x, y):
    check(math.isfinite(float(x)) and abs(float(x) - float(y)) < 1e-8, f"{x} vs {y}")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def key(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


@lru_cache(maxsize=None)
def read(path):
    return json.loads(Path(path).read_bytes())


def release():
    lock = read("results/frozen.json")
    check(lock["tags"] == POLICIES, "unexpected rule collections")
    for p, h in lock["sha256"].items():
        check(Path(p).is_file() and sha(p) == h, "frozen input " + p)
    for s in SEEDS:
        plans = []
        for a in NEURAL:
            tag = f"{a}-{s}"
            report = read(f"results/fits/{tag}.json")
            plan = dict(report["plan"])
            check(
                plan.pop("arm") == a
                and plan["seed"] == s
                and plan["batch"] == 64
                and plan["steps"] == len(report["losses"]) == 384,
                "unpaired budget",
            )
            check(
                report["sha256"] == sha("checkpoints/" + tag + ".safetensors"),
                "checkpoint mismatch",
            )
            plans.append(key(plan))
        check(len(set(plans)) == 1, "unpaired model, data or order")
    return sha("results/frozen.json")


def programs():
    bank = read("data/bank.json")["actions"]
    ds = {r["design"]["name"]: r["design"] for r in read("data/discovery.json")["rows"]}
    result = {}
    for tag in POLICIES:
        summary = read(f"results/search/{tag}.json")
        rules = read(f"rules/{tag}.json")
        check(
            sha(f"rules/{tag}.json") == summary["library"]
            and sha(f"results/search/{tag}.jsonl.gz") == summary["attempts"],
            "changed policy",
        )
        ids = {}
        with gzip.open(f"results/search/{tag}.jsonl.gz", "rt") as g:
            log = list(map(json.loads, g))
        if tag != "expert":
            check([x["id"] for x in log] == list(ds), "dropped source tasks")
            checks = 0
            failures = 0
            for x in log:
                original = ds[x["id"]]
                attempts = x["attempts"]
                k = 32 if tag == "full" else 3
                check(len({a["action"] for a in attempts}) == len(attempts) == k, "budget mismatch")
                checks += k
                failures += sum(a["status"] == "refuted" for a in attempts)
                ok = [a["action"] for a in attempts if a["status"] == "equivalent"]
                a = x["selected"]
                check((a in ok if ok else a is None), "invalid selection")
                if a is not None:
                    title = "r" + x["id"].split("_")[1] + f"a{a}_u5"
                    ids[title] = (original["outputs"]["o"], bank[a], original["legal"])
            check(
                set(ids) == set(summary["proof_ids"])
                and checks == summary["slots"]
                and failures == summary["refuted"],
                "source or price drift",
            )
        check(summary["source_rules"] == len(summary["proof_ids"]), "bad source count")
        expected = []
        cert_cpu = 0.0
        for ident, h in summary["proof_ids"].items():
            path = f"proofs/rules/{ident}.json"
            check(sha(path) == h, "rule certificate drift")
            proof = read(path)
            cert_cpu += proof["cost"]["cpu_s"]
            rule = proof["source"]
            if ids:
                check(ids[ident] == (rule["lhs"], rule["rhs"], rule["when"]), "wrong parent")
            checks = proof["obligations"]
            check(
                len(checks) == 7
                and checks[0]["counterexample"] == "unsat"
                and all(r["domain"] == "sat" for r in checks),
                "missing source proof",
            )
            for typed in checks[1:]:
                if typed["counterexample"] != "unsat":
                    continue
                expected.append({**rule, **{k: typed[k] for k in ("width", "signed", "name")}})
        check(rules == expected and len(rules) == summary["typed_rules"], "wrong library")
        close(summary["certification"]["cpu_s"], cert_cpu)
        close(
            summary["discovery"]["cpu_s"],
            sum(
                summary[k]["cpu_s"]
                for k in ("certification", "proposal_and_trials", "fit_and_labels")
            ),
        )
        result[tag] = {r["name"]: r for r in rules}
    result["empty"] = {}
    for tag in ALL:
        if "+" in tag:
            a, b = tag.split("+")
            result[tag] = result[a] | result[b]
    return result


def score(before, after):
    # Direct implementation of the criterion independent of the optimizer.
    if after is None:
        return 0
    if "error" in before or "error" in after:
        return 0
    check(
        before["seed"] == after["seed"] and before["mhz"] == after["mhz"] == 50, "target mismatch"
    )
    if min(before["fmax_mhz"], after["fmax_mhz"]) < 50:
        return 0
    return max(0, before["cells"] - after["cells"])


def route(identifier, design, seed):
    data = read(f"results/routes/{identifier}.json")
    k = data["key"]
    obs = data["result"]
    check(
        key(k) == identifier and k["seed"] == seed and k["id"] == design and k["mhz"] == 50,
        "route identity",
    )
    check(data["seal"] == key([k, obs, data["cost"]]), "route integrity")
    if "error" not in obs:
        check(
            obs["harness_sha256"] == k["sha256"]
            and obs["seed"] == seed
            and obs["mhz"] == 50
            and obs["meets"] == (obs["fmax_mhz"] >= 50)
            and obs["cells"] > 0,
            "route contract",
        )
    return data


def sealed(path):
    data = read(path).copy()
    check(data.pop("seal") == key(data), "seal mismatch " + path)
    return data


def main():
    freeze = release()
    libraries = programs()
    with gzip.open("results/designs.csv.gz", "rt") as f:
        details = list(csv.DictReader(f))
    designs = {}
    for split in ("screen", "confirmation"):
        table = read("data/" + split + ".json")
        if split == "confirmation":
            check(table["frozen"] == freeze, "unfrozen confirmation")
        for case in table["rows"]:
            name = case["design"]["name"]
            check(name not in designs, "duplicate case")
            designs[name] = (split, case)
    check(len(designs) == 181, "panel size changed")
    repeat = set()
    keys = set()
    expected = {}
    used_routes = set()
    used_steps = set()
    for row in details:
        tag, name, seed = row["policy"], row["design"], int(row["route_seed"])
        index = (tag, name, seed)
        check(index not in keys and tag in ALL and seed in (19, 7, 43), "duplicate trial")
        keys.add(index)
        if seed != 19:
            repeat.add(name)
        group, source = designs[name]
        check(
            row["panel"] == group
            and row["family"] == source["family"]
            and row["origin"] == source["origin"],
            "misclassified trial",
        )
        match = sealed("results/matches/" + name + ".json")
        check(
            match["freeze"] == freeze and match["design"] == key(source["design"]),
            "incomplete match",
        )
        outcome = match["records"][tag]
        before = route(row["base_route"], name, seed)
        used_routes.add(row["base_route"])
        after = None
        charges = [before["cost"], outcome["cpu_and_wall"]]
        if row["proof"]:
            ident = row["proof"]
            used_steps.add(ident)
            path = "proofs/steps/" + ident + ".json"
            step = sealed(path)
            check(
                step["freeze"] == freeze
                and step["original"] == source["design"]
                and step["proposal"]["rule"] == libraries[tag][row["rule"]]
                and key([freeze, step["original"], step["proposal"]]) == ident,
                "mismatched certificate",
            )
            check(
                step["status"] == "proved"
                and sha(path) == outcome["proof_sha256"]
                and step["proof"]["rtl"]["status"] == "proved"
                and step["proof"]["whole"]["counterexample"]["result"] == "unsat",
                "unproved transfer",
            )
            check(
                ident == outcome["step"] and row["pattern"] == row["rule"].rsplit("_", 1)[0],
                "wrong pattern",
            )
            after = route(row["trial_route"], name, seed)
            used_routes.add(row["trial_route"])
            charges.append(after["cost"])
        else:
            check(row["trial_route"] == "" and outcome["status"] == "unchanged", "omitted attempt")
        for unit in ("cpu_s", "wall_s"):
            close(row[unit], sum(c[unit] for c in charges))
        cells = score(before["result"], None if after is None else after["result"])
        check(
            int(row["saved"]) == cells and (row["status"] == "accept") == bool(cells),
            "gate mismatch",
        )
        pct = 100 * cells / before["result"]["cells"] if cells else 0
        close(row["gain_pct"], pct)
        expected[index] = (cells, pct, row["pattern"])
    check(
        len(repeat) == 24
        and keys
        == {
            (tag, n, s)
            for tag in ALL
            for n in designs
            for s in ([19, 7, 43] if n in repeat else [19])
        },
        "missing design or repeat",
    )
    for sub, used in (("results/routes", used_routes), ("proofs/steps", used_steps)):
        check(used == {p.stem for p in Path(sub).glob("*.json")}, "orphaned evidence")
    with open("results/repeats.csv") as f:
        for row in csv.DictReader(f):
            tag = row["policy"]
            won = {n for n in repeat if expected[tag, n, 19][0]}
            survivors = sorted(n for n in won if expected[tag, n, 7][0] and expected[tag, n, 43][0])
            check(
                len(won) == int(row["main_wins"]) and survivors == row["survivors"].split(),
                "unstable route",
            )
    results = read("results/analysis.json")
    tables = defaultdict(dict)
    with open("results/summary.csv") as f:
        for row in csv.DictReader(f):
            tag, g = row["policy"], row["group"]
            names = [
                n
                for n, (panel, r) in designs.items()
                if g in ("all", panel)
                or (g == "llvm" and r["origin"] == "llvm/llvm-project")
                or (g == "apps" and r["origin"] == "authored-applications")
            ]
            obs = [expected[tag, n, 19] for n in names]
            useful = {p for c, _, p in obs if c}
            close(row["designs"], len(names))
            close(row["mean_pct"], mean(v[1] for v in obs))
            close(row["saved"], sum(v[0] for v in obs))
            close(row["wins"], sum(v[0] > 0 for v in obs))
            close(row["useful"], len(useful))
            fam = defaultdict(list)
            for n in names:
                fam[designs[n][1]["family"]].append(expected[tag, n, 19][1])
            close(row["family_pct"], mean(map(mean, fam.values())))
            close(
                row["useful_per_cpu_s"],
                len(useful) / float(row["discovery_cpu_s"]) if useful else 0,
            )
            tables[g][tag] = row
    for g, table in tables.items():
        check(set(table) == set(ALL), "missing comparison")
        for arm in [*LEARNED, "expert+witness"]:
            for k, v in results[g]["arms"][arm].items():
                close(v, mean(float(table[f"{arm}-{s}"][k]) for s in SEEDS))
    rec = read("results/recovery.json")
    check(
        rec["plan"]["freeze"] == freeze
        and rec["plan"]["rows"] == sha("results/designs.csv.gz")
        and key(rec["records"]) == rec["seal"],
        "changed recovery ledger",
    )
    for t, r in rec["records"].items():
        close(tables["all"][t]["wins"], r["hits"])
        if r["hits"]:
            check(
                math.ceil(r["inclusive_cpu_s"] / r["median_delta_cpu_s"]) == r["uses"],
                "recovery mismatch",
            )
        else:
            check(r["uses"] is None, "false recovery")
    print(
        json.dumps(
            dict(
                freeze=freeze,
                designs=len(designs),
                methods=len(ALL),
                decisions=len(details),
                routes=len(used_routes),
                steps=len(used_steps),
                repeats=len(repeat),
                result="pass",
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
