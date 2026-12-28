"""Re-synthesize exact measured harnesses for the independent mapped-logic audit."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import tempfile
from collections import Counter
from pathlib import Path

from traceforge.ir import Design, digest, encode, require
from traceforge.proof import run
from traceforge.rtl import harness, verilog

from .common import Clock, atomic, read, sha, write
from .evaluate import PANELS, STEPS, panel, stable
from .freeze import check
from .measure import versions

CMD = "read_verilog top.v; synth_ice40 -top tf_top -json net.json; check -assert"


def programs():
    subjects = [r["design"] for p in PANELS for r in panel(p)]
    for p in sorted(STEPS.glob("*.json")):
        item = stable(p)
        require(item["status"] == "proved", "unexpected missing proof")
        subjects.append(item["changed"])
    by_hash = {}
    for data in subjects:
        d = Design.read(data)
        code = (verilog(d) + "\n" + harness(d)).encode("ascii")
        h = hashlib.sha256(code).hexdigest()
        require(by_hash.setdefault(h, (data, code)) == (data, code), "ambiguous harness")
    return by_hash


def synthesize(text):
    with tempfile.TemporaryDirectory() as root:
        (Path(root) / "top.v").write_bytes(text)
        run(["yosys", "-q", "-p", CMD], cwd=root, seconds=900)
        top = read(Path(root) / "net.json")["modules"]["tf_top"]
    cells = []
    for c in top["cells"].values():
        pins = c["connections"]
        require(all(len(x) == 1 for x in pins.values()), "expected scalar primitives")
        cells.append([c["type"], c["parameters"], {p: v[0] for p, v in pins.items()}])
    # Retain all logic, configuration, wiring and interface information. Drop file paths,
    # instance names, unused library definitions and debugging attributes.
    return dict(ports=top["ports"], cells=sorted(cells, key=encode))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", type=Path, default=Path(".work/mapped"))
    ap.add_argument("--limit", type=int)
    opts = ap.parse_args()
    out = opts.work.resolve()
    require(Path(".work").resolve() in out.parents, "use a subdirectory of .work")
    freeze = check()
    engine = versions()["yosys"]
    keys = [read(p)["key"] for p in Path("results/routes").glob("*.json")]
    require(all(k["flow"]["versions"]["yosys"] == engine for k in keys), "wrong Yosys")
    cases = programs()
    require({k["sha256"] for k in keys} == set(cases), "measured implementations differ")
    print(len(cases), "unique harnesses", flush=True)
    data = []
    kinds = Counter()
    for i, (h, (design, raw)) in enumerate(cases.items(), 1):
        key = dict(design_sha256=digest(design), harness_sha256=h, yosys=engine, command=CMD)
        file = out / "jobs" / (h + ".json")
        if not file.exists():
            clock = Clock()
            net = synthesize(raw)
            item = dict(key=key, net=net, cost=clock.elapsed())
            write(file, {**item, "seal": digest(item)})
        item = stable(file)
        require(item["key"] == key, "incompatible synthesis checkpoint")
        net = item["net"]
        kinds.update(c[0] for c in net["cells"])
        row = {"key": key, "net": net}
        data.append(encode(row) + "\n")
        if i <= 2 or i % 10 == 0:
            print(i, design["name"], dict(kinds), flush=True)
        if opts.limit and i >= opts.limit:
            break
    dest = out / ("sample.jsonl.gz" if opts.limit else "netlists.jsonl.gz")
    atomic(dest, gzip.compress("".join(sorted(data)).encode(), compresslevel=8, mtime=0))
    info = dict(freeze=freeze, sha256=sha(dest), implementations=len(data), primitives=dict(kinds))
    write(dest.with_suffix(".receipt.json"), info)
    print(json.dumps(info))


if __name__ == "__main__":
    main()
