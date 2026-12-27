"""Portable, data-only checkpoints for two alternative learned rankers."""

from __future__ import annotations

import argparse
import gzip
import json
from collections import Counter
from pathlib import Path

import numpy as np

from traceforge.ir import Design, cost, encode, require, sites
from traceforge.semantics import evaluate

from .common import Clock, atomic, read, sha, stamp, write
from .grammar import ACTIONS, GUARDS, W
from .oracle import LOG, unpack, verify_split
from .search import sample

VOCAB = ("x", "y", "0", "1", "not", "neg", "shl", "xor", "and", "or", "add", "sub", "mul")


def profile(t):
    def words(v):
        if not isinstance(v, tuple):
            return [str(v)]
        return [v[0]] + sum((words(c) for c in v[1:]), [])

    s = words(t)
    c = Counter(s)
    return (
        [cost(t), len(s), max((len(p) for p, _ in sites(t)), default=0)]
        + [c[k] for k in VOCAB]
        + [int(s[0] == k) for k in VOCAB]
    )


def features(row, actions, extra):
    d = Design.read(row["design"])
    t = d.outputs[0][1]
    lig = [int(row["domain"] == k) for k in GUARDS] + profile(t)
    probes = sample(d, 4) if extra else []
    io = [evaluate(t, p, W, False) for p in probes]
    result = []
    for a in actions:
        rhs = ACTIONS[a]
        pr = profile(rhs)
        x = lig + pr + [int(a == i) for i in range(len(ACTIONS))]
        x += [v - u for v, u in zip(lig[len(GUARDS) :], pr, strict=True)]
        if extra:
            bits = [
                (out ^ evaluate(rhs, env, W, False)).bit_count()
                for env, out in zip(probes, io, strict=True)
            ]
            x += bits + [sum(bits), max(bits)]
        result.append(x)
    return result


def data(extra):
    history = unpack(LOG)
    rows = read("data/fit.json")["rows"]
    x = []
    y = []
    for r, h in zip(rows, history, strict=True):
        require(h["task"] == r["design"]["name"], "mismatched query history")
        x += features(r, [q["action"] for q in h["queries"]], extra)
        y += [int(q["refutation"] is None) for q in h["queries"]]
    return np.asarray(x, dtype=np.float32), np.asarray(y)


def forest_export(net):
    trees = []
    for m in net.estimators_:
        t = m.tree_
        v = t.value[:, 0, :]
        prob = v[:, 1] / v.sum(1)
        trees.append(
            [
                t.feature.tolist(),
                t.threshold.tolist(),
                t.children_left.tolist(),
                t.children_right.tolist(),
                prob.tolist(),
            ]
        )
    return {"trees": trees, "bias": 0.0, "scale": 1 / len(trees)}


def boost_export(net):
    trees = []
    for (m,) in net._predictors:
        t = m.nodes
        f = np.where(t["is_leaf"], -1, t["feature_idx"].astype(np.int64))
        trees.append(
            [
                f.tolist(),
                t["num_threshold"].tolist(),
                t["left"].tolist(),
                t["right"].tolist(),
                t["value"].tolist(),
            ]
        )
    return {"trees": trees, "bias": float(net._baseline_prediction.item()), "scale": 1.0}


def portable(archive, x):
    # Only split numbers are loaded. No pickle or executable deserialization.
    values = np.full(len(x), archive["bias"], dtype=float)
    for tree in archive["trees"]:
        f, t, left, right, v = map(np.asarray, tree)
        node = np.zeros(len(x), dtype=np.int64)
        for _ in range(32):
            active = np.flatnonzero(f[node] >= 0)
            if not len(active):
                break
            n = node[active]
            node[active] = np.where(x[active, f[n]] <= t[n], left[n], right[n])
        else:
            raise ValueError("tree depth")
        values += v[node] * archive["scale"]
    return values


def paths(tag):
    return Path(f"checkpoints/{tag}.json.gz"), Path(f"results/fits/{tag}.json")


def fit(kind, seed):
    import sklearn
    from sklearn.ensemble import ExtraTreesClassifier, HistGradientBoostingClassifier

    tag = f"{kind}-{seed}"
    dest, report = paths(tag)
    recipe = {
        "algorithm": kind,
        "seed": seed,
        "sklearn": sklearn.__version__,
        "source": stamp(
            [LOG, "study/trees.py", "study/grammar.py", "study/search.py", "data/split.json"]
        ),
    }
    if report.exists():
        rec = read(report)
        require(rec["plan"] == recipe and sha(dest) == rec["sha256"], "changed tree fit")
        return
    clock = Clock()
    x, y = data(kind == "boost")
    if kind == "forest":
        net = ExtraTreesClassifier(
            n_estimators=96,
            max_depth=14,
            min_samples_leaf=2,
            class_weight="balanced",
            random_state=seed,
            n_jobs=1,
        ).fit(x, y)
        state = forest_export(net)
        expected = net.predict_proba(x)[:, 1]
    else:
        net = HistGradientBoostingClassifier(
            max_iter=100,
            learning_rate=0.08,
            max_leaf_nodes=19,
            min_samples_leaf=8,
            max_features=0.8,
            class_weight="balanced",
            l2_regularization=0.1,
            early_stopping=False,
            random_state=seed,
        ).fit(x, y)
        state = boost_export(net)
        expected = net.decision_function(x)
    atomic(dest, gzip.compress(encode(state).encode(), compresslevel=5, mtime=0))
    scores = portable(json.loads(gzip.decompress(dest.read_bytes())), x)
    max_error = float(np.max(np.abs(expected - scores)))
    require(max_error < 1e-10, "exported scores disagree with fitted estimator")
    rec = {
        "plan": recipe,
        "cost": clock.elapsed(),
        "sha256": sha(dest),
        "max_export_error": max_error,
        "nodes": sum(len(t[0]) for t in state["trees"]),
        "examples": len(x),
    }
    write(report, rec)
    print(tag, rec["cost"], max_error, rec["nodes"], flush=True)


def predict(tag):
    clock = Clock()
    path, report = paths(tag)
    require(sha(path) == read(report)["sha256"], "weight mismatch")
    x = np.asarray(
        [
            p
            for row in read("data/discovery.json")["rows"]
            for p in features(row, range(32), tag.startswith("boost-"))
        ],
        dtype=np.float32,
    )
    state = json.loads(gzip.decompress(path.read_bytes()))
    scores = portable(state, x).reshape(-1, 32)
    return np.argsort(-scores, axis=1, kind="stable").tolist(), clock.elapsed()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", nargs="+", type=int, default=[11, 23, 37, 53, 71])
    args = ap.parse_args()
    verify_split()
    for seed in args.seeds:
        for kind in ("forest", "boost"):
            fit(kind, seed)
