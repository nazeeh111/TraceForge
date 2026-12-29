"""Fail-closed acceptance transaction shared by the CLI and the native pass."""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path

from .backend import elaborate, emit, whole
from .certify import certify
from .common import Tools, digest, dump, read, require
from .explain import describe, illustrations
from .mapped import verify_map
from .physical import improvement, route, synth
from .readback import readback
from .report import render
from .search import discover

FAILURES = (
    ValueError,
    OSError,
    TypeError,
    KeyError,
    AttributeError,
    IndexError,
    RecursionError,
    OverflowError,
    StopIteration,
)
SCHEMA = "traceforge-rtl/2"


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        tmp = Path(pending.name)
        pending.write(data)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def valid_budget(mhz, seeds, tries, timeout):
    require(type(mhz) is int and 1 <= mhz <= 1000, "clock outside 1..1000 MHz")
    require(
        1 <= len(seeds) <= 16
        and all(type(s) is int and 0 <= s < 2**31 for s in seeds)
        and len(set(seeds)) == len(seeds),
        "supply 1..16 distinct nonnegative seeds",
    )
    require(type(tries) is int and 1 <= tries <= 32, "candidate budget outside 1..32")
    require(type(timeout) is int and 1 <= timeout <= 7200, "timeout outside 1..7200 seconds")


def export(root, out, seeds, kind, verify_bitmap):
    names = ["site.smt2", "check.ys", "whole-v.cnf.gz", "clocked.v", "pins.pcf"]
    if kind == "il":
        names += ["result.v", "check-rtlil.ys", "whole-il.cnf.gz"]
    for key in ("source", "result"):
        names.extend(f"{key}-{suffix}" for suffix in ("synth.ys", "net.json.gz", "mapped.smt2"))
        for seed in seeds:
            names.extend(f"{key}-{seed}.{suffix}" for suffix in ("json", "asc.gz"))
    if verify_bitmap:
        for seed in seeds:
            names.extend(
                f"result-{seed}-{suffix}"
                for suffix in ("extracted.v", "readback.ys", "routed.cnf.gz")
            )
    manifest = {}
    for name in names:
        data = (root / name).read_bytes()
        atomic(out / name, data)
        manifest[name] = digest(data)
    return manifest


def clean_error(exc, root):
    return str(exc).replace(str(root), "<job>")[:800]


def optimize(
    raw,
    out,
    *,
    kind="v",
    top=None,
    mhz=50,
    seeds=(19,),
    tries=3,
    timeout=600,
    inspect=False,
    verify_bitmap=False,
    learned=True,
    notify=None,
):
    """Publish result only after every gate has passed. Never reuse an existing job."""
    valid_budget(mhz, seeds, tries, timeout)
    require(kind in ("v", "il"), "unknown source kind")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    atomic(out / ("source." + kind), raw)
    started = time.monotonic()
    report = dict(
        schema=SCHEMA,
        kind=kind,
        source_sha256=digest(raw),
        decision="keep",
        gain_pct=0,
        device="iCE40 HX8K CT256",
        mhz=mhz,
        seeds=list(seeds),
        tries=tries,
        timeout=timeout,
        inspect=inspect,
        readback=verify_bitmap,
        learned=learned,
        attempts=[],
        notes=[],
        state="running",
    )

    def status(phase):
        report["phase"] = phase
        report["seconds"] = round(time.monotonic() - started, 3)
        atomic(out / "report.json", dump(report).encode())
        if notify:
            notify(phase)

    with tempfile.TemporaryDirectory(prefix="traceforge-") as tmp:
        root = Path(tmp)
        tools = Tools(root, timeout)
        report["costs"] = tools.costs
        try:
            status("Elaborating module")
            g = elaborate(tools, raw, kind, top)
            report.update(top=g.top, ports=g.ports, sites=[g.describe(s) for s in g.sites()])
            status(f"Checking visibility at {len(g.sites())} arithmetic sites")
            options = discover(g, tools, report["notes"], learned=learned)
            report["proposals"] = len(options)
            report["counterexamples"] = illustrations(g, tools, options, report["notes"])
            require(options, "no applicable opportunity in the search budget")
            baseline = None
            for index, plans in enumerate(options[:tries]):
                row = dict(
                    plans=plans,
                    sites=describe(g, plans),
                    status="probing",
                    cost_start=len(tools.costs),
                )
                report["attempts"].append(row)
                try:
                    status(f"Proving candidate {index + 1}")
                    edited, smt, claims = certify(g, plans, tools)
                    (root / "site.smt2").write_text(smt)
                    row["obligations"] = claims
                    row["site_sha256"] = digest(smt.encode())
                    emit(tools, edited)
                    row["whole"] = whole(tools, g, kind)
                    if inspect:
                        row["status"] = "proved only"
                        continue
                    if baseline is None:
                        # A baseline failure blocks *all* alternatives.
                        status("Checking the original FPGA implementation")
                        mod, sha = synth(tools, g, "source", kind)
                        report["source_net"] = sha
                        report["source_mapped"] = verify_map(tools, g, mod, "source")
                        report["before"] = []
                        for seed in seeds:
                            status(f"Routing original with seed {seed}")
                            report["before"].append(route(tools, "source", mhz, seed))
                        require(
                            all(r["meets"] for r in report["before"]),
                            "original misses clock target",
                        )
                        baseline = report["before"]
                    status(f"Checking candidate {index + 1} after FPGA mapping")
                    mod, sha = synth(tools, g, "result", kind)
                    row["result_net"] = sha
                    row["result_mapped"] = verify_map(tools, g, mod, "result")
                    row["after"] = []
                    for seed in seeds:
                        status(f"Routing candidate {index + 1} with seed {seed}")
                        row["after"].append(route(tools, "result", mhz, seed))
                    gain = improvement(baseline, row["after"])
                    if verify_bitmap:
                        row["readback"] = []
                        for routed in row["after"]:
                            status(f"Proving the routed configuration for seed {routed['seed']}")
                            row["readback"].append(
                                readback(tools, kind, routed["seed"], routed["route_sha256"])
                            )
                    artifacts = export(root, out, seeds, kind, verify_bitmap)
                    winner = (root / ("result." + kind)).read_bytes()
                    require(
                        digest(winner) == row["whole"][kind]["result_sha256"],
                        "output changed after proof",
                    )
                    row["status"] = "accepted"
                    report.update(
                        decision="replace",
                        accepted=index,
                        after=row["after"],
                        gain_pct=gain,
                        reason="proved and smaller on every requested placement",
                        files=artifacts,
                    )
                    break
                except FAILURES as exc:
                    row.update(status="rejected", reason=clean_error(exc, root))
                    if "source_net" in report and baseline is None:
                        raise
                finally:
                    row["cost_end"] = len(tools.costs)
            if report["decision"] == "keep":
                report["reason"] = (
                    "proof-only inspection" if inspect else report["attempts"][-1]["reason"]
                )
        except FAILURES as exc:
            report.update(decision="keep", reason=clean_error(exc, root), gain_pct=0)
        result = winner if report["decision"] == "replace" else raw
        atomic(out / ("result." + kind), result)
        report.update(state="complete", result_sha256=digest(result))
        status("Finished")
        atomic(out / "report.html", render(report, raw).encode())
    return report


