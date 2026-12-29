"""Validate and package the fixed panel. This program never fits a model."""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
import statistics
from collections import Counter
from pathlib import Path

from traceforge_rtl.common import digest, dump, read, require

from .pin import ENGINE
from .run import READBACK, SEEDS, check, inputs

FOLDER = Path("rtl_study")
PROOFS = Path("proofs/rtl")


def is_learned(r):
    return any(p.get("origin") for attempt in r["attempts"] for p in attempt["plans"])


def paired(a, b):
    require(len(a) == len(b) == len(SEEDS), "missing placement pair")
    for gold, gate, seed in zip(a, b, SEEDS):
        for row in (gold, gate):
            require(
                row["seed"] == seed
                and row["mhz"] == 50
                and row["meets"]
                and math.isfinite(row["fmax_mhz"])
                and row["fmax_mhz"] >= 50,
                "unpaired or missed clock",
            )
            require(row["used"]["ICESTORM_LC"] == row["cells"] > 0, "wrong area unit")
        if not (
            gold["cells"] > gate["cells"]
            and all(gate["used"][k] <= v for k, v in gold["used"].items())
        ):
            return 0
    return min(100 * (x["cells"] - y["cells"]) / x["cells"] for x, y in zip(a, b))


def category(r):
    if r["decision"] == "replace":
        return "accepted"
    if any(t["status"] != "ok" for t in r["costs"] if t["tool"] in ("z3", "cvc5")):
        return "uncertain search"
    reason = r["reason"]
    if "unknown," in reason:
        return "unknown value"
    if "parameterized" in reason:
        return "parameterized top"
    if "strict routed" in reason:
        return "area tie or increase"
    if "misses clock" in reason:
        return "baseline timing"
    if "no applicable" in reason:
        return "no proposal"
    if "syntax error" in reason:
        return "frontend syntax"
    if "yosys returned" in reason:
        return "unsupported state or cell"
    raise ValueError("unclassified decision " + reason)


def record(item, group, raw):
    name, r = item["name"], item["report"]
    require(
        item["engine"] == ENGINE and item["source_sha256"] == r["source_sha256"] == digest(raw),
        "source provenance",
    )
    require(
        r["state"] == "complete"
        and r["decision"] in ("keep", "replace")
        and len(r["attempts"]) <= 1
        and r["seeds"] == list(SEEDS)
        and r["mhz"] == 50
        and r["tries"] == 1
        and r["learned"]
        and r["readback"] == (name in READBACK),
        "job setup",
    )
    accepted = r["decision"] == "replace"
    attempt = r["attempts"][0] if r["attempts"] else {}
    before = r.get("before", [])
    after = attempt.get("after", [])
    control = item.get("control", {})
    extra = None
    if accepted:
        require(r["gain_pct"] == paired(before, after) > 0 and r["after"] == after, "bad gain")
        require(
            item["audit"]["result_sha256"] == r["result_sha256"]
            and item["audit"]["gain_pct"] == r["gain_pct"]
            and item["audit"]["whole"] == item["audit"]["inactive_cuts"] == "unsat",
            "audit",
        )
        require(
            control["source_sha256"] == digest(raw) and control["available"], "control unavailable"
        )
        extra = paired(control["routes"], after)
        if is_learned(r):
            ab = item["ablated"]
            require(
                not ab["learned"]
                and ab["decision"] == "keep"
                and not ab["proposals"]
                and ab["source_sha256"] == ab["result_sha256"] == digest(raw),
                "ablation",
            )
    else:
        require(r["gain_pct"] == 0 and r["result_sha256"] == digest(raw), "failed transaction")
        if after:
            require(paired(before, after) == 0, "unexplained physical rejection")

    def first(rows, key):
        return rows[0][key] if rows else None

    def fmin(rows):
        return round(min(x["fmax_mhz"] for x in rows), 3) if rows else None

    norm = control.get("routes", [])
    return dict(
        group=group,
        design=name,
        outcome=category(r),
        sites=len(r.get("sites", [])),
        candidates=r.get("proposals", 0),
        proved=int(bool(attempt.get("whole"))),
        source_lc=first(before, "cells"),
        control_lc=first(norm, "cells"),
        trial_lc=first(after, "cells"),
        source_min_mhz=fmin(before),
        control_min_mhz=fmin(norm),
        trial_min_mhz=fmin(after),
        gain_pct=r["gain_pct"],
        beats_control=bool(extra) if accepted else None,
        seconds=r["seconds"],
        control_seconds=control.get("seconds", 0),
        ablation_seconds=item.get("ablated", {}).get("seconds", 0),
        failed_tool_calls=sum(c["status"] != "ok" for c in r["costs"]),
        source_sha256=r["source_sha256"],
        result_sha256=r["result_sha256"],
    )


