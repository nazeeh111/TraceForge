"""Deterministic extraction of wrapping word functions from a pinned LLVM test slice.

No CHECK comments, flags, intrinsics, memory, vectors, undef, variable shifts,
branching, dead instructions or width changes enter the hardware corpus.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import re
from pathlib import Path

from traceforge.ir import Design, encode, names, sites

REV = "b2a99071d764f2f65aa5b4e0bac0e7fae0b8ba47"
FILES = ["add", "and", "mul", "or", "sub", "xor"]
COMM = {"add", "and", "mul", "or", "xor"}
VAR = r"%[A-Za-z0-9_.-]+"
VALUE = rf"(?:{VAR}|-?\d+)"
BASE = "llvm/test/Transforms/InstCombine"


def canonical(t, mapping):
    if isinstance(t, str):
        return mapping[t]
    if isinstance(t, int):
        return t
    children = [canonical(i, mapping) for i in t[1:]]
    if t[0] in COMM:
        children.sort(key=str)
    return (t[0], *children)


def family(t):
    ids = sorted(names(t))
    return min(
        encode(canonical(t, dict(zip(ids, p)))) for p in itertools.permutations("abcd"[: len(ids)])
    )


def parse_llvm(kind, match):
    bits, fun, args, body = match.groups()
    w = int(bits)
    parts = args.split(", ")
    if not 1 <= len(parts) <= 3 or any(not re.fullmatch(rf"i{w} {VAR}", a) for a in parts):
        return
    ins = list("abc"[: len(parts)])
    env = {arg.split()[1]: name for arg, name in zip(parts, ins)}
    uses = set()

    def value(v):
        if v.startswith("%"):
            uses.add(v)
            return env[v]
        n = int(v)
        if not -(1 << (w - 1)) <= n < 1 << w:
            raise KeyError()
        return n % (1 << w)

    code = [s.strip() for s in body.splitlines() if s.strip() and not s.lstrip().startswith(";")]
    if not 3 <= len(code) <= 6:
        return
    for instruction in code[:-1]:
        line = re.fullmatch(
            rf"({VAR}) = (add|sub|mul|xor|or|and|shl|lshr|ashr) i{w} ({VALUE}), ({VALUE})",
            instruction,
        )
        if not line:
            return
        dest, op, x, y = line.groups()
        if dest in env:
            return
        a, b = value(x), value(y)
        if op in {"shl", "lshr", "ashr"} and (type(b) is not int or b >= w):
            return
        if op == "mul" and type(a) is not int and type(b) is not int:
            return
        env[dest] = ({"ashr": "sar", "lshr": "shr"}.get(op, op), a, b)
    end = re.fullmatch(rf"ret i{w} ({VAR})", code[-1])
    if not end:
        return
    result = value(end[1])
    if uses != env.keys() or names(result) != set(ins) or len(list(sites(result))) > 7:
        return
    label = "llvm_" + kind + "_" + re.sub(r"\W", "_", fun)
    if len(label) > 63:
        return
    d = Design.read(
        dict(
            name=label,
            inputs=ins,
            width=w,
            signed=False,
            overflow="wrap",
            outputs={"out": result},
            legal=[],
        )
    )
    return {
        "origin": "llvm/llvm-project",
        "license": "Apache-2.0 WITH LLVM-exception",
        "path": f"{BASE}/{kind}.ll",
        "function": fun,
        "design": d.data(),
    }


def extract(root):
    rows = []
    files = {}
    for kind in FILES:
        src = (Path(root) / (kind + ".ll")).read_bytes()
        files[kind + ".ll"] = hashlib.sha256(src).hexdigest()
        text = src.decode()
        for m in re.finditer(
            r"^define i(8|16|32) @([\w.]+)\(([^)]*)\) \{(.*?)^\}", text, re.MULTILINE | re.DOTALL
        ):
            try:
                row = parse_llvm(kind, m)
            except KeyError:
                continue
            if row:
                row["line"] = text.count("\n", 0, m.start()) + 1
                rows.append(row)
    return files, rows


if __name__ == "__main__":
    import sys

    files, rows = extract(sys.argv[1])
    print(json.dumps(files))
    for r in rows:
        d = r["design"]
        print(d["width"], d["name"], encode(d["outputs"]["out"]))
