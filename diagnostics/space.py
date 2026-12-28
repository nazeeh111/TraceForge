"""Enumerate every legal one-step implementation in the fixed discovery space.

This post hoc bound permits a different best choice for every design and site.
It is not a deployable selection policy. The measurements in both studies are read-only.
"""

from __future__ import annotations

import argparse
import csv
import gzip
from collections import Counter
from dataclasses import replace
from pathlib import Path
from statistics import fmean

from followup.lock import check
from scripts.analyze_feedback import BANK, cost, truths
from scripts.check_feedback import rows
from scripts.check_rules import audit
from study.common import Clock, atomic, read, sha, stamp, write
from study.evaluate import stable
from study.grammar import families, rule_for
from study.measure import MAIN, make_key, measure_one, versions
from study.recheck import route_record
from study.report import csv_bytes
from traceforge.compiler import proposals, verify_step
from traceforge.ir import Design, Rule, digest, require, subst
from traceforge.proof import Query
from traceforge.semantics import evaluate

PANELS = {
    "primary": ("data/screen.json", "data/confirmation.json"),
    "followup": ("followup/data/panel.json",),
}
OUT = Path("diagnostics")
TYPES = [(w, sign) for w in (8, 16, 32) for sign in (False, True)]


def all_rules():
    log = rows("results/search/full.jsonl.gz")
    tasks = read("data/discovery.json")["rows"]
    result = []
    sources = []
    for r, record in zip(tasks, log, strict=True):
        data = r["design"]
        require(record["id"] == data["name"], "source drift")
        d = Design.read(data)
        _, _, errors = truths(data)
        for index, problem in enumerate(errors):
            if problem or cost(BANK[index]) >= cost(data["outputs"]["o"]):
                continue
            a = rule_for(d, index)
            sources.append(a)
            require(
                any(
                    e["status"] == "equivalent" and e["action"] == index for e in record["attempts"]
                ),
                "unconfirmed replacement",
            )
            for w, s in TYPES:
                target = replace(a, width=w, signed=s, name=a.name + ("_s" if s else "_u") + str(w))
                result.append(Rule.read(target.data()))
    require(
        len(sources) == 102 and len({r.name for r in result}) == 612, "candidate universe changed"
    )
    return sources, result


def step(record, d, p, fp):
    path = record / (digest([fp, d.data(), p.data()]) + ".json")
    if path.exists():
        old = stable(path)
        require(
            digest([old["freeze"], old["original"], old["proposal"]]) == path.stem,
            "wrong site record",
        )
        return path.stem, old
    clock = Clock()
    typed = p.rule
    q = Query(d.width, d.signed, d.inputs)
    guard = tuple(subst(t, p.bindings) for t in typed.when)
    require(not d.legal, "this audit requires full-domain callers")
    obj = dict(freeze=fp, original=d.data(), proposal=p.data())
    if guard:
        test = q.ask(f"(not {q.domain(guard)})", witness=True)
        if test["result"] == "sat":
            require(
                not all(evaluate(t, test["inputs"], d.width, d.signed) for t in guard),
                "inconsistent guard counterexample",
            )
            obj.update(status="inapplicable", violation=test["inputs"])
    if "status" not in obj:
        new, evidence = verify_step(d, p)
        obj.update(status="proved", changed=new.data(), proof=evidence)
    obj.update(cost=clock.elapsed())
    write(path, {**obj, "seal": digest(obj)})
    return path.stem, stable(path)


def measured(d, flow, out, source):
    key = make_key(d, MAIN, flow)
    name = digest(key) + ".json"
    original = source / "results/routes" / name
    if original.exists():
        file = original
        reused = True
    else:
        where = out / "routes"
        measure_one((d.data(), MAIN, flow, where))
        file = where / name
        reused = False
    result = route_record(file)["result"]
    require("error" not in result or result.get("kind") == "no_path", "uncertain tool result")
    return dict(key=name[:-5], reused=reused, **result)


def score(b, a):
    if not (b.get("meets") and a.get("meets")):
        return 0.0
    return max(0.0, 100 * (b["cells"] - a["cells"]) / b["cells"])