def summarize(rows):
    groups = {}
    for name in ("examples", "rtlopt", "yosys", "all"):
        cases = [r for r in rows if r["group"] == name or name == "all"]
        groups[name] = dict(
            count=len(cases),
            proved=sum(r["proved"] for r in cases),
            accepted=sum(r["gain_pct"] > 0 for r in cases),
            beats_control=sum(bool(r["beats_control"]) for r in cases),
            mean_gain_pct=statistics.mean(r["gain_pct"] for r in cases),
            elapsed_seconds=round(sum(r["seconds"] for r in cases), 3),
            control_seconds=round(sum(r["control_seconds"] for r in cases), 3),
            ablation_seconds=round(sum(r["ablation_seconds"] for r in cases), 3),
            outcomes=dict(sorted(Counter(r["outcome"] for r in cases).items())),
        )
    return dict(compiler=ENGINE, groups=groups)


def safe(path, data):
    raw = gzip.decompress(data) if path.suffix == ".gz" else data
    for token in (
        b"/Users/",
        b"/home/",
        b"/private/var/",
        b"/var/folders/",
        b"github_pat_",
        b"ghp_",
        b"BEGIN PRIVATE KEY",
    ):
        require(token not in raw, f"nonportable path or secret in {path}")
    if path.exists():
        require(path.read_bytes() == data, "existing file differs " + str(path))
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def publish(panel=None, audits=None):
    import io

    cases = [(group, n, b) for group in ("examples", "rtlopt", "yosys") for n, b in inputs(group)]
    require(len(cases) == len({n for _, n, _ in cases}) == 58, "panel membership")
    ledger = FOLDER / "decisions.json.gz"
    if panel is not None:
        require(audits is not None, "missing independent checks")
        items = []
        for _, name, raw in cases:
            job = panel / name
            item = read(panel / (name + ".row.json"))
            r = check(job, name, raw)
            require(item["report"] == r, "report changed")
            if r["decision"] == "replace":
                item["audit"] = read(audits / (name + ".json"))
                for file in ["source.v", "result.v", "report.json", "report.html", *r["files"]]:
                    safe(PROOFS / name / file, (job / file).read_bytes())
            items.append(item)
        payload = gzip.compress(dump(items).encode(), mtime=0)
        safe(ledger, payload)
    items = json.loads(gzip.decompress(ledger.read_bytes()))
    rows = []
    for (group, name, raw), item in zip(cases, items, strict=True):
        require(name == item["name"], "panel order")
        rows.append(record(item, group, raw))
        if item["report"]["decision"] == "replace":
            require(check(PROOFS / name, name, raw) == item["report"], "evidence link")
    table = io.StringIO()
    writer = csv.DictWriter(table, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    summary = summarize(rows)
    for file, content in [("results.csv", table.getvalue()), ("summary.json", dump(summary))]:
        path = FOLDER / file
        if panel is None:
            require(path.read_text() == content, "different " + file)
        else:
            safe(path, content.encode())
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-jobs", type=Path)
    parser.add_argument("--audits", type=Path)
    args = parser.parse_args()
    print(dump(publish(args.from_jobs, args.audits)), end="")
