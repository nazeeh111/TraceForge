#!/usr/bin/env python3
"""Rebuild the learned rule from a frozen decision and deploy it without inference."""

from __future__ import annotations

import argparse
import gzip
import json
import subprocess
import sys
from pathlib import Path

from traceforge.frontend import load_input
from traceforge.ir import Design, loads, require
from traceforge.rtl import verilog

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples/transfer"


def read(path):
    return loads((ROOT / path).read_bytes())


def replay(output):
    source = read(EX / "source.json")
    known = {r["design"]["name"]: r["design"] for r in read("data/discovery.json")["rows"]}
    require(source == known[source["name"]], "source mismatch")
    original = EX / "original.v"
    consumer, text = load_input(original.read_bytes(), "v")
    target = next(
        r for r in read("data/screen.json")["rows"] if r["design"]["name"] == consumer.name
    )
    require(
        (target["origin"], target["function"]) == ("llvm/llvm-project", "add_and_xor")
        and text == verilog(Design.read(target["design"])),
        "consumer mismatch",
    )
    with gzip.open(ROOT / "results/search/success-11.jsonl.gz", "rt") as f:
        event = next(e for e in map(json.loads, f) if e["id"] == source["name"])
    proposed = read(EX / "proposals.json")[0]
    require(
        event["selected"] == 11
        and event["attempts"][0]["action"] == 11
        and read("data/bank.json")["actions"][11] == proposed["rhs"],
        "missing model provenance",
    )
    output.mkdir(exist_ok=False, parents=True)

    def run(*args):
        subprocess.run([sys.executable, "-m", "traceforge", *args], check=True)

    run(
        "forge",
        EX / "source.json",
        "--proposals",
        EX / "proposals.json",
        "--also",
        "8u",
        "--out",
        output / "forged",
    )
    generated = read(output / "forged/rules.json")
    require(
        len(generated) == 2 and generated[1] in read("rules/success-11.json"), "unrecognized rule"
    )
    run("optimize", original, "--rules", output / "forged/rules.json", "--out", output / "transfer")
    result = output / "transfer/result.v"
    report = read(output / "transfer/report.json")
    require(
        report["decision"] == "replace" and report["steps"][0]["site"]["rule"] == generated[1],
        "different decision",
    )
    subprocess.run([sys.executable, "-I", ROOT / "scripts/check_transfer.py", result], check=True)
    print("Verified the frozen first choice on a separate all-input design without inference.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path, help="a new directory")
    replay(ap.parse_args().out.resolve())
