"""Independent finite-space coverage check, with no implementation or training imports."""

from __future__ import annotations

import csv
import gzip
import json
from collections import Counter
from itertools import product
from pathlib import Path
from statistics import fmean

from scripts.analyze_feedback import BANK, cost, truths
from scripts.audit import check, close, key, read, score, sealed
from scripts.check_steps import bind, site, solve

HERE = Path("diagnostics")
COMMUTES = {"add", "and", "or", "mul", "xor"}


def norm(t, w):
    if not isinstance(t, list):
        return t
    op = t[0]
    terms = [norm(x, w) for x in t[1:]]
    if op == "sub" and terms[0] == 0:
        return ["neg", terms[1]]
    if op == "xor" and 2**w - 1 in terms:
        terms.remove(2**w - 1)
        return ["not", terms[0]]
    return [op, *terms]


def walk(t, path=()):
    if isinstance(t, list):
        yield path, t
        for i, x in enumerate(t[1:], 1):
            yield from walk(x, (*path, i))


def solutions(pattern, subject, bound):
    """Backtrack on pairs of arguments at the current node, preserving repeated variables."""
    if isinstance(pattern, str):
        if pattern not in bound or bound[pattern] == subject:
            yield {**bound, pattern: subject}
        return
    if type(pattern) is int:
        if subject == pattern:
            yield bound
        return
    if not isinstance(subject, list) or pattern[0] != subject[0]:
        return
    args = subject[1:]
    for order in [args, args[::-1]] if pattern[0] in COMMUTES else [args]:
        partial = [bound]
        for term, actual in zip(pattern[1:], order, strict=True):
            partial = [new for d in partial for new in solutions(term, actual, d)]
        yield from partial


def possibilities(d, library):
    w = d["width"]
    seen = set()
    for port, out in d["outputs"].items():
        for path, node in walk(out):
            sub = norm(node, w)
            for r in library[w, d["signed"]]:
                for binding in solutions(norm(r["lhs"], w), sub, {}):
                    expr = bind(r["rhs"], binding)
                    if expr != node:
                        seen.add(key([r["name"], port, path, binding, expr]))
    return seen


def inventory():
    expected = {}
    for task in read("data/discovery.json")["rows"]:
        d = task["design"]
        _, _, errors = truths(d)
        for i, wrong in enumerate(errors):
            if wrong or cost(BANK[i]) >= cost(d["outputs"]["o"]):
                continue
            n = "r" + d["name"][5:] + f"a{i}_u5"
            src = dict(
                name=n,
                width=5,
                signed=False,
                overflow="wrap",
                lhs=d["outputs"]["o"],
                rhs=BANK[i],
                when=d["legal"],
            )
            expected[n] = src
            for w, s in product((8, 16, 32), (False, True)):
                typed = n + ("_s" if s else "_u") + str(w)
                expected[typed] = {**src, "name": typed, "width": w, "signed": s}
    observed = read(HERE / "rules.json")
    check(
        len(observed) == len(expected) == 714 and {r["name"]: r for r in observed} == expected,
        "candidate set mismatch",
    )
    library = {}
    for r in observed:
        library.setdefault((r["width"], r["signed"]), []).append(r)
    return expected, library


def value(t, env, w):
    if type(t) is str:
        return env[t]
    if type(t) is int:
        return t
    op = t[0]
    a = value(t[1], env, w)
    m = (1 << w) - 1
    if op == "neg":
        return (-a) & m
    if op == "not":
        return a ^ m
    b = value(t[2], env, w)
    if op == "shl":
        return (a << b) & m
    if op == "shr":
        return a >> b
    if op == "sar":
        return ((a - (1 << w) if a >> (w - 1) else a) >> b) & m
    if op == "iflt" or op == "ifeq":
        # Every guard in this corpus is an equality of words. Signed branch
        # selection would need the caller's order, so reject it if encountered.
        check(op == "ifeq", "unsupported branch inside a witness")
        return value(t[3] if a == b else t[4], env, w)
    return {
        "add": a + b,
        "sub": a - b,
        "mul": a * b,
        "and": a & b,
        "or": a | b,
        "xor": a ^ b,
        "eq": int(a == b),
    }[op] & m


