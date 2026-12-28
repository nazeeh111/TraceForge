"""Run the entire post-hoc four-source pilot with pinned inputs and resumable receipts."""

import argparse
import hashlib
from pathlib import Path

from study.common import Clock, atomic, read, sha, write
from study.freeze import check
from traceforge.compiler import library
from traceforge.ir import digest, loads, require

from .semantic import optimize

SOURCES = tuple(f"sub_{w}bit" for w in (4, 8, 16, 32))
METHODS = ("empty", "witness-71", "expert")


def trial(tag, source, root):
    label = source.stem
    out = root / tag / label
    raw = source.read_bytes()
    libs = [] if tag == "empty" else loads(Path(f"rules/{tag}.json").read_bytes())
    plan = {
        "library": digest(libs),
        "source": sha(source),
        "method": tag,
        "code": sha("integration/semantic.py"),
        "widths": "native",
        "top": label,
        "seeds": [19, 7, 43],
        "mhz": 50,
    }
    cursor = out / "measure.json"
    if cursor.exists():
        saved = read(cursor)
        seal = saved.pop("seal")
        require(
            seal == digest(saved)
            and plan == saved["plan"]
            and saved["output"] == sha(out / "result.v"),
            "invalid previous native run",
        )
        return saved
    start = Clock()
    data, report = optimize(raw, label, library(libs))
    receipt = {
        "plan": plan,
        "report": report,
        "cost": start.elapsed(),
        "output": hashlib.sha256(data).hexdigest(),
    }
    require(report["decision"] == "replace" or data == raw, "fallback bytes changed")
    if "reason" in report and report["reason"] not in (
        "no semantic candidate",
        "no strict area improvement",
        "timing failure",
    ):
        raise RuntimeError(report["reason"])
    atomic(out / "result.v", data)
    write(cursor, {**receipt, "seal": digest(receipt)})
    return receipt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path("results/semantic"))
    opts = ap.parse_args()
    check()
    for name in SOURCES:
        for tag in METHODS:
            item = trial(tag, Path("examples/native") / (name + ".v"), opts.root)
            r = item["report"]
            print(
                name,
                tag,
                r["decision"],
                r.get("reason", ""),
                [(x["before"]["cells"], x["after"]["cells"]) for x in r["routes"]],
                item["cost"],
                flush=True,
            )


if __name__ == "__main__":
    main()
