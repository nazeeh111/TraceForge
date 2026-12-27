"""Apply frozen rule libraries without loading any model. Persist verified effects at each stage."""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

from traceforge.compiler import may_apply, proposals, verify_step
from traceforge.ir import Design, Invalid, digest, require

from .common import Clock, read, sha, write
from .freeze import CONSUMERS, check, policies
from .measure import batch

PANELS = ("screen", "confirmation")
MATCH = Path("results/matches")
STEPS = Path("proofs/steps")


def panel(name):
    table = read(f"data/{name}.json")
    if name == "confirmation":
        require(table["frozen"] == sha("results/frozen.json"), "confirmation not from this freeze")
    return table["rows"]


def stamp(obj):
    return {**obj, "seal": digest(obj)}


def stable(path):
    obj = read(path)
    seal = obj.pop("seal")
    require(digest(obj) == seal, "damaged checkpoint " + str(path))
    return obj


def cost_sum(*costs):
    return {k: round(sum(c[k] for c in costs), 7) for k in ("cpu_s", "wall_s")}


def certificate(d, hit, key):
    """Memoize an exact (original, proposal, compiler) triple; no trust in a mere status bit."""
    id_ = digest([key, d.data(), hit.data()])
    path = STEPS / (id_ + ".json")
    if path.exists():
        item = stable(path)
        require(
            digest([item["freeze"], item["original"], item["proposal"]]) == id_,
            "wrong step identity",
        )
        return id_, item
    clock = Clock()
    try:
        changed, proof = verify_step(d, hit)
        result = {"status": "proved", "changed": changed.data(), "proof": proof}
    except (Invalid, ValueError, KeyError, OSError, subprocess.SubprocessError) as e:
        result = {"status": "uncertain", "error": type(e).__name__}
        write(".work/step-errors/" + id_ + ".json", {"error": str(e)})
    item = dict(freeze=key, original=d.data(), proposal=hit.data(), cost=clock.elapsed(), **result)
    write(path, stamp(item))
    return id_, item


def assess(d, libs, key):
    path = MATCH / (d.name + ".json")
    if path.exists():
        previous = stable(path)
        require(
            previous["freeze"] == key
            and previous["design"] == digest(d.data())
            and list(previous["records"]) == list(CONSUMERS),
            "wrong resume state",
        )
        for rec in previous["records"].values():
            if rec.get("step"):
                p = STEPS / (rec["step"] + ".json")
                require(sha(p) == rec["proof_sha256"], "changed step record")
                stable(p)
        return previous
    # Equivalent guard instances and exact step checks can be shared across
    # methods, with the full CPU of that check charged on every hit.
    guard_cache = {}
    records = {}
    for tag in CONSUMERS:
        start = Clock()
        hits = proposals(d, libs[tag])
        costs = [start.elapsed()]
        rec = {"matches": len(hits), "inapplicable": 0, "status": "unchanged"}
        for prop in hits:
            cid = digest([prop.rule.when, prop.bindings])
            if cid not in guard_cache:
                c = Clock()
                try:
                    value = may_apply(d, prop)
                except (Invalid, OSError, subprocess.SubprocessError):
                    value = None
                guard_cache[cid] = (value, c.elapsed())
            value, cost = guard_cache[cid]
            costs.append(cost)
            if value is None:
                rec["status"] = "uncertain"
                break
            if not value:
                rec["inapplicable"] += 1
                continue
            ident, cert = certificate(d, prop, key)
            costs.append(cert["cost"])
            rec.update(
                status=cert["status"],
                step=ident,
                proof_sha256=sha(STEPS / (ident + ".json")),
                rule=prop.rule.name,
            )
            break
        rec["cpu_and_wall"] = cost_sum(*costs)
        records[tag] = rec
    obj = dict(freeze=key, design=digest(d.data()), records=records)
    write(path, stamp(obj))
    return obj


def measure(panels, workers):
    key = check()
    libs = policies()
    implementations = {}
    for group in panels:
        for i, row in enumerate(panel(group)):
            d = Design.read(row["design"])
            implementations[digest(d.data())] = d.data()
            item = assess(d, libs, key)
            for ident in {r["step"] for r in item["records"].values() if r["status"] == "proved"}:
                data = stable(STEPS / (ident + ".json"))["changed"]
                implementations[digest(data)] = data
            print(group, i, d.name, len(implementations), flush=True)
    require(check() == key, "frozen inputs changed")
    batch(list(implementations.values()), workers=workers)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--panels", nargs="+", choices=PANELS, default=PANELS)
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()
    measure(args.panels, args.workers)
