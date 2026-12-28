"""Retrospective training-signal audit with an independent 1,024-input bit-sliced oracle.

Run from the checkout as python -m scripts.analyze_feedback. No model or study imports.
The extra exhaustive labels produced here must never enter fitting or policy selection.
"""

from __future__ import annotations

import json
import math
import random
from collections import Counter
from pathlib import Path

from scripts.check_feedback import N, U, W, build, check, different, read, rows, value

BANK = read("data/bank.json")["actions"]
LOGIC = list(map(build, BANK))
ALL = (1 << len(BANK)) - 1


def truths(d):
    check(d["width"] == W and not d["signed"] and d["overflow"] == "wrap", "wrong type")
    guard = U
    for rel, a, b in d["legal"]:
        check(rel == "eq", "unknown guard")
        guard &= U ^ different(build(a), build(b))
    check(guard.bit_count() > 1, "vacuous assignment set")
    goal = build(d["outputs"]["o"])
    errors = [guard & different(goal, r) for r in LOGIC]
    return guard, goal, errors


def eliminated(errors, point):
    return sum(((err >> point) & 1) << j for j, err in enumerate(errors))


def expected_errors(guard, bad, failed):
    """Conditional first moments with five-bit point sets held fixed.

    The sample choices are independent across failed queries. Whether two
    different untried actions survive those choices need not be independent.
    """
    n = guard.bit_count()
    sets = [b for j, b in enumerate(bad) if (failed >> j) & 1]
    denom = math.prod(b.bit_count() for b in sets)
    check(denom > 0, "failure without discrepancy")
    legal = conditional = 0
    for j, errors in enumerate(bad):
        if not errors or (failed >> j) & 1:
            continue
        legal += (n - errors.bit_count()) ** len(sets)
        conditional += math.prod((b & ~errors).bit_count() for b in sets)
    # Each parent contributes an integer ratio. Only the final aggregation uses floats.
    return legal / n ** len(sets), conditional / denom


def train():
    fit = read("data/fit.json")["rows"]
    log = rows("data/feedback.jsonl.gz")
    compact = rows("data/cover.jsonl.gz")
    expected = read("results/prepare.json")["labels"]
    rng = random.Random(351029)
    count = {arm: Counter() for arm in ("success", "binary", "witness", "random")}
    tasks = Counter()
    moments = []
    returned = Counter()
    for row, queries, small in zip(fit, log, compact, strict=True):
        design = row["design"]
        check(design["name"] == queries["task"] == small["id"], "wrong feedback")
        guard, goal, bad = truths(design)
        legal = [i for i in range(N) if guard >> i & 1]
        truth = sum((not b) << i for i, b in enumerate(bad))
        positives = failed = hard = rand = 0
        distinct = set()
        for q in queries["queries"]:
            a, witness = q["action"], q["refutation"]
            if witness is None:
                positives |= 1 << a
            else:
                i = (witness["inputs"]["x"] << W) | witness["inputs"]["y"]
                check(
                    (bad[a] >> i) & 1 and value(goal, i) == witness["expected"],
                    "bad counterexample",
                )
                distinct.add(i)
                returned[i] += 1
                failed |= 1 << a
                hard |= eliminated(bad, i)
                rand |= eliminated(bad, rng.choice(legal))
        check(positives & ~truth == 0 and failed & truth == 0, "wrong labels")
        check(positives == small["positive"] and failed == small["negative"], "query mismatch")
        moments.append(expected_errors(guard, bad, failed))
        tasks["distinct_points_summed_over_parents"] += len(distinct)
        tasks["programs"] += 1
        tasks["has_correct_action"] += int(bool(truth))
        tasks["no_correct_action"] += int(not truth)
        tasks["positive_seen"] += int(bool(positives))
        tasks["correct_actions"] += truth.bit_count()
        for arm, mask in zip(count, (0, failed, hard, rand | failed), strict=True):
            c = count[arm]
            check(mask & truth == 0, "valid action eliminated")
            c["negatives"] += mask.bit_count()
            c["all_eliminated"] += int(mask == ALL)
            c["complete_negative_set"] += int((ALL ^ mask) == truth)
            c["surviving_wrong_actions"] += (ALL ^ mask ^ truth).bit_count()
            c["no_preference"] += int(not positives and mask in {0, ALL})
            c["wrong_only_penalty"] += int(not truth and 0 < mask < ALL)
            c["some_correct_preference_possible"] += int(bool(truth) and bool(positives or mask))
    for arm, c in count.items():
        for k in ("negatives", "all_eliminated"):
            check(c[k] == expected[k][arm], "different training statistics")
        check(
            c["no_preference"] + c["wrong_only_penalty"] + c["some_correct_preference_possible"]
            == tasks["programs"],
            "partition of rows",
        )
    check(sum(returned.values()) == 24313, "wrong failure count")
    tasks["first_point_x_zero"] = sum(n for i, n in returned.items() if i < 1 << W)
    tasks["first_point_both_zero"] = returned[0]
    return {
        "tasks": dict(tasks),
        "signals": count,
        "expected_surviving_wrong_actions": {
            "uniform_legal": round(math.fsum(a for a, _ in moments), 9),
            "uniform_disagreement": round(math.fsum(b for _, b in moments), 9),
        },
    }


