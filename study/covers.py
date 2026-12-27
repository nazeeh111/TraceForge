"""How many concrete failures suffice for exactly the same training targets?"""

from __future__ import annotations

import operator
from collections import Counter
from functools import reduce
from itertools import combinations

from traceforge.ir import Design, digest, require
from traceforge.semantics import evaluate

from .common import Clock, atomic, read, sha, write
from .grammar import ACTIONS, W, rule_for
from .oracle import LOG, pack_rows, proof_groups, unpack, verify_split


def bits(ids):
    return reduce(operator.or_, (1 << i for i in ids), 0)


def eliminated(t):
    x, y, want = t
    env = {"x": x, "y": y}
    return bits(i for i, a in enumerate(ACTIONS) if evaluate(a, env, W, False) != want)


def minimum_cover(initial, points):
    # The input order is lexicographic. A first feasible cardinality is optimal.
    cover = [eliminated(p) for p in points]
    target = reduce(operator.or_, cover, initial)
    for n in range(len(points) + 1):
        for ids in combinations(range(len(points)), n):
            if reduce(operator.or_, (cover[i] for i in ids), initial) == target:
                return [points[i] for i in ids], target
    raise ValueError("missing complete cover")


def row(d, log):
    require(d.name == log["task"], "misaligned problem")
    positive = []
    negative = []
    tuples = []
    for q in log["queries"]:
        k = q["action"]
        if (ref := q["refutation"]) is None:
            positive.append(k)
            continue
        env = ref["inputs"]
        a = evaluate(d.outputs[0][1], env, W, False)
        b = evaluate(ACTIONS[k], env, W, False)
        require(
            all(evaluate(g, env, W, False) for g in d.legal)
            and a != b
            and (a, b, a ^ b) == (ref["expected"], ref["actual"], ref["xor"]),
            "bad witness",
        )
        negative.append(k)
        tuples.append((env["x"], env["y"], a))
    init = bits(negative)
    compact, full = minimum_cover(init, sorted(set(tuples)))
    require(not (full & bits(positive)), "positive refuted")
    require(reduce(operator.or_, map(eliminated, compact), init) == full, "lossy cover")
    raw = {"id": d.name, "positive": bits(positive), "negative": init, "points": tuples}
    return raw, {**raw, "points": compact}, full, [rule_for(d, k) for k in positive]


def packed_data():
    verify_split()
    full = []
    small = []
    masks = []
    transfer = []
    rules = []
    for example, events in zip(read("data/fit.json")["rows"], unpack(LOG), strict=True):
        d = Design.read(example["design"])
        large, compact, target, proved = row(d, events)
        full.append(large)
        small.append(compact)
        masks.append([compact["positive"], target])
        if proved:
            rules.extend(proved)
            transfer.append(
                {
                    "partition": "fit",
                    "source": d.data(),
                    "queries": events["queries"],
                    "positive_actions": [
                        q["action"] for q in events["queries"] if q["refutation"] is None
                    ],
                    "proved": [r.data() for r in proved],
                    "witness_cover": compact["points"],
                }
            )
    return full, small, masks, transfer, rules


def main():
    import hashlib

    clock = Clock()
    full, small, masks, transfer, rules = packed_data()
    original = pack_rows(full)
    slim = pack_rows(small)
    atomic("data/cover.jsonl.gz", slim)
    cost = clock.elapsed()
    # Re-verify the train-only exporter against its independently supplied receipt.
    batches = []
    for batch, (source, answers) in proof_groups(rules):
        require(all(a == ("sat", "unsat") for a in answers), "training export proof failed")
        batches.append(
            {"n": len(batch), "smt2_sha256": hashlib.sha256(source.encode()).hexdigest()}
        )
    require(batches == read("results/feedback.json")["batches"], "proof provenance mismatch")
    dest = "data/trajectories.jsonl.gz"
    atomic(dest, pack_rows(transfer))
    rec = {
        "records": len(small),
        "failures": sum(len(r["points"]) for r in full),
        "retained": sum(len(r["points"]) for r in small),
        "histogram": dict(sorted(Counter(len(r["points"]) for r in small).items())),
        "complete_bytes": len(original),
        "compressed_bytes": len(slim),
        "equal_masks_sha256": digest(masks),
        "export": {"path": dest, "sha256": sha(dest), "rows": len(transfer), "rules": len(rules)},
        "analysis_cost": cost,
    }
    write("results/cover.json", rec)
    print(rec)


if __name__ == "__main__":
    main()
