"""CLI. Treat input, proposals and saved proof reports as untrusted."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from .compiler import library, optimize
from .forge import forge
from .frontend import load_input
from .ir import loads, require
from .proof import prove_rule, whole
from .rtl import check_rtl, sat_files

ERRORS = (
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    RecursionError,
    OSError,
    subprocess.SubprocessError,
)


def dump(x):
    return json.dumps(x, indent=2, allow_nan=False) + "\n"


def check(source, target):
    before, orig = load_input(source.read_bytes(), source.suffix[1:])
    after, gate = load_input(target.read_bytes(), target.suffix[1:])
    if target.suffix == ".v":
        # A bare HDL artifact cannot introduce assumptions. Use only the original contract.
        after = replace(after, legal=before.legal)
    return {"whole": whole(before, after), "rtl": check_rtl(before, orig, gate)}


def compile_file(args):
    raw = args.source.read_bytes()
    fmt = args.source.suffix[1:]
    require(fmt in ("v", "json"), "source must end in .v or .json")
    out = args.out
    # Never follow or overwrite an old report, caller file or partially written job.
    out.mkdir(parents=True, exist_ok=False)
    try:
        d, orig = load_input(raw, fmt)
        rules = library(loads(args.rules.read_bytes()))
        changed, gate, report = optimize(d, rules, orig, args.seed, args.mhz, args.steps)
    except ERRORS as exc:
        (out / ("result." + fmt)).write_bytes(raw)
        report = {"decision": "keep", "reason": str(exc), "gain_pct": 0}
        (out / "report.json").write_text(dump(report))
        print(dump(report), end="")
        return 2
    (out / "source.v").write_bytes(orig.encode())
    if fmt == "json":
        (out / "result.json").write_bytes(
            raw if report["decision"] == "keep" else dump(changed.data()).encode()
        )
    if report["decision"] == "replace":
        for n, s in sat_files(d, orig, gate).items():
            (out / n).write_bytes(s.encode())
    (out / "report.json").write_text(dump(report))
    (out / "result.v").write_bytes(gate.encode())
    print(
        dump(
            {
                k: v
                for k, v in report.items()
                if k in ("decision", "reason", "gain_pct", "before", "after")
            }
        ),
        end="",
    )
    return 0 if report["decision"] == "replace" else 2


def main(argv=None):
    ap = argparse.ArgumentParser(prog="traceforge", description=__doc__)
    commands = ap.add_subparsers(required=True, dest="cmd")
    prove = commands.add_parser("prove", help="reconstruct every rule obligation")
    prove.add_argument("rules", type=Path)
    cmp = commands.add_parser("check", help="compare two artifacts without a rule list or model")
    cmp.add_argument("source", type=Path)
    cmp.add_argument("target", type=Path)
    opt = commands.add_parser("optimize", help="emit a transactional rewrite and replay files")
    opt.add_argument("source", type=Path)
    opt.add_argument("--rules", required=True, type=Path)
    opt.add_argument("--out", required=True, type=Path)
    opt.add_argument("--seed", default=19, type=int)
    opt.add_argument("--mhz", default=50, type=int)
    opt.add_argument("--steps", default=1, type=int)
    build = commands.add_parser("forge", help="check proposed replacements against their source")
    build.add_argument("source", type=Path)
    build.add_argument("--proposals", required=True, type=Path)
    build.add_argument("--also", nargs="*", default=[])
    build.add_argument("--out", required=True, type=Path)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "forge":
            design, text = load_input(args.source.read_bytes(), args.source.suffix[1:])
            proposals = loads(args.proposals.read_bytes())
            rules, checks = forge(design, text, proposals, args.also)
            args.out.mkdir(parents=True, exist_ok=False)
            (args.out / "checks.json").write_text(dump(checks))
            (args.out / "rules.json").write_text(dump(rules))
            print(f"Admitted {len(rules)} typed rules from {len(checks)} proposals.")
            return 0 if rules else 2
        if args.cmd == "prove":
            rules = library(loads(args.rules.read_bytes()))
            require(rules, "empty library")
            proofs = {r.name: prove_rule(r) for r in rules}
            print(dump(proofs), end="")
            return (
                0 if all(q["counterexample"]["result"] == "unsat" for q in proofs.values()) else 1
            )
        if args.cmd == "check":
            print(dump(check(args.source, args.target)), end="")
            return 0
        return compile_file(args)
    except ERRORS as exc:
        print(f"traceforge: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