def job(data, measurements, root):
    h = key(data)
    m = measurements[h]
    path = (root / "results/routes" if m["reused"] else HERE / "routes") / (m["key"] + ".json")
    row = read(str(path))
    k, obs = row["key"], row["result"]
    check(
        m["key"] == key(k)
        and row["seal"] == key([k, obs, row["cost"]])
        and k["id"] == data["name"]
        and k["seed"] == 19
        and k["mhz"] == 50,
        "wrong route",
    )
    check({**obs, "reused": m["reused"], "key": m["key"]} == m, "measurement mismatch")
    check("error" not in obs or obs.get("kind") == "no_path", "inconclusive endpoint")
    if "error" not in obs:
        check(
            obs["harness_sha256"] == k["sha256"]
            and obs["mhz"] == 50
            and obs["seed"] == 19
            and obs["meets"] == (obs["fmax_mhz"] >= 50),
            "wrong route endpoint",
        )
    return obs


def panel(label, designs, root, rules, library, bounds):
    disk = read(HERE / (label + ".json"))
    with gzip.open(root / "results/designs.csv.gz", "rt") as f:
        full = {
            r["design"]: float(r["gain_pct"])
            for r in csv.DictReader(f)
            if r["policy"] == "full" and r["route_seed"] == "19"
        }
    counts = Counter()
    upper = []
    formulas = []
    for sample, subject in zip(disk["sites"], designs, strict=True):
        d = subject["design"]
        check(d["name"] == sample["design"], "wrong target")
        options = possibilities(d, library)
        check(len(options) == len(sample["sites"]), "candidate count mismatch for " + d["name"])
        base = job(d, disk["measurements"], root)
        best = 0.0
        verified = set()
        for ident in sample["sites"]:
            cert = sealed(str(HERE / "sites" / (ident + ".json")))
            p = cert["proposal"]
            r = p["rule"]
            check(
                rules[r["name"]] == r
                and cert["original"] == d
                and ident == key([bounds["frozen"], d, p]),
                "altered candidate record",
            )
            options.remove(key([r["name"], p["port"], p["path"], p["bindings"], p["replacement"]]))
            counts[cert["status"]] += 1
            if cert["status"] == "inapplicable":
                env = cert["violation"]
                check(
                    set(env) == set(d["inputs"])
                    and not d["legal"]
                    and all(0 <= v < 2 ** d["width"] for v in env.values()),
                    "illegal counterexample",
                )
                check(
                    any(not value(bind(g, p["bindings"]), env, d["width"]) for g in r["when"]),
                    "proposed guard counterexample fails",
                )
                continue
            check(
                cert["status"] == "proved" and cert["proof"]["rtl"]["status"] == "proved",
                "uncertain",
            )
            verified.add(ident)
            formulas.append(site(d, p, cert["changed"]))
            trial = job(cert["changed"], disk["measurements"], root)
            cells = score(base, trial)
            saving = 100 * cells / base["cells"] if cells else 0.0
            close(sample["implementations"][ident]["gain_pct"], saving)
            best = max(best, saving)
        check(not options and verified == sample["implementations"].keys(), "missed implementation")
        close(full[d["name"]], best)
        upper.append(best)
    for j in range(0, len(formulas), 12):
        batch = formulas[j : j + 12]
        status, _ = solve(batch)
        check(status == ["unsat"] * len(batch), "failed occurrence proof")
    actual = bounds[label]
    close(actual["upper_mean_pct"], fmean(upper))
    check(
        sum(v > 0 for v in upper) == actual["counts"]["profitable_designs"], "incorrect upper count"
    )
    return dict(
        designs=len(upper),
        **counts,
        possible_wins=sum(v > 0 for v in upper),
        mean_upper_pct=fmean(upper),
    )


if __name__ == "__main__":
    rules, library = inventory()
    bounds = read(HERE / "bounds.json")
    print(
        json.dumps(
            {
                "typed_candidates": len(rules) - 102,
                "primary": panel(
                    "primary",
                    read("data/screen.json")["rows"] + read("data/confirmation.json")["rows"],
                    Path("."),
                    rules,
                    library,
                    bounds,
                ),
                "followup": panel(
                    "followup",
                    read("followup/data/panel.json")["rows"],
                    Path("followup"),
                    rules,
                    library,
                    bounds,
                ),
            },
            indent=2,
        )
    )