def identical(a, b, label):
    def canonical(value):
        return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))

    require(canonical(a) == canonical(b), f"changed {label}")


def compare_evidence(saved, fresh, route_again):
    # Check regenerated facts, including every accepted physical claim. Timing
    # measurements of the host process are observations and can vary by run.
    index = saved["accepted"]
    require(len(fresh["attempts"]) == index + 1, "candidate did not reproduce")
    require(
        len(saved["attempts"]) == index + 1 and saved["attempts"][index]["status"] == "accepted",
        "invalid saved acceptance",
    )
    entry, actual = saved["attempts"][index], fresh["attempts"][index]
    require(
        actual["status"] == ("accepted" if route_again else "proved only"),
        actual.get("reason", "failed replay"),
    )
    for key in ("plans", "sites", "obligations", "whole", "site_sha256"):
        identical(actual[key], entry[key], key)
    for key in (
        "top",
        "device",
        "kind",
        "ports",
        "sites",
        "proposals",
        "learned",
        "readback",
        "mhz",
        "seeds",
    ):
        identical(fresh[key], saved[key], key)
    require(actual["site_sha256"] == saved["files"]["site.smt2"], "different site proof")
    require(
        saved["result_sha256"] == actual["whole"][saved["kind"]]["result_sha256"],
        "different verified result",
    )
    if route_again:
        require(fresh["decision"] == "replace", "no routed winner")
        for key in (
            "before",
            "after",
            "source_net",
            "source_mapped",
            "gain_pct",
            "accepted",
            "files",
            "reason",
        ):
            identical(fresh[key], saved[key], key)
        for a, b in zip(fresh["attempts"], saved["attempts"], strict=True):

            def facts(record):
                return {k: v for k, v in record.items() if k not in ("cost_start", "cost_end")}

            identical(facts(a), facts(b), "candidate record")


def replay(job, *, source=None, route_again=True, notify=None):
    """Rebuild from source without executing any supplied scripts or tool arguments."""
    job = Path(job)
    saved = read(job / "report.json")
    require(
        saved["schema"] == SCHEMA
        and saved["state"] == "complete"
        and saved["decision"] == "replace",
        "a complete accepted bundle is required",
    )
    kind = saved["kind"]
    require(kind in ("v", "il"), "invalid source type")
    raw = (job / ("source." + kind)).read_bytes()
    if source is not None:
        require(raw == Path(source).read_bytes(), "different caller source")
    require(digest(raw) == saved["source_sha256"], "source digest mismatch")
    result = (job / ("result." + kind)).read_bytes()
    require(digest(result) == saved["result_sha256"], "result digest mismatch")
    for name, sha in saved["files"].items():
        require(
            re.fullmatch(r"[a-z0-9][a-z0-9.\-]+", name)
            and not (job / name).is_symlink()
            and digest((job / name).read_bytes()) == sha,
            "changed evidence",
        )
    seeds = saved["seeds"]
    valid_budget(saved["mhz"], seeds, saved["tries"], saved["timeout"])
    index = saved["accepted"]
    require(type(index) is int and 0 <= index < saved["tries"], "invalid winner")
    require(
        all(type(saved[k]) is bool for k in ("learned", "readback", "inspect"))
        and not saved["inspect"],
        "invalid run settings",
    )
    with tempfile.TemporaryDirectory(prefix="tf-replay-") as tmp:
        out = Path(tmp) / "rebuilt"
        fresh = optimize(
            raw,
            out,
            kind=kind,
            top=saved["top"],
            mhz=saved["mhz"],
            seeds=seeds,
            tries=index + 1,
            timeout=saved["timeout"],
            inspect=not route_again,
            verify_bitmap=saved["readback"],
            learned=saved["learned"],
            notify=notify,
        )
        compare_evidence(saved, fresh, route_again)
    return dict(equivalent=True, routed=route_again, result_sha256=digest(result), top=saved["top"])
