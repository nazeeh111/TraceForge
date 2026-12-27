"""Closed search space. Programs contain words x,y. Only the benchmark supplies guards."""

from __future__ import annotations

import random
from itertools import product

from traceforge.compiler import normalize
from traceforge.ir import Design, Rule, digest, names, parse

from .common import read, stamp, write
from .import_llvm import family

W = 5
X, Y = "x", "y"
OPS = ("add", "sub", "and", "or", "xor")
ACTIONS = (
    X,
    Y,
    0,
    ("neg", X),
    ("neg", Y),
    ("not", X),
    ("not", Y),
    ("add", X, Y),
    ("sub", X, Y),
    ("sub", Y, X),
    ("and", X, Y),
    ("or", X, Y),
    ("xor", X, Y),
    ("and", X, ("not", Y)),
    ("and", Y, ("not", X)),
    ("or", X, ("not", Y)),
    ("or", Y, ("not", X)),
    ("not", ("xor", X, Y)),
    ("not", ("or", X, Y)),
    ("not", ("and", X, Y)),
    ("shl", X, 1),
    ("shl", Y, 1),
    ("add", X, 1),
    ("sub", X, 1),
    ("add", Y, 1),
    ("sub", Y, 1),
    ("shl", X, 2),
    ("shl", Y, 2),
    ("shl", X, 3),
    ("shl", Y, 3),
    ("neg", ("shl", X, 1)),
    ("neg", ("shl", Y, 1)),
)
GUARDS = {
    "free": (),
    "disjoint": (("eq", ("and", X, Y), 0),),
    "contained": (("eq", ("and", X, Y), Y),),
    "contains": (("eq", ("and", X, Y), X),),
    **{f"stride{c}": (("eq", Y, c),) for c in (1, 3, 7, 9)},
}


def site(lhs, domain):
    key = digest([lhs, domain])[:14]
    return Design("cone_" + key, W, False, (X, Y), (("o", lhs),), GUARDS[domain])


def rule_for(d, index, w=W, signed=False):
    prefix = "r" + d.name.split("_")[1] + "a" + str(index)
    return Rule(
        prefix + ("_s" if signed else "_u") + str(w),
        w,
        signed,
        d.outputs[0][1],
        ACTIONS[index],
        d.legal,
    )


def discover():
    """Cross operators, operand forms and source contracts without accessing labels."""
    for f in OPS:
        for g in OPS:
            for base in ((g, X, Y), (g, Y, X), (g, ("not", X), Y), (g, X, ("not", Y))):
                yield (f, X, base), "free"
                yield (f, base, X), "free"
            for h in OPS:
                yield (f, (g, X, Y), (h, X, Y)), "free"
                yield (f, (g, X, Y), ("shl", (h, X, Y), 1)), "free"
            for u in ("neg", "not"):
                yield (f, (u, X), (g, X, Y)), "free"
        for u in ("neg", "not"):
            yield (f, (u, X), Y), "free"
            yield (f, X, (u, Y)), "free"
            for v in ("neg", "not"):
                yield (f, (u, X), (v, Y)), "free"
        for guard in ("disjoint", "contained", "contains"):
            yield (f, X, Y), guard
        for guard in ("stride1", "stride3", "stride7", "stride9"):
            yield (f, ("mul", X, Y), X), guard
            yield (f, X, ("mul", X, Y)), guard
            yield ("mul", X, Y), guard


def fitting(rng):
    """Random expressions of four to seven operations. No inverse-rule generation."""

    def tree(k):
        if k == 0:
            return rng.choice((X, Y))
        if rng.random() < 0.19:
            op = rng.choice(("not", "neg", "shl"))
            inner = tree(k - 1)
            return (op, inner, 1) if op == "shl" else (op, inner)
        left = rng.randrange(k)
        return (rng.choice(OPS), tree(left), tree(k - 1 - left))

    while True:
        lhs = tree(rng.randint(4, 7))
        if names(lhs) != {X, Y}:
            continue
        guard = "free" if rng.random() < 0.60 else rng.choice(list(GUARDS)[1:])
        yield lhs, guard


def families(rows):
    return {
        family(normalize(t, d.width))
        for r in rows
        for d in [Design.read(r["design"])]
        for _, t in d.outputs
    }


def rows():
    screen = read("data/screen.json")["rows"]
    protected = families(screen)
    selected = []
    seen = set()
    for t, g in discover():
        f = family(normalize(t, W))
        if f in protected or (f, g) in seen:
            continue
        seen.add((f, g))
        selected.append(record(t, g, f, "generated-crosses"))
    protected |= families(selected)
    train = []
    for t, g in fitting(random.Random(377013)):
        f = family(normalize(t, W))
        if f in protected:
            continue
        train.append(record(t, g, f, "generated-trees"))
        protected.add(f)
        if len(train) == 2048:
            break
    return train, selected


def record(t, g, f, origin):
    d = site(parse(t, W, (X, Y)), g)
    return {"origin": origin, "license": "MIT", "family": f, "domain": g, "design": d.data()}


def validate(parts):
    for split, table in parts.items():
        ids = [r["design"]["name"] for r in table]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate id in " + split)
        for r in table:
            d = Design.read(r["design"])
            if not r["license"] or not r["family"]:
                raise ValueError("missing lineage")
            if split in ("fit", "discovery"):
                if d != site(d.outputs[0][1], r["domain"]) or names(d.outputs[0][1]) != {X, Y}:
                    raise ValueError("ill-formed episode")
    for k, other in product(parts, repeat=2):
        if k >= other:
            continue
        if families(parts[k]) & families(parts[other]):
            raise ValueError("cross-split expression family")
        if {r["origin"] for r in parts[k]} & {r["origin"] for r in parts[other]}:
            raise ValueError("cross-split source")


if __name__ == "__main__":
    fit, discovery = rows()
    validate({"fit": fit, "discovery": discovery, "test": read("data/screen.json")["rows"]})
    for key, table in (("fit", fit), ("discovery", discovery)):
        write("data/" + key + ".json", {"rows": table})
        print(key, len(table), len(families(table)))
    write("data/bank.json", {"actions": ACTIONS, "contracts": GUARDS})
    inputs = ["data/" + x + ".json" for x in ("bank", "discovery", "fit", "screen")]
    write("data/split.json", stamp(inputs))