def cost(t):
    if not isinstance(t, list):
        return 0
    op, *args = t
    return {"mul": 12, "add": 4, "neg": 4, "sub": 4, "shl": 0}.get(op, 1) + sum(
        cost(x) for x in args
    )


def discovery():
    designs = read("data/discovery.json")["rows"]
    tables = {}
    census = Counter()
    prices = list(map(cost, BANK))
    for row in designs:
        d = row["design"]
        _, goal, bad = truths(d)
        baseline = cost(d["outputs"]["o"])
        results = []
        for a, v in enumerate(bad):
            if v:
                i = (v & -v).bit_length() - 1
                want, got = value(goal, i), value(LOGIC[a], i)
                ref = {
                    "inputs": {"x": i >> W, "y": i & 31},
                    "expected": want,
                    "actual": got,
                    "xor": want ^ got,
                }
                results.append(("refuted", ref))
            else:
                results.append(("equivalent" if prices[a] < baseline else "no_cost_drop", None))
        tables[d["name"]] = results
        census["programs"] += 1
        census["has_correct_action"] += int(not all(bad))
        census["with_cheaper_correct_action"] += int(any(k == "equivalent" for k, _ in results))
        census["correct_actions"] += sum(v == 0 for v in bad)
    efforts = Counter()
    for lib in sorted(Path("results/search").glob("*.jsonl.gz")):
        tag = lib.name.split(".")[0]
        if tag == "expert":
            check(not rows(lib), "unexpected expert proposal")
            continue
        log = rows(lib)
        check([e["id"] for e in log] == list(tables), "discovery order changed")
        for e in log:
            attempts = e["attempts"]
            check(
                len({t["action"] for t in attempts})
                == len(attempts)
                == (32 if tag == "full" else 3),
                "wrong proposal budget",
            )
            valid = []
            for t in attempts:
                a = t["action"]
                check(
                    0 <= a < 32 and (t["status"], t["refutation"]) == tables[e["id"]][a],
                    f"invalid attempt {tag} {e['id']} {a}",
                )
                efforts[t["status"]] += 1
                if t["status"] == "equivalent":
                    valid.append(a)
            chosen = min(valid, key=lambda a: (prices[a], a), default=None)
            check(chosen == e["selected"], "choice mismatch")
            efforts["selected"] += int(chosen is not None)
    return {"tasks": census, "proposals": efforts}


if __name__ == "__main__":
    print(json.dumps({"fit": train(), "discovery": discovery()}, indent=2))
