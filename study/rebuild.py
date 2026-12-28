"""Rebuild a study stage under .work without replacing any released observations."""

from __future__ import annotations

import argparse
import contextlib
from pathlib import Path

from traceforge.ir import digest, require

from .common import atomic, read, sha, write
from .freeze import SEEDS, TAGS, check


def same(left, right, ignored=()):
    a, b = read(left), read(right)
    for key in ignored:
        a.pop(key)
        b.pop(key)
    require(a == b, "replay differs in " + str(left))


def compare_fit(tag, out):
    suffix = ".json.gz" if tag.startswith(("forest-", "boost-")) else ".safetensors"
    p = Path("checkpoints") / (tag + suffix)
    f = Path("results/fits") / (tag + ".json")
    same(f, out / f, ("cost",))
    require(sha(p) == sha(out / p) == read(f)["sha256"], "model differs " + tag)
    return {"policy": tag, "sha256": sha(p), "cost": read(out / f)["cost"]}


def prepare(out, files):
    for name in sorted(files):
        dest = out / name
        if not dest.exists():
            atomic(dest, Path(name).read_bytes())
        require(sha(dest) == sha(name), "stale replay input " + str(dest))


def rebuild_labels(out):
    from . import covers, grammar, oracle

    prepare(out, ["data/screen.json"])
    with contextlib.chdir(out):
        fit, discovery = grammar.rows()
        grammar.validate(
            {"fit": fit, "discovery": discovery, "test": read("data/screen.json")["rows"]}
        )
        for label, rows in [("fit", fit), ("discovery", discovery)]:
            write(f"data/{label}.json", {"rows": rows})
        write("data/bank.json", {"actions": grammar.ACTIONS, "contracts": grammar.GUARDS})
        paths = [f"data/{k}.json" for k in ("bank", "discovery", "fit", "screen")]
        write("data/split.json", {p: sha(p) for p in sorted(paths)})
        oracle.make_feedback()
        covers.main()
    same("data/split.json", out / "data/split.json")
    same("results/feedback.json", out / "results/feedback.json", ("oracle",))
    same("results/cover.json", out / "results/cover.json", ("analysis_cost",))
    for log in ("feedback", "cover", "trajectories"):
        name = f"data/{log}.jsonl.gz"
        require(sha(name) == sha(out / name), "different replay log " + name)
    return {
        "queries": read("results/feedback.json")["queries"],
        "trajectories": read("results/cover.json")["export"]["rows"],
    }


def rebuild_trees(out):
    from . import trees

    inputs = set(read("data/split.json")) | set(
        read("results/fits/forest-11.json")["plan"]["source"]
    )
    prepare(out, inputs)
    checks = []
    for seed in SEEDS:
        for kind in ("forest", "boost"):
            tag = f"{kind}-{seed}"
            with contextlib.chdir(out):
                trees.verify_split()
                trees.fit(kind, seed)
            checks.append(compare_fit(tag, out))
            print(tag, "identical", flush=True)
    return {"runs": checks}


def compare_decoders(out):
    checks = []
    same("results/prepare.json", out / "results/prepare.json", ("cost",))
    for seed in SEEDS:
        for arm in ("success", "binary", "witness", "random"):
            tag = f"{arm}-{seed}"
            result = compare_fit(tag, out)
            result["losses_equal"] = len(read(f"results/fits/{tag}.json")["losses"])
            checks.append(result)
    return {"runs": checks}


def replay_search(out):
    from .search import study_search

    slots = refuted = choices = 0
    sources = set()
    costs = {}
    for tag in TAGS:
        fresh = study_search(tag, out)
        p = f"results/search/{tag}.json"
        ref = read(p)
        fields = (
            "policy",
            "source_rules",
            "typed_rules",
            "typed_rejects",
            "slots",
            "refuted",
            "fit_and_labels",
            "attempts",
            "library",
        )
        for k in fields:
            require(ref[k] == fresh[k], f"{tag} changed {k}")
        require(list(fresh["proof_ids"]) == list(ref["proof_ids"]), "different sources " + tag)
        for name in fresh["proof_ids"]:
            if name in sources:
                continue
            sources.add(name)
            file = f"proofs/rules/{name}.json"
            same(file, out / file, ("cost", "seal"))
            record = read(out / file)
            require(record.pop("seal") == digest(record), "invalid proof receipt " + name)
        slots += ref["slots"]
        refuted += ref["refuted"]
        choices += ref["source_rules"]
        costs[tag] = {k: fresh[k] for k in ("proposal_and_trials", "certification")}
    return dict(
        libraries=len(TAGS),
        attempts=slots,
        refuted=refuted,
        selected=choices,
        unique_sources=len(sources),
        costs=costs,
    )


STAGES = {
    "labels": rebuild_labels,
    "trees": rebuild_trees,
    "decoders": compare_decoders,
    "search": replay_search,
}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("stage", choices=STAGES)
    ap.add_argument("--work", type=Path, default=Path(".work/rebuild"))
    args = ap.parse_args()
    freeze = check()
    path = args.work.resolve()
    require(Path(".work").resolve() in path.parents, "use a subdirectory of .work")
    path.mkdir(exist_ok=True, parents=True)
    report = STAGES[args.stage](path)
    require(check() == freeze, "freeze changed")
    write(path / (args.stage + ".json"), {"freeze": freeze, **report})
    print(args.stage, "reproduced", path / (args.stage + ".json"))


if __name__ == "__main__":
    main()
