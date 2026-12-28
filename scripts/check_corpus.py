#!/usr/bin/env python3
"""Check all partition boundaries independently of the generator and LLVM importer."""

import argparse
import hashlib
import itertools
import json
import re
from pathlib import Path

REV = "b2a99071d764f2f65aa5b4e0bac0e7fae0b8ba47"
BASE = "llvm/test/Transforms/InstCombine"
COMMUTES = {"or", "xor", "and", "mul", "add"}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(Path(path).read_text())


def sha(file):
    return hashlib.sha256(Path(file).read_bytes()).hexdigest()


def family(expr, width):
    """Erase word width, alpha-convert inputs, canonicalize and sort commutative nodes."""
    variables = set()

    def collect(t):
        if isinstance(t, list):
            for part in t[1:]:
                collect(part)
        elif isinstance(t, str):
            variables.add(t)

    collect(expr)
    allbits = (1 << width) - 1

    def encode(t, order):
        if type(t) is int:
            return f"#{t}"
        if isinstance(t, str):
            return str(order.index(t))
        op, *children = t
        if op == "sub" and children[0] == 0:
            op, children = "neg", [children[1]]
        if op == "xor" and allbits in children:
            op = "not"
            children.remove(allbits)
        terms = [encode(child, order) for child in children]
        if op in COMMUTES:
            terms.sort()
        return op + "(" + ",".join(terms) + ")"

    return min(encode(expr, p) for p in itertools.permutations(variables))


def upstream(row, lines):
    """Interpret the named straight-line source as symbolic words using an SSA environment."""
    d = row["design"]
    width = d["width"]
    typ = "i" + str(width)
    i = row["line"] - 1
    header = f"define {typ} @{row['function']}("
    check(lines[i].startswith(header) and lines[i].endswith(") {"), "source header")
    args = lines[i][len(header) : -3].split(", ")
    check(all(a.startswith(typ + " %") for a in args), "typed arguments")
    env = dict(zip([a.split()[1] for a in args], d["inputs"], strict=True))
    check(len(env) == len(args), "duplicate operand")

    def val(tok):
        if tok in env:
            return env[tok]
        check(bool(re.fullmatch("-?[0-9]+", tok)), "bad source constant")
        return int(tok) % (1 << width)

    body = []
    for s in lines[i + 1 :]:
        if s.strip() == "}":
            break
        code = s.partition(";")[0].strip()
        if code:
            body.append(code)
    else:
        raise ValueError("unterminated function")
    for line in body[:-1]:
        name, eq, op, size, x, y = line.split()
        check(
            name.startswith("%")
            and name not in env
            and eq == "="
            and size == typ
            and x.endswith(",")
            and op in COMMUTES | {"sub", "lshr", "shl", "ashr"},
            "unexpected source instruction",
        )
        node = [{"lshr": "shr", "ashr": "sar"}.get(op, op), val(x[:-1]), val(y)]
        if op in {"lshr", "ashr", "shl"}:
            check(type(node[2]) is int and node[2] < width, "undefined shift")
        env[name] = node
    ret, size, result = body[-1].split()
    check(ret == "ret" and size == typ, "bad return")
    check(
        d["outputs"] == {"out": env[result]}
        and not d["legal"]
        and d["overflow"] == "wrap"
        and d["signed"] is False,
        "changed source semantics " + row["function"],
    )


def audit(llvm=()):
    screen, extra = [read(f"data/{k}.json") for k in ("screen", "confirmation")]
    check(screen["revision"] == extra["revision"] == REV, "different upstream revisions")
    check(extra["frozen"] == sha("results/frozen.json"), "invalid confirmation freeze")
    for path, h in read("data/split.json").items():
        check(sha(path) == h, "changed split " + path)
    sources = {f"{BASE}/{k}": v for k, v in screen["source_sha256"].items()}
    sources.update({k: v["sha256"] for k, v in extra["files"].items() if v["status"] == "ok"})
    texts = {}
    if llvm:
        for src, expected in sources.items():
            paths = [p / Path(src).name for p in llvm]
            path = next((p for p in paths if p.is_file()), None)
            check(path and sha(path) == expected, "missing or changed " + src)
            texts[src] = path.read_text().splitlines()
    panels = {
        "fit": read("data/fit.json")["rows"],
        "discovery": read("data/discovery.json")["rows"],
        "screen": screen["rows"],
        "confirmation": extra["rows"],
    }
    origins = {}
    families = {}
    names = set()
    result = {}
    originals = set()
    for label, cases in panels.items():
        keys = set()
        for row in cases:
            d = row["design"]
            check(d["name"] not in names, "duplicate identity")
            names.add(d["name"])
            part = "test" if label in {"screen", "confirmation"} else label
            origin = row["origin"]
            check(origins.setdefault(origin, part) == part, "cross-partition repository")
            check(row["license"] and row["family"], "missing lineage")
            if origin == "llvm/llvm-project":
                check(row["path"] in sources and part == "test", "unknown source")
                check(row["license"] == "Apache-2.0 WITH LLVM-exception", "LLVM terms")
                key = row["path"], row["function"]
                check(key not in originals, "duplicate function")
                originals.add(key)
                if llvm:
                    upstream(row, texts[row["path"]])
            else:
                check(row["license"] == "MIT", "missing origin terms")
            for t in d["outputs"].values():
                ident = family(t, d["width"])
                check(families.setdefault(ident, label) == label, "overlap " + ident)
                keys.add(ident)
        result[label] = {"designs": len(cases), "distinct_output_trees": len(keys)}
    check(len(originals) == 169 and len(names) == 2625, "unexpected panel")
    check(
        origins
        == {
            "llvm/llvm-project": "test",
            "authored-applications": "test",
            "generated-trees": "fit",
            "generated-crosses": "discovery",
        },
        "partitions",
    )
    return {
        "panels": result,
        "origins": origins,
        "overlaps": 0,
        "upstream_files_read": len(texts),
        "llvm_functions_reconstructed": len(originals) if texts else 0,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--llvm", type=Path, nargs="+", default=[], help="folders of pinned .ll files")
    print(json.dumps(audit(ap.parse_args().llvm), indent=2))
