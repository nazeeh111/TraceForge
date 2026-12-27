"""Four masks on the same logged queries. No verifier calls inside a gradient step."""

from __future__ import annotations

import argparse
import random
from pathlib import Path

import torch
from safetensors.torch import load_file, save

from traceforge.ir import Design, digest, require
from traceforge.semantics import evaluate

from .common import Clock, atomic, read, sha, stamp, write
from .grammar import ACTIONS, GUARDS, W
from .oracle import LOG, QUERIES, A, B, legal, unpack, verify_split
from .start import START, model

SEEDS = (11, 23, 37, 53, 71)
ARMS = ("success", "binary", "witness", "random")
STEPS = 384
BATCH = 64
SAVE_EVERY = 96
SLOTS = 3
SYMBOL = dict(
    add="+", sub="-", mul="*", shl="<", neg="!", **{"not": "~", "or": "|", "xor": "^", "and": "&"}
)
CODE = tuple(GUARDS)


def tokens(r):
    def prefix(t):
        if not isinstance(t, (tuple, list)):
            return str(t)
        return SYMBOL[t[0]] + "".join(prefix(a) for a in t[1:])

    body = prefix(r["design"]["outputs"]["o"])
    s = f"io:{CODE.index(r['domain'])}:{body};r=".rjust(24)
    require(len(s) == 24, "token length exceeded")
    return list(s.encode("ascii"))


def tables():
    """Both extra masks are computed once and charged to every arm, even when unused."""
    verify_split()
    require(
        sha(LOG) == read("results/feedback.json")["feedback_sha256"], "corrupt oracle transcript"
    )
    rows = read("data/fit.json")["rows"]
    history = unpack(LOG)
    rng = random.Random(351029)
    pos = []
    negative = {a: [] for a in ARMS}
    # A value table for a single replacement at a single input needs no SAT call.
    cache = {}

    def rejected(env, y):
        key = (env["x"], env["y"])
        if key not in cache:
            cache[key] = [evaluate(a, env, W, False) for a in ACTIONS]
        return {i for i, v in enumerate(cache[key]) if v != y}

    for r, feedback in zip(rows, history, strict=True):
        d = Design.read(r["design"])
        require(
            d.name == feedback["task"] and len(feedback["queries"]) == QUERIES,
            "misaligned feedback",
        )
        successes = set()
        failed = set()
        hard = set()
        control = set()
        valid = legal(d.legal)
        for q in feedback["queries"]:
            a = q["action"]
            if (ref := q["refutation"]) is None:
                successes.add(a)
                continue
            failed.add(a)
            hard.update(rejected(ref["inputs"], ref["expected"]))
            ix = rng.choice(valid)
            env = dict(x=int(A[ix]), y=int(B[ix]))
            control.update(rejected(env, evaluate(d.outputs[0][1], env, W, False)))
        require(
            failed <= hard and not successes & (hard | control), "inconsistent propagated negatives"
        )
        pos.append([i in successes for i in range(32)])
        for arm, ids in zip(ARMS, (set(), failed, hard, control | failed), strict=True):
            negative[arm].append([i in ids for i in range(32)])
    return (
        torch.tensor([tokens(r) for r in rows], dtype=torch.long),
        torch.tensor(pos, dtype=torch.float32),
        {arm: torch.tensor(x, dtype=torch.bool) for arm, x in negative.items()},
    )


def policy(net, inputs):
    return net(inputs)[:, -1, 64:96]


def objective(logits, positive, negative):
    logp = logits.log_softmax(dim=1)
    imitation = -(logp * positive).sum(1) / positive.sum(1).clamp(min=1)
    # A set with no surviving action conveys impossibility, not a preference.
    proper = negative & ~negative.all(1, keepdim=True)
    penalty = -torch.logsumexp(logp.masked_fill(proper, -1e5), dim=1)
    return (imitation + 0.35 * penalty).mean()


