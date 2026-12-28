"""Sample verified disagreements without changing any of the four reference treatments."""

from __future__ import annotations

import argparse
import random
from pathlib import Path

import torch

from study import train
from study.common import Clock, atomic, read, sha, stamp, write
from study.freeze import check
from study.grammar import ACTIONS, W, rule_for
from study.oracle import LOG, A, B, legal, pack_rows, proof_groups, unpack, vector
from traceforge.ir import Design, digest, require
from traceforge.semantics import evaluate

ROOT = Path("followup")
ARMS = (*train.ARMS, "uniform")
SEEDS = train.SEEDS
TAGS = tuple(f"{a}-{s}" for s in SEEDS for a in ARMS)
RESERVE = ROOT / "reserved.json"


def plan():
    require(
        sha(RESERVE) == "3d8f98908999155b7df83ea4548d74f865de83b02b07289869c025fbbcb1badc",
        "reserve manifest changed",
    )
    locked = read(RESERVE)
    require(
        locked["primary"] == check() and locked["confirmation"] == sha("data/confirmation.json"),
        "primary split drift",
    )
    return {
        **train.fingerprint(),
        **stamp(
            [
                RESERVE,
                ROOT / "PLAN.md",
                ROOT / "refit.py",
                "data/bank.json",
                "data/fit.json",
                "results/frozen.json",
                "results/feedback.json",
            ]
        ),
    }


def prepare(root):
    sources = plan()
    tasks = read("data/fit.json")["rows"]
    queries = unpack(LOG)
    rng = random.Random(271828)
    control = random.Random(351029)
    clock = Clock()
    unknown = [vector(a) for a in ACTIONS]
    positives = []
    target = []
    masks = {k: [] for k in ARMS}
    logs = []
    checks = 0
    for row, feedback in zip(tasks, queries, strict=True):
        d = Design.read(row["design"])
        require(feedback["task"] == d.name and len(feedback["queries"]) == 12, "feedback schedule")
        valid = legal(d.legal)
        expected = vector(d.outputs[0][1])
        correct = set()
        failed = set()
        first = set()
        arbitrary = set()
        uniform = set()
        sampled = []

        def contradict(idx):
            return {i for i, cand in enumerate(unknown) if cand[idx] != expected[idx]}

        for q in feedback["queries"]:
            checks += 1
            a = q["action"]
            vals = unknown[a]
            err = valid[vals[valid] != expected[valid]]
            if not len(err):
                require(q["refutation"] is None, "missed success")
                positives.append(rule_for(d, a))
                correct.add(a)
                continue
            failed.add(a)
            k = int(err[0])
            require(q["refutation"]["inputs"] == {"x": int(A[k]), "y": int(B[k])}, "changed first")
            first |= contradict(k)
            arbitrary |= contradict(int(control.choice(valid)))
            i = int(rng.choice(err))
            env = {"x": int(A[i]), "y": int(B[i])}
            want, got = (evaluate(t, env, W, False) for t in (d.outputs[0][1], ACTIONS[a]))
            require(
                want != got
                and want == expected[i]
                and got == vals[i]
                and all(evaluate(p, env, W, False) for p in d.legal),
                "invalid sampled refutation",
            )
            uniform |= contradict(i)
            sampled.append(dict(action=a, inputs=env, expected=want, actual=got, xor=got ^ want))
        logs.append(dict(id=d.name, failures=sampled))
        require(
            failed <= first and failed <= uniform and not correct & (first | arbitrary | uniform),
            "incorrect negative propagation",
        )
        target.append([i in correct for i in range(32)])
        for arm, refuted in zip(
            ARMS, (set(), failed, first, failed | arbitrary, uniform), strict=True
        ):
            masks[arm].append([i in refuted for i in range(32)])
    for _, (_, pairs) in proof_groups(positives):
        require(all(p == ("sat", "unsat") for p in pairs), "unproved success")
    require(len(positives) == 263 and checks == 24576, "changed budget")
    inp = torch.tensor([train.tokens(r) for r in tasks], dtype=torch.long)
    pos = torch.tensor(target, dtype=torch.float32)
    neg = {k: torch.tensor(v, dtype=torch.bool) for k, v in masks.items()}
    packed = pack_rows(logs)
    record = root / "data/uniform.jsonl.gz"
    if record.exists():
        require(record.read_bytes() == packed, "changed witness log")
    else:
        atomic(record, packed)
    cost = clock.elapsed()
    # Independently compare all four reference tensors. This audit is outside the training budget.
    x0, y0, n0 = train.tables()
    require(
        torch.equal(inp, x0)
        and torch.equal(pos, y0)
        and all(torch.equal(neg[k], n0[k]) for k in train.ARMS),
        "treatment drift",
    )
    metadata = dict(
        source=sources,
        queries=checks,
        positives=len(positives),
        log=sha(record),
        negatives={k: int(v.sum()) for k, v in neg.items()},
        mask_digest={k: digest(v.tolist()) for k, v in neg.items()},
        all_eliminated={k: int(v.all(1).sum()) for k, v in neg.items()},
    )
    report = root / "results/prepare.json"
    if report.exists():
        require(read(report)["labels"] == metadata, "changed labels")
    else:
        write(report, dict(labels=metadata, cost=cost))
    print(
        "Recreated all four masks and sampled legal disagreements.",
        metadata["negatives"],
        flush=True,
    )
    return inp, pos, neg, sources


def fit(root):
    train.setup()
    data = prepare(root)
    for seed in SEEDS:
        order = list(ARMS)
        random.Random(32148 + seed).shuffle(order)
        for arm in order:
            r = train.train_one(arm, seed, *data, root)
            if arm != "uniform":
                old = read(f"results/fits/{arm}-{seed}.json")
                require(
                    r["sha256"] == old["sha256"] and r["losses"] == old["losses"],
                    "failed reference replication",
                )
            print("checked", arm, seed, flush=True)
    print("Verified all 25 fits.", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=ROOT)
    fit(ap.parse_args().root)
