"""Repeat the consumer study from frozen libraries, with a separate resumable cache."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from traceforge import rtl
from traceforge.ir import Design, digest, require

from . import evaluate as ev
from . import measure
from .common import read, stamp, write
from .freeze import CONSUMERS, check, policies


def receipt_files(root):
    return {p.name for p in Path(root).glob("*.json")}


def replay_proofs(key, rows, out):
    old_match, old_steps = ev.MATCH, ev.STEPS
    ev.MATCH, ev.STEPS = out / "matches", out / "steps"
    libs = policies()
    try:
        for i, row in enumerate(rows, 1):
            d = Design.read(row["design"])
            old = ev.stable(old_match / (d.name + ".json"))
            new = ev.assess(d, libs, key)
            for tag in CONSUMERS:
                for rec in [old["records"][tag], new["records"][tag]]:
                    rec.pop("cpu_and_wall")
                    if rec.get("step"):
                        rec.pop("proof_sha256")
            require(new == old, "decision changed for " + d.name)
            if i % 10 == 0 or i == len(rows):
                print(i, d.name, "matched", flush=True)
        require(receipt_files(ev.MATCH) == receipt_files(old_match), "match inventory changed")
        files = receipt_files(old_steps)
        require(receipt_files(ev.STEPS) == files, "proof inventory changed")
        for name in sorted(files):
            old, new = [ev.stable(base / name) for base in [old_steps, ev.STEPS]]
            for obj in (old, new):
                obj.pop("cost")
                require(obj["status"] == "proved" and obj["freeze"] == key, name)
            require(old == new, "proof changed " + name)
        return dict(selections=len(rows) * len(CONSUMERS), identical_proofs=len(files))
    finally:
        ev.MATCH, ev.STEPS = old_match, old_steps


def route_record(path):
    obj = read(path)
    key, result, cost = obj["key"], obj["result"], obj["cost"]
    require(path.stem == digest(key), "route identity " + str(path))
    require(obj["seal"] == digest([key, result, cost]), "route seal " + str(path))
    return {"key": key, "result": result}


def replay_routes(key, rows, out, workers, retry_timeouts):
    old_dir = Path("results/routes")
    new_dir = out / "routes"
    programs = [r["design"] for r in rows]
    for name in sorted(receipt_files(ev.STEPS)):
        record = ev.stable(ev.STEPS / name)
        require(record["freeze"] == key and record["status"] == "proved", name)
        programs.append(record["changed"])
    flow = {
        "versions": measure.versions(),
        "sources": stamp(["src/traceforge/rtl.py", "src/traceforge/proof.py"]),
    }
    expected = {}
    for data in programs:
        d = Design.read(data)
        seeds = (measure.MAIN, *measure.REPEATS) if d.name in measure.CONFIRM else (measure.MAIN,)
        for seed in seeds:
            expected[digest(measure.make_key(d, seed, flow)) + ".json"] = (data, seed)
    require(set(expected) == receipt_files(old_dir), "replay requires the recorded CAD builds")
    require(receipt_files(new_dir) <= set(expected), "unrelated files in route cache")
    measure.batch(programs, workers=workers, where=new_dir)
    require(receipt_files(new_dir) == set(expected), "route inventory changed")
    summary = Counter()
    retries = []
    for name in sorted(expected):
        old, new = [route_record(base / name) for base in [old_dir, new_dir]]
        if retry_timeouts and new["result"] == {"error": "TimeoutExpired", "kind": "tool"}:
            # Preserve the first failed observation. A named retry is a separate checkpoint.
            trial = out / "extended-timeout"
            data, seed = expected[name]
            require(old["key"] == new["key"], "cannot retry a different implementation")
            print("Replaying timed-out job", data["name"], seed, flush=True)
            prior = out / "timeout-retry" / name
            prior_cost = None
            if prior.exists():
                # Older study replays used the ordinary timeout for this serial retry.
                recorded = route_record(prior)
                require(recorded == new, "unexpected result from previous serial replay")
                prior_cost = read(prior)["cost"]
            native = rtl.run

            def extended(*args, **kwargs):
                return native(*args, **{**kwargs, "seconds": 1800})

            # Only the verification replay gets more wall-clock patience on a shared host.
            # The optimizer, measured endpoint, tool arguments and original files stay intact.
            rtl.run = extended
            try:
                measure.measure_one((data, seed, flow, trial))
            finally:
                rtl.run = native
            retries.append(
                {
                    "route": name,
                    "design": data["name"],
                    "seed": seed,
                    "first_cost": read(new_dir / name)["cost"],
                    "first_serial_retry_cost": prior_cost,
                    "wall_timeout_s": 1800,
                    "repeat_cost": read(trial / name)["cost"],
                }
            )
            new = route_record(trial / name)
        require(old == new, "different route result " + name + " " + str(new["key"]["id"]))
        result = new["result"]
        summary[result.get("kind", "met" if result.get("meets") else "miss")] += 1
    return dict(
        identical_routes=len(expected),
        status=dict(sorted(summary.items())),
        timeout_retries=retries,
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", type=Path, default=Path(".work/recheck"))
    ap.add_argument("--only", choices=["proofs", "routes"])
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument(
        "--retry-timeouts",
        action="store_true",
        help="repeat only timed-out checks serially with a 1,800 second wall-clock limit",
    )
    args = ap.parse_args()
    out = args.work.resolve()
    require(Path(".work").resolve() in out.parents, "use a subdirectory of .work")
    key = check()
    rows = [row for p in ev.PANELS for row in ev.panel(p)]
    result = {"freeze": key, "designs": len(rows)}
    if args.only != "routes":
        result.update(replay_proofs(key, rows, out))
    if args.only != "proofs":
        result.update(replay_routes(key, rows, out, args.workers, args.retry_timeouts))
    require(check() == key, "frozen artifacts changed during replay")
    print(result)
    write(out / ((args.only or "repeat") + ".json"), result)


if __name__ == "__main__":
    main()
