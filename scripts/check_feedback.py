#!/usr/bin/env python3
"""Pure Python independent training audit. One Python integer encodes 1,024 bits."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from itertools import combinations
from pathlib import Path

W = 5
N = 1 << (2 * W)
U = (1 << N) - 1


def check(ok, desc):
    if not ok:
        raise ValueError(desc)


def read(path):
    return json.loads(Path(path).read_text())


def rows(path):
    with gzip.open(path, "rt") as f:
        return [json.loads(x) for x in f]


def wire(bit):
    return sum(1 << i for i in range(N) if i >> bit & 1)


INPUTS = {"x": [wire(i + W) for i in range(W)], "y": [wire(i) for i in range(W)]}


def add(a, b, carry=0):
    result = []
    for lbit, rbit in zip(a, b, strict=True):
        half = lbit ^ rbit
        result.append(half ^ carry)
        carry = (lbit & rbit) | (carry & half)
    return result


def build(t):
    if type(t) is str:
        return INPUTS[t]
    if type(t) is int:
        check(0 <= t < 32, "not a five-bit word")
        return [U if t >> i & 1 else 0 for i in range(W)]
    op = t[0]
    a = build(t[1])
    if op == "not":
        return [x ^ U for x in a]
    if op == "neg":
        return add([x ^ U for x in a], build(0), U)
    if op == "shl":
        return ([0] * t[2] + a)[:W]
    b = build(t[2])
    if op == "add":
        return add(a, b)
    if op == "sub":
        return add(a, [x ^ U for x in b], U)
    if op == "mul":
        z = build(0)
        for i, mask in enumerate(b):
            z = add(z, ([0] * i + [x & mask for x in a])[:W])
        return z
    f = {"xor": int.__xor__, "or": int.__or__, "and": int.__and__}[op]
    return [f(x, y) for x, y in zip(a, b, strict=True)]


def value(bits, i):
    return sum(((mask >> i) & 1) << j for j, mask in enumerate(bits))


def different(a, b):
    result = 0
    for x, y in zip(a, b, strict=True):
        result |= x ^ y
    return result


def union(parts):
    result = 0
    for p in parts:
        result |= p
    return result


def audit():
    actions = read("data/bank.json")["actions"]
    candidates = list(map(build, actions))
    fit = read("data/fit.json")["rows"]
    transcript = rows("data/feedback.jsonl.gz")
    smaller = rows("data/cover.jsonl.gz")
    export = rows("data/trajectories.jsonl.gz")
    indexed = {r["source"]["name"]: r for r in export}
    check(len(indexed) == len(export), "duplicate exported program")
    masks = []
    successes = failures = retained = 0
    for rec, raw, small in zip(fit, transcript, smaller, strict=True):
        d = rec["design"]
        name = d["name"]
        check(
            name == raw["task"] == small["id"]
            and d["width"] == W
            and d["signed"] is False
            and d["overflow"] == "wrap"
            and d["inputs"] == ["x", "y"],
            "misaligned contract",
        )
        guard = U
        for op, a, b in d["legal"]:
            check(op == "eq", "unsupported predicate")
            guard &= U ^ different(build(a), build(b))
        check(guard.bit_count() >= 2, "empty or singleton contract")
        goal = build(d["outputs"]["o"])
        bad = [different(candidate, goal) & guard for candidate in candidates]
        known = positives = 0
        offered = {}
        check(
            len(raw["queries"]) == len({p["action"] for p in raw["queries"]}) == 12, "query budget"
        )
        for q in raw["queries"]:
            a = q["action"]
            v = bad[a]
            if not v:
                check(q["refutation"] is None, "false rejection")
                positives |= 1 << a
                successes += 1
                continue
            i = (v & -v).bit_length() - 1
            x, y = i >> W, i & 31
            wanted, got = value(goal, i), value(candidates[a], i)
            expected = {
                "inputs": {"x": x, "y": y},
                "expected": wanted,
                "actual": got,
                "xor": wanted ^ got,
            }
            check(expected == q["refutation"], "invalid or non-first mismatch")
            offered[x, y, wanted] = sum((v2 >> i & 1) << k for k, v2 in enumerate(bad))
            known |= 1 << a
            failures += 1
        check(known == small["negative"] and positives == small["positive"], "bad compact labels")
        pts = list(map(tuple, small["points"]))
        retained += len(pts)
        full = union(offered.values())
        check((known | union(offered[p] for p in pts)) == full, "lossy propagation")
        if pts:
            for subset in combinations(offered.values(), len(pts) - 1):
                check((known | union(subset)) != full, "non-minimal cover")
        masks.append([positives, full])
        if positives:
            item = indexed.pop(name)
            ids = [q["action"] for q in raw["queries"] if q["refutation"] is None]
            check(
                item["partition"] == "fit"
                and item["source"] == d
                and item["queries"] == raw["queries"]
                and item["positive_actions"] == ids
                and item["witness_cover"] == small["points"],
                "export drift",
            )
            for a, r in zip(ids, item["proved"], strict=True):
                check(
                    r["width"] == W
                    and r["signed"] is False
                    and r["overflow"] == "wrap"
                    and r["lhs"] == d["outputs"]["o"]
                    and r["when"] == d["legal"]
                    and r["rhs"] == actions[a],
                    "incorrect trajectory",
                )
    check(not indexed, "foreign export rows")
    result = read("results/cover.json")
    packed = json.dumps(masks, separators=(",", ":")).encode()
    check(
        hashlib.sha256(packed).hexdigest() == result["equal_masks_sha256"], "wrong mask commitment"
    )
    check(
        retained == result["retained"]
        and failures == result["failures"]
        and successes == result["export"]["rules"],
        "summary count disagreement",
    )
    return masks, dict(
        tasks=len(fit),
        pairs_per_task=N,
        proved=successes,
        failed=failures,
        minimum=retained,
        trajectory_rows=len(export),
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--training",
        action="store_true",
        help="also compare with the tensors passed to the decoder",
    )
    opt = ap.parse_args()
    masks, result = audit()
    if opt.training:
        from study.train import setup, tables

        setup()
        _, pos, neg = tables()
        actual = [
            [sum(int(v) << i for i, v in enumerate(row)) for row in pair]
            for pair in zip(pos.tolist(), neg["witness"].tolist(), strict=True)
        ]
        check(actual == masks, "tensor disagreement")
        result["tensor_check"] = True
    print(json.dumps(result, indent=2))
