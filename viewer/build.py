"""Build one offline report from the checked ledgers. No CDN or server is needed."""

import base64
import csv
import gzip
import hashlib
import html
import json
from collections import defaultdict
from pathlib import Path

OUT = Path("viewer")
ROOT = "https://github.com/nazeeh111/TraceForge/blob/5530874528ccd858f325f7e8307dbaf9094e7956/"


def read(path):
    return json.loads(Path(path).read_text())


def stringify(t):
    if not isinstance(t, list):
        return str(t)
    op, *args = t
    terms = list(map(stringify, args))
    if op in ("iflt", "ifeq"):
        return f"({terms[0]} {'<' if op == 'iflt' else '=='} {terms[1]} ? {terms[2]} : {terms[3]})"
    symbol = {
        "and": "&",
        "or": "|",
        "xor": "^",
        "add": "+",
        "sub": "−",
        "neg": "−",
        "mul": "×",
        "not": "~",
        "shl": "<<",
        "sar": ">>>",
        "shr": ">>",
        "eq": "==",
        "ne": "!=",
        "lt": "<",
        "le": "<=",
    }[op]
    if len(terms) == 1:
        return symbol + terms[0]
    return "(" + (" " + symbol + " ").join(terms) + ")"


STUDY = "https://github.com/nazeeh111/TraceForge/blob/3889a167ae0d78312546825791457553c1f38035/"


def payload(second=False):
    base = Path("followup" if second else ".")
    link = STUDY if second else ROOT
    groups = ["panel"] if second else ["screen", "confirmation"]
    cases = []
    ids = {}
    for group in groups:
        source = read(base / ("data/" + group + ".json"))
        for r in source["rows"]:
            d = r["design"]
            ids[d["name"]] = len(cases)
            url = link + "data/" + group + ".json"
            if r["origin"] == "llvm/llvm-project":
                url = (
                    "https://github.com/llvm/llvm-project/blob/"
                    + source["revision"]
                    + "/"
                    + r["path"]
                    + "#L"
                    + str(r["line"])
                )
            cases.append(
                dict(
                    id=d["name"],
                    kind="llvm" if d["name"].startswith("llvm_") else "apps",
                    w=d["width"],
                    signed=d["signed"],
                    panel=group,
                    url=url,
                    original=[k + " = " + stringify(t) for k, t in d["outputs"].items()],
                )
            )
    steps = {}
    for p in (base / "proofs/steps").glob("*.json"):
        cert = read(p)
        key = p.stem[:12]
        assert key not in steps and cert["status"] == "proved"
        m = cert["proposal"]
        rule = m["rule"]
        steps[key] = dict(
            rule=rule["name"],
            url=link + str(p),
            expression=stringify(rule["lhs"]) + " → " + stringify(rule["rhs"]),
            guard=" and ".join(map(stringify, rule["when"])) or "All inputs",
            mapping=[k + " = " + stringify(t) for k, t in m["bindings"].items()],
            target=[k + " = " + stringify(t) for k, t in cert["changed"]["outputs"].items()],
            verdicts=[
                cert["proof"]["local"]["counterexample"]["result"],
                cert["proof"]["applicability"]["violation"]["result"],
                cert["proof"]["whole"]["counterexample"]["result"],
                cert["proof"]["rtl"]["status"],
            ],
        )
    runs = defaultdict(list)
    with gzip.open(base / "results/designs.csv.gz", "rt") as f:
        for r in csv.DictReader(f):

            def num(k):
                return round(float(r[k]), 7) if r[k] else None

            runs[r["policy"]].append(
                [
                    ids[r["design"]],
                    int(r["route_seed"]),
                    int(r["before"]) if r["before"] else None,
                    int(r["after"]) if r["after"] else None,
                    num("original_mhz"),
                    num("candidate_mhz"),
                    r["status"],
                    r["proof"][:12],
                    num("cpu_s"),
                    int(r["matches"]),
                    int(r["inapplicable"]),
                ]
            )
    n, methods = (128, 52) if second else (181, 42)
    assert (
        len(cases) == n and len(runs) == methods and all(len(rs) == n + 48 for rs in runs.values())
    )
    budget = {}
    for r in csv.DictReader((base / "results/summary.csv").open()):
        if second or r["group"] == "all":
            budget[r["policy"]] = [int(r["source_rules"]), float(r["discovery_cpu_s"])]
    controls = read(base / "results/analysis.json")
    if second:
        controls = {"all": {"arms": controls["means"]}}
    compare = {
        g: {
            k: [r["source_rules"], r["useful_per_cpu_s"], r["mean_pct"]]
            for k, r in v["arms"].items()
        }
        for g, v in controls.items()
        if "arms" in v
    }
    assert runs.keys() == budget.keys()
    return dict(
        cases=cases,
        steps=steps,
        runs=runs,
        budget=budget,
        expected=compare,
        second=second,
        archive=link.rstrip("/").replace("/blob/", "/tree/"),
    )


def render():
    htmltext = (OUT / "layout.html").read_text()
    for alias, font, expected in (
        ("GEIST", "Geist", "71dab8bedba3bfef5dccd7875ed05cac44c7345d"),
        ("MONO", "GeistMono", "d9d3833a0a0c6d91f4c17d05cfe4549cc6d80115"),
    ):
        data = (OUT / "assets" / (font + ".woff2")).read_bytes()
        assert hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() == expected
        htmltext = htmltext.replace("@@" + alias + "@@", base64.b64encode(data).decode())
    values = {
        "STYLE": (OUT / "style.css").read_text(),
        "SCRIPT": (OUT / "viewer.js").read_text(),
        "NOTICE": html.escape(Path("notices/Geist-OFL.txt").read_text()),
        "DATA": json.dumps(
            {"primary": payload(), "followup": payload(True)},
            separators=(",", ":"),
            sort_keys=True,
            allow_nan=False,
        ).replace("<", "\\u003c"),
    }
    for k, t in values.items():
        htmltext = htmltext.replace("@@" + k + "@@", t)
    assert "@@" not in htmltext
    return htmltext


if __name__ == "__main__":
    out = OUT / "index.html"
    out.write_text(render())
    print(out, out.stat().st_size)
