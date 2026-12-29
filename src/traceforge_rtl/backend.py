"""Elaborate a self-contained top. Reopen the deliverable for SAT and routing."""

from __future__ import annotations

import gzip
import re

from .common import digest, dump, identifier, read, require
from .graph import Graph, interface
from .logic import Formula, any_of

NORMALIZE = (
    "proc; select -assert-none m:* t:$*ff* t:$*latch* t:$mem* t:$sr t:$fsm; "
    "flatten -noscopeinfo; opt_clean; check -assert; scc -expect 0"
)
VERIFIED = "SAT proof finished - no model found: SUCCESS!"


def read_source(file):
    if file.endswith(".il"):
        return f"read_rtlil {file}"
    return f"read_verilog -sv -noautowire {file}"


def no_external_files(raw):
    require(0 < len(raw) <= 2**20, "Verilog file outside input budget")
    # This limits the supported compilation unit. Yosys is a native compiler,
    # not a sandbox. Treat input files as trusted source code.
    require(
        not re.search(rb"`\s*include|\$(readmem|fopen|system|fread)|translate[_ ]off", raw, re.I),
        "requires self-contained synthesizable source",
    )
    require(b"\0" not in raw, "binary source")


def elaborate(tools, raw, kind, top):
    root = tools.root
    require(kind in ("v", "il"), "unknown source format")
    if kind == "v":
        no_external_files(raw)
    else:
        require(0 < len(raw) <= 16 * 2**20, "RTLIL size limit")
    file = "source." + kind
    (root / file).write_bytes(raw)
    target = "-top " + identifier(top) if top else "-auto-top"
    readable = "-readable " if "-readable" in tools.yosys("help write_rtlil") else ""
    command = (
        f"{read_source(file)}; write_rtlil {readable}inventory.il; hierarchy -check {target}; "
        f"{NORMALIZE}; write_json original.json"
    )
    tools.yosys(command)
    inventory = (root / "inventory.il").read_text()
    if not top:
        declared = set(re.findall(r"^module (\\\S+)", inventory, re.M))
        referenced = set(re.findall(r"^\s+cell (\\\S+)", inventory, re.M))
        require(len(declared - referenced) == 1, "ambiguous top, pass --top explicitly")
    require(
        not re.search(
            r"^\s*attribute \\(keep|keep_hierarchy|dont_touch|blackbox|whitebox) ", inventory, re.M
        ),
        "protected source hierarchy",
    )
    design = read(root / "original.json")
    require(len(design["modules"]) == 1, "cannot isolate top")
    inferred = next(iter(design["modules"]))
    require(top is None or top == inferred, "unexpected top")
    graph = Graph(design, inferred)
    if graph.unknown_defaults:
        f = Formula(graph)
        selected = any_of(f.default_hits)
        if f.check(tools, [selected], both=True) == ["sat"]:
            inputs = f.model(tools, selected, f.pi)
            require(False, f"reachable unknown default at input words {inputs}")
    return graph


def emit(tools, graph):
    root = tools.root
    (root / "edit.json").write_text(dump(graph.design))
    tools.yosys(
        f"read_json edit.json; hierarchy -check -top {graph.top}; opt -full; "
        "check -assert; scc -expect 0; write_rtlil result.il; write_verilog -noattr result.v"
    )


def miter(top, kind, outkind):
    identifier(top)
    commands = []
    for file, key in [("source." + kind, "gold"), ("result." + outkind, "gate")]:
        commands.extend(
            [
                read_source(file),
                f"hierarchy -check -top {top}",
                NORMALIZE,
                f"write_json {key}.json",
                f"rename {top} {key}",
                f"design -stash {key}",
            ]
        )
    commands.extend(
        [
            "design -copy-from gold gold",
            "design -copy-from gate gate",
            "miter -equiv -flatten gold gate compare",
            "hierarchy -check -top compare",
            "check -assert",
            "sat -verify -set-def-inputs -prove trigger 0 -dump_cnf whole.cnf compare",
        ]
    )
    return "\n".join(commands) + "\n"


def whole(tools, graph, kind):
    proofs = {}
    for outkind in ["v"] if kind == "v" else ["v", "il"]:
        script = "check" + ("-rtlil" if outkind == "il" else "") + ".ys"
        source = miter(graph.top, kind, outkind)
        (tools.root / script).write_text(source)
        log = tools.call(["yosys", "-QT", "-s", script])
        require(VERIFIED in log, "whole-module equivalence not proved")
        for key in ("gold", "gate"):
            module = read(tools.root / (key + ".json"))["modules"][graph.top]
            require(
                graph.ports == interface(module),
                "changed port names, order, ranges, direction or signedness",
            )
        answer = tools.call(["yices-sat", "whole.cnf"], codes=(0, 20))
        require(answer.strip().lower() == "unsat", "Yices did not confirm equivalence")
        cnf = (tools.root / "whole.cnf").read_bytes()
        (tools.root / ("whole-" + outkind + ".cnf.gz")).write_bytes(gzip.compress(cnf, mtime=0))
        proofs[outkind] = dict(
            yosys="unsat",
            yices="unsat",
            cnf_sha256=digest(cnf),
            result_sha256=digest((tools.root / ("result." + outkind)).read_bytes()),
        )
    return proofs