def analyze(group, panels, rules, flow, fp, out):
    stats = Counter()
    ledger = []
    table = []
    root = Path("." if group == "primary" else "followup")
    routes = {}

    def route(d):
        ident = digest(d.data())
        if ident not in routes:
            routes[ident] = measured(d, flow, out, root)
        return routes[ident]

    for file in panels:
        for row in read(file)["rows"]:
            d = Design.read(row["design"])
            original = route(d)
            require(original["reused"], "missing baseline")
            options = proposals(d, rules)
            implementations = {}
            max_gain = 0.0
            ids = []
            for p in options:
                sid, obs = step(out / "sites", d, p, fp)
                ids.append(sid)
                stats[obs["status"]] += 1
                if obs["status"] == "proved":
                    altered = Design.read(obs["changed"])
                    trial = route(altered)
                    gain = score(original, trial)
                    implementations[sid] = dict(route=trial["key"], gain_pct=gain)
                    max_gain = max(max_gain, gain)
            stats["matched_designs"] += int(bool(ids))
            stats["applicable_designs"] += int(bool(implementations))
            stats["profitable_designs"] += int(max_gain > 0)
            table.append(
                dict(
                    name=d.name,
                    base=original["key"],
                    syntactic=len(ids),
                    eligible=len(implementations),
                    best_pct=max_gain,
                )
            )
            ledger.append(dict(design=d.name, sites=ids, implementations=implementations))
            if len(table) % 24 == 0:
                print(group, len(table), dict(stats), flush=True)
    stats["designs"] = len(table)
    stats["candidate_implementations"] = len(routes) - len(table)
    stats["new_routes"] = sum(not r["reused"] for r in routes.values())
    # A missing clock is a mandatory keep under the original objective.
    stats["no_clock"] = sum(r.get("kind") == "no_path" for r in routes.values())
    with gzip.open(root / "results/designs.csv.gz", "rt") as src:
        observed = [r for r in csv.DictReader(src) if r["route_seed"] == "19"]
    ceiling = {r["name"]: r["best_pct"] for r in table}
    for r in observed:
        if "expert" not in r["policy"]:
            require(
                float(r["gain_pct"]) <= ceiling[r["design"]] + 1e-8,
                "empirical result exceeds bound",
            )
    write(out / (group + ".json"), {"sites": ledger, "measurements": routes})
    atomic(out / (group + ".csv"), csv_bytes(table))
    return dict(
        counts=dict(stats),
        upper_mean_pct=fmean(ceiling.values()),
        no_worse_than_full_bank=all(
            float(r["gain_pct"]) <= ceiling[r["design"]] + 1e-8
            for r in observed
            if r["policy"] == "full"
        ),
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=OUT)
    out = ap.parse_args().out
    require(out == OUT or Path(".work").resolve() in out.resolve().parents, "unexpected output")
    lock = check()
    cp = out / "rules.json"
    sources, rules = all_rules()
    candidates = [r.data() for r in sources + rules]
    if cp.exists():
        require(digest(read(cp)) == digest(candidates), "different candidate set")
    else:
        write(cp, candidates)
    proof = audit(read(cp))
    print(proof, flush=True)
    flow = dict(
        versions=versions(), sources=stamp(["src/traceforge/rtl.py", "src/traceforge/proof.py"])
    )
    require(flow == read(next(Path("results/routes").glob("*.json")))["key"]["flow"], "wrong tools")
    fp = digest(
        [lock, sha(cp), sha(__file__), [sha(p) for paths in PANELS.values() for p in paths]]
    )
    groups = {g: analyze(g, files, rules, flow, fp, out) for g, files in PANELS.items()}
    needle = {
        "design": {
            "name": "subtraction",
            "inputs": ["x", "y"],
            "width": 5,
            "signed": False,
            "overflow": "wrap",
            "outputs": {"o": ["sub", "x", "y"]},
            "legal": [],
        }
    }
    shape = families([needle])
    excluded = [
        r["design"]["name"] for r in read("data/screen.json")["rows"] if families([r]) & shape
    ]
    require(
        excluded and not shape & families(read("data/discovery.json")["rows"]), "split mismatch"
    )
    require(check() == lock, "policies changed")
    result = dict(
        frozen=fp,
        study=lock,
        source_choices=len(sources),
        instances=len(rules),
        cvc5=proof,
        subtraction_excluded_by=excluded,
        **groups,
    )
    write(out / "bounds.json", result)
    print(groups, flush=True)


if __name__ == "__main__":
    main()