def batches(seed):
    g = torch.Generator().manual_seed(seed)
    return torch.stack(
        [torch.randperm(2048, generator=g) for _ in range(STEPS * BATCH // 2048)]
    ).reshape(STEPS, BATCH)


def setup():
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)


def snapshot(net, opt):
    state = {}
    for name, p in net.named_parameters():
        state["w." + name] = p.detach()
        for k, v in opt.state[p].items():
            state[k + "." + name] = v
    return save(state)


def restore(net, opt, path):
    s = load_file(path)
    net.load_state_dict({k[2:]: v for k, v in s.items() if k.startswith("w.")})
    for name, p in net.named_parameters():
        opt.state[p] = {k: s[k + "." + name] for k in ("step", "exp_avg", "exp_avg_sq")}


def train_one(arm, seed, inputs, targets, negative, inputs_sha, root, stop=None):
    tag = f"{arm}-{seed}"
    path = root / "checkpoints" / (tag + ".safetensors")
    report = root / "results/fits" / (tag + ".json")
    plan = {
        "arm": arm,
        "seed": seed,
        "steps": STEPS,
        "batch": BATCH,
        "source": inputs_sha,
        "order": digest(batches(seed).tolist()),
        "torch": str(torch.__version__),
    }
    if report.exists():
        rec = read(report)
        require(rec["plan"] == plan and sha(path) == rec["sha256"], "fit receipt mismatch")
        return rec
    start = Clock()
    torch.manual_seed(seed)
    net = model()
    opt = torch.optim.AdamW(
        net.parameters(), lr=0.0015, weight_decay=0.01, betas=(0.9, 0.99), foreach=False
    )
    order = batches(seed)
    base = root / ".work/fits" / tag
    marker = base / "cursor.json"
    prior = {"wall_s": 0.0, "cpu_s": 0.0}
    begin = 0
    losses = []
    if marker.exists():
        rec = read(marker)
        begin = rec["step"]
        cp = base / f"{begin}.safetensors"
        require(plan == rec["plan"] and sha(cp) == rec["sha256"], "invalid training cursor")
        restore(net, opt, cp)
        prior = rec["cost"]
        losses = rec["losses"]

    def elapsed():
        return {k: v + prior[k] for k, v in start.elapsed().items()}

    net.train()
    for step in range(begin, STEPS):
        idx = order[step]
        opt.zero_grad(set_to_none=True)
        loss = objective(policy(net, inputs[idx]), targets[idx], negative[arm][idx])
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0, error_if_nonfinite=True)
        opt.step()
        losses.append(round(loss.item(), 8))
        if (step + 1) % SAVE_EVERY == 0 and step + 1 < STEPS:
            cp = base / f"{step + 1}.safetensors"
            atomic(cp, snapshot(net, opt))
            write(
                marker,
                dict(plan=plan, step=step + 1, sha256=sha(cp), losses=losses, cost=elapsed()),
            )
            print(tag, step + 1, elapsed(), flush=True)
            if stop == step + 1:
                return None
    atomic(path, save(net.state_dict()))
    reread = load_file(path)
    require(
        all(torch.equal(w, reread[k]) for k, w in net.state_dict().items()),
        "weight readback failed",
    )
    record = dict(plan=plan, cost=elapsed(), sha256=sha(path), losses=losses)
    write(report, record)
    print(tag, STEPS, record["cost"], record["sha256"], flush=True)
    return record


def fingerprint():
    return stamp(
        [
            START,
            LOG,
            "data/split.json",
            "study/decoder.py",
            "study/train.py",
            "study/start.py",
            "study/grammar.py",
            "study/oracle.py",
            "src/traceforge/semantics.py",
        ]
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path("."))
    ap.add_argument("--seed", type=int, choices=SEEDS)
    ap.add_argument("--arm", choices=ARMS)
    ap.add_argument("--stop", type=int, choices=(96, 192, 288))
    args = ap.parse_args()
    setup()
    clock = Clock()
    data = tables()
    pre = args.root / "results/prepare.json"
    prep = {
        "inputs": fingerprint(),
        "negatives": {k: int(v.sum()) for k, v in data[2].items()},
        "all_eliminated": {k: int(v.all(1).sum()) for k, v in data[2].items()},
    }
    if pre.exists():
        old = read(pre)
        require(old["labels"] == prep, "changed feedback masks")
    else:
        write(pre, {"labels": prep, "cost": clock.elapsed()})
    print(
        "positive labels", int(data[1].sum()), prep["negatives"], prep["all_eliminated"], flush=True
    )
    for seed in SEEDS:
        order = list(ARMS)
        random.Random(9823 + seed).shuffle(order)
        for arm in order:
            if args.seed in (None, seed) and args.arm in (None, arm):
                train_one(arm, seed, *data, prep["inputs"], args.root, args.stop)


if __name__ == "__main__":
    main()
