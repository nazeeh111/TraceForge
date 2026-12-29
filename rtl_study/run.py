"""Checkpointed, frozen RTL evaluation. Run at the repository root.

A resumed job must verify its own pin, inputs, compiler configuration, decision,
and every file digest. Incomplete attempts are retained for diagnosis.
"""

from __future__ import annotations

import argparse
import gzip
import json
import subprocess
import tempfile
import time
from pathlib import Path

from traceforge_rtl.backend import elaborate, emit, whole
from traceforge_rtl.common import Tools, digest, dump, read, require
from traceforge_rtl.mapped import verify_map
from traceforge_rtl.physical import route, synth
from traceforge_rtl.pipeline import FAILURES, atomic, optimize

from .pin import ENGINE

SEEDS = (19, 7, 43)
READBACK = {"rtlopt-add_sub", "example-interleaved"}
LOCAL = Path("examples/rtl")
ROOT = Path("rtl_study")


def check_compiler():
    """Bind the actual imported deployment code to the reviewed Git revision."""
    import traceforge_rtl as package

    for path in Path(package.__file__).resolve().parent.iterdir():
        if path.is_file() and path.suffix in {".py", ".cc", ".json"}:
            obj = f"{ENGINE}:src/traceforge_rtl/{path.name}"
            expected = subprocess.check_output(["git", "show", obj])
            require(expected == path.read_bytes(), "compiler drift at " + path.name)


def inputs(section):
    if section == "examples":
        for p in sorted(LOCAL.glob("*.sv")):
            yield "example-" + p.stem, p.read_bytes()
        yield "llvm-add_and_xor", Path("examples/transfer/original.v").read_bytes()
        return
    records = json.loads(gzip.decompress((ROOT / f"{section}.json.gz").read_bytes()))
    require(len(records) == {"rtlopt": 40, "yosys": 10}[section], "wrong corpus size")
    if section == "rtlopt":
        reference = {
            row["path"]: row["sha256"] for row in read(Path("results/coverage.json"))["rows"]
        }
        require(reference == {r["path"]: r["sha256"] for r in records}, "wrong external revision")
    for r in records:
        raw = r["source"].encode()
        require(digest(raw) == r["sha256"], "changed HDL")
        yield section + "-" + Path(r["path"]).stem, raw


def check(job, name, raw, learned=True):
    r = read(job / "report.json")
    require(r["schema"] == "traceforge-rtl/2" and r["state"] == "complete", "incomplete " + name)
    require(
        (job / "source.v").read_bytes() == raw and r["source_sha256"] == digest(raw), "wrong input"
    )
    require(
        r["seeds"] == list(SEEDS)
        and r["mhz"] == 50
        and r["tries"] == 1
        and r["timeout"] == 600
        and r["learned"] is learned
        and r["readback"] == (name in READBACK)
        and not r["inspect"],
        "wrong settings",
    )
    result = (job / "result.v").read_bytes()
    require(digest(result) == r["result_sha256"], "wrong output")
    if r["decision"] == "replace":
        require(
            r["attempts"][0]["status"] == "accepted" and len(r["after"]) == len(SEEDS), "unproved"
        )
        for filename, sha in r["files"].items():
            require(
                filename == Path(filename).name and digest((job / filename).read_bytes()) == sha,
                "wrong evidence",
            )
        if name in READBACK:
            require(
                [x["seed"] for x in r["attempts"][0]["readback"]] == list(SEEDS), "missing readback"
            )
    else:
        require(
            r["decision"] == "keep" and raw == result and r["gain_pct"] == 0, "changed original"
        )
    return r


def normalized(raw):
    """Control for the effect of normalization alone, including Verilog emission."""
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="tf-null-") as td:
        t = Tools(Path(td))
        rec = {"source_sha256": digest(raw), "costs": t.costs, "routes": []}
        try:
            g = elaborate(t, raw, "v", None)
            emit(t, g)
            rec["whole"] = whole(t, g, "v")
            mod, sha = synth(t, g, "result", "v")
            rec["net"] = sha
            rec["mapped"] = verify_map(t, g, mod, "result")
            for seed in SEEDS:
                rec["routes"].append(route(t, "result", 50, seed))
            require(all(z["meets"] for z in rec["routes"]), "normalized control missed target")
            rec["available"] = True
        except FAILURES as exc:
            rec.update(available=False, reason=str(exc).replace(td, "<job>")[:500])
    rec["seconds"] = round(time.monotonic() - start, 4)
    return rec


def handle(out, name, raw):
    def notify(phase):
        print(name, phase, flush=True)

    job = out / name
    if not job.exists():
        optimize(
            raw, job, mhz=50, seeds=SEEDS, tries=1, verify_bitmap=name in READBACK, notify=notify
        )
    report = check(job, name, raw)
    item = dict(name=name, engine=ENGINE, source_sha256=digest(raw), report=report)
    if report["decision"] == "replace":
        control = out / (name + ".control.json")
        if not control.exists():
            notify("measuring unedited round trip")
            atomic(control, dump(normalized(raw)).encode())
        item["control"] = read(control)
        require(item["control"]["source_sha256"] == digest(raw), "control mismatch")
        if any(p.get("origin") for p in report["attempts"][0]["plans"]):
            ablated = out / (name + ".ablated")
            if not ablated.exists():
                optimize(
                    raw,
                    ablated,
                    mhz=50,
                    seeds=SEEDS,
                    tries=1,
                    verify_bitmap=name in READBACK,
                    learned=False,
                    notify=notify,
                )
            item["ablated"] = check(ablated, name, raw, False)
    summary = out / (name + ".row.json")
    if summary.exists():
        require(read(summary) == item, "stale row " + name)
    else:
        atomic(summary, dump(item).encode())
    print(
        name, report["decision"], round(report["gain_pct"], 2), report["reason"][:140], flush=True
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument("--section", choices=["examples", "rtlopt", "yosys", "all"], default="all")
    ap.add_argument("--only", nargs="+", help="subset of file identifiers for a resumed run")
    args = ap.parse_args()
    check_compiler()
    sections = ("examples", "rtlopt", "yosys") if args.section == "all" else (args.section,)
    jobs = {name: raw for section in sections for name, raw in inputs(section)}
    names = args.only or list(jobs)
    require(len(names) == len(set(names)) and set(names) <= jobs.keys(), "duplicate or unknown row")
    args.out.mkdir(exist_ok=True, parents=True)
    for name in names:
        handle(args.out, name, jobs[name])


if __name__ == "__main__":
    main()
