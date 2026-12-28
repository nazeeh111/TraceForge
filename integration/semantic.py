"""Optional Yosys integration for two-operand combinational modules with auxiliary flags.

The module may implement the learned word expression using arbitrary bit-level
logic in the supported cell set. Positive matches require an actual SAT proof.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import random
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from traceforge.compiler import choose, library
from traceforge.ir import Design, Invalid, loads, name, names, require
from traceforge.proof import prove_rule, run
from traceforge.rtl import verilog
from traceforge.semantics import evaluate

ALLOWED = {
    "$" + s
    for s in "add sub neg pos mul not and or xor xnor shl shr sshl sshr mux logic_not logic_and logic_or reduce_and reduce_or reduce_xor reduce_xnor reduce_bool eq ne lt le gt ge".split()
}


def yosys(path, script, timeout=180):
    return run(["yosys", "-QT", "-p", script], cwd=path, seconds=timeout)


def interface(g):
    return [
        (
            k,
            p["direction"],
            len(p["bits"]),
            p.get("signed", 0),
            p.get("offset", 0),
            p.get("upto", 0),
        )
        for k, p in g["ports"].items()
    ]


def elaborate(root, top, source):
    name(top)
    require(len(source) <= 262144, "source too large")
    code = source.decode("ascii")
    require(
        not re.search(
            r"[\x60$]|\b(initial|posedge|negedge|inout|specify|parameter|defparam|tri|wand|wor)\b",
            code,
        ),
        "requires an isolated, fixed-size combinational source",
    )
    require(len(re.findall(r"\bmodule\b", code)) == 1, "expected a single module")
    require(
        not re.search(r"(?i)translate|synopsys|synthesis|pragma|full_case|parallel_case", code),
        "unsupported synthesis annotation",
    )
    (root / "input.v").write_bytes(source)
    ys = f"read_verilog -sv -noautowire input.v; hierarchy -check -top {top}; proc; flatten; opt_clean -purge; check -assert; write_json graph.json"
    yosys(root, ys)
    graph = loads((root / "graph.json").read_bytes())
    require(list(graph["modules"]) == [top], "hidden design units")
    g = graph["modules"][top]
    require(
        not g.get("memories") and not g.get("parameter_default_values") and len(g["cells"]) <= 4096,
        "memories, parameters or excessive cell count",
    )
    require(
        not any("init" in n.get("attributes", {}) for n in g["netnames"].values()), "initial state"
    )
    for cell in g["cells"].values():
        require(cell["type"] in ALLOWED, "outside the defined combinational cell set")
        for sig in cell["connections"].values():
            require(all(type(b) is int or b in ("0", "1") for b in sig), "undefined value")
    ports = g["ports"]
    ins = [k for k, p in ports.items() if p["direction"] == "input"]
    require(len(ins) == 2 and 3 <= len(ports) <= 10, "expected two operands plus outputs")
    for k, kind, w, signed, offset, upto in interface(g):
        name(k)
        require(
            kind in ("input", "output")
            and offset == upto == 0
            and 1 <= w <= 32
            and not k.startswith("tf")
            and not signed,
            "expected unsigned descending words",
        )
        require(all(type(b) is int or b in ("0", "1") for b in ports[k]["bits"]), "undefined port")
    w = len(ports[ins[0]]["bits"])
    require(2 <= w <= 32 and len(ports[ins[1]]["bits"]) == w, "incompatible operand widths")
    outs = [k for k, p in ports.items() if p["direction"] == "output" and len(p["bits"]) == w]
    require(len(outs) == 1, "expected one word result")
    return graph, ins, outs[0], w


def parse_samples(log, out, width, count):
    found = re.findall(
        r"^Eval result: \\?" + re.escape(out) + r" = ([^.\n]+)\.$", log, re.MULTILINE
    )
    require(len(found) == count, "incomplete simulation")
    result = []
    for text in found:
        if re.fullmatch(r"[0-9]+", text) and width == 32:
            # Yosys can emit bare decimal for nonnegative 32-bit constants.
            value = int(text)
            require(value < 1 << width, "out of range simulation")
        else:
            m = re.fullmatch(r"(\d+)'([01]+)", text)
            require(m and int(m[1]) == len(m[2]) == width, "unknown simulation result")
            value = int(m[2], 2)
        result.append(value)
    return result


def screen(root, top, ins, out, w, rules):
    # Sample values can only discard candidates. A passing sample cannot authorize an edit.
    viable = [
        r
        for r in rules
        if r.width == w and not r.signed and not r.when and names(r.lhs) == {"x", "y"}
    ]
    if not viable:
        return None
    m = 2**w - 1
    rng = random.Random(49807)
    probes = [(0, 0), (1, 0), (0, 1), (m, 1), (m, m), (1, m), (m >> 1, m >> 1)]
    probes.extend((rng.randrange(m + 1), rng.randrange(m + 1)) for _ in range(9))
    cmd = (
        "read_json graph.json; hierarchy -top "
        + top
        + "; "
        + "; ".join(f"eval -set {ins[0]} {a} -set {ins[1]} {b} -show {out}" for a, b in probes)
    )
    log = yosys(root, cmd)
    target = parse_samples(log, out, w, len(probes))
    for r in sorted(viable, key=lambda x: x.name):
        for x, y in itertools.permutations(ins):
            if all(
                evaluate(r.lhs, {"x": a, "y": b} if x == ins[0] else {"x": b, "y": a}, w, False)
                == v
                for (a, b), v in zip(probes, target, strict=True)
            ):
                return r, x, y
    return None


def link(root, top, port, hit):
    rule, x, y = hit
    local = prove_rule(rule)
    require(local["counterexample"]["result"] == "unsat", "unsound rule")
    w = rule.width
    match = Design("hypothesis", w, False, ("x", "y"), (("z", rule.lhs),), ())
    text = (
        verilog(match)
        + f"""
module tfcheck(input [{w - 1}:0] x, input [{w - 1}:0] y, output ok);
  wire [{w - 1}:0] actual, expected;
  {top} golden(.{x}(x), .{y}(y), .{port}(actual));
  hypothesis candidate(x,y,expected);
  assign ok = (actual == expected);
endmodule
"""
    )
    (root / "binding.v").write_text(text)
    script = (
        "read_verilog -sv input.v binding.v; hierarchy -check -top tfcheck; proc; "
        "flatten; opt_clean; check -assert; sat -verify -set-def-inputs -prove ok 1 tfcheck"
    )
    log = yosys(root, script)
    require("SAT proof finished - no model found: SUCCESS!" in log, "unproved semantic match")
    return dict(
        rule=rule.data(),
        bindings={"x": x, "y": y},
        local=local,
        matching="proved",
        match_script=script,
    )


def install(root, top, graph, out, hit):
    rule, x, y = hit
    # Fresh result bits have a single new driver. Retarget every sink, including flag logic.
    g = graph["modules"][top]
    ports = g["ports"]
    bits = ports[out]["bits"]
    inputs = ports[x]["bits"] + ports[y]["bits"]
    require(
        all(type(i) is int for i in bits)
        and len(set(bits)) == len(bits)
        and not set(bits) & set(inputs),
        "aliased result bits",
    )
    signals = [p["bits"] for p in ports.values()] + [v["bits"] for v in g["netnames"].values()]
    signals += [a for c in g["cells"].values() for a in c["connections"].values()]
    first = max(i for sig in signals for i in sig if type(i) is int) + 1
    replacement = list(range(first, first + len(bits)))
    translate = dict(zip(bits, replacement, strict=True))

    def mapped(v):
        return [translate.get(i, i) for i in v]

    for cell in g["cells"].values():
        for pin, sig in cell["connections"].items():
            if cell["port_directions"][pin] == "input":
                cell["connections"][pin] = mapped(sig)
    for n in [*ports.values(), *g["netnames"].values()]:
        n["bits"] = mapped(n["bits"])
    require("tfpatch" not in g["cells"] and top != "tfword", "internal name conflict")
    g["cells"]["tfpatch"] = {
        "hide_name": 0,
        "type": "tfword",
        "parameters": {},
        "attributes": {},
        "port_directions": {"x": "input", "y": "input", "z": "output"},
        "connections": {"x": ports[x]["bits"], "y": ports[y]["bits"], "z": replacement},
    }
    (root / "patch.json").write_text(json.dumps(graph))
    (root / "word.v").write_text(
        verilog(Design("tfword", rule.width, False, ("x", "y"), (("z", rule.rhs),), ()))
    )
    yosys(
        root,
        f"read_json patch.json; read_verilog word.v; hierarchy -check -top {top}; "
        "flatten; opt_clean -purge; check -assert; write_verilog -noattr result.v",
    )
    return (root / "result.v").read_bytes()


def final_proof(root, top, ports):
    script = ""
    for f, key in [("input", "gold"), ("result", "gate")]:
        script += f"read_verilog -sv -noautowire {f}.v; hierarchy -check -top {top}; proc; check -assert; "
        script += f"write_json {key}.json; rename {top} {key}; design -stash {key}; "
    script += (
        "design -copy-from gold gold; design -copy-from gate gate; miter -equiv -flatten gold gate m; "
        "hierarchy -check -top m; check -assert; sat -verify -prove trigger 0 -set-def-inputs -dump_cnf m.cnf m"
    )
    log = yosys(root, script)
    for key in ("gold", "gate"):
        info = loads((root / (key + ".json")).read_bytes())["modules"][top]
        require(ports == interface(info), "changed interface")
    require("SAT proof finished - no model found: SUCCESS!" in log, "unproved whole design")
    p = subprocess.run(
        ["yices-sat", "m.cnf"], cwd=root, timeout=180, text=True, capture_output=True
    )
    require(
        p.returncode in (0, 20) and p.stdout.strip().lower() == "unsat", "uncertain Yices check"
    )
    return dict(
        yosys="unsat",
        yices="unsat",
        script=script,
        cnf_sha256=hashlib.sha256((root / "m.cnf").read_bytes()).hexdigest(),
    )


def routed(root, src, top, ports, seed, mhz):
    # Unlike the homogeneous harness, flags are registered at their exact port widths.
    io = ["input tfclk"]
    body = []
    assigns = []
    connections = []
    for i, (key, kind, w, *_) in enumerate(ports):
        decl = f"[{w - 1}:0]"
        inp = kind == "input"
        direction = "input" if inp else "output reg"
        io.append(f"{direction} {decl} p{i}")
        body.append(("reg" if inp else "wire") + f" {decl} n{i};")
        connections.append(f".{key}(n{i})")
        assigns.append(f"n{i} <= p{i};" if inp else f"p{i} <= n{i};")
    wrapper = "\n".join(
        [
            "module tfharness(" + ", ".join(io) + ");",
            *body,
            top + " inst(" + ", ".join(connections) + ");",
            "always @(posedge tfclk) begin",
            *assigns,
            "end",
            "endmodule",
        ]
    )
    (root / "physical.v").write_bytes(src + b"\n" + wrapper.encode() + b"\n")
    yosys(
        root,
        "read_verilog -sv physical.v; synth_ice40 -top tfharness -json net.json; check -assert",
        300,
    )
    run(
        [
            "nextpnr-ice40",
            "--hx8k",
            "--package",
            "ct256",
            "--seed",
            str(seed),
            "--freq",
            str(mhz),
            "--json",
            "net.json",
            "--asc",
            "route.asc",
            "--report",
            "timing.json",
            "--threads",
            "1",
            "--pcf-allow-unconstrained",
            "--timing-allow-fail",
        ],
        cwd=root,
        seconds=240,
    )
    info = loads((root / "timing.json").read_bytes())
    require(
        len(info["fmax"]) == 1
        and info["critical_paths"]
        and (root / "route.asc").stat().st_size > 0,
        "missing path",
    )
    path = next(iter(info["fmax"].values()))
    require(path["constraint"] == mhz, "wrong target")
    return dict(
        seed=seed,
        mhz=mhz,
        cells=info["utilization"]["ICESTORM_LC"]["used"],
        fmax_mhz=path["achieved"],
        meets=path["achieved"] >= mhz,
        route_sha256=hashlib.sha256((root / "route.asc").read_bytes()).hexdigest(),
    )


def optimize(source, top, rules, seeds=(19, 7, 43), mhz=50):
    result = {
        "decision": "keep",
        "original_sha256": hashlib.sha256(source).hexdigest(),
        "routes": [],
    }
    try:
        require(
            bool(seeds)
            and all(type(s) is int and 0 < s < 2**31 for s in seeds)
            and type(mhz) is int
            and 0 < mhz <= 1000,
            "bad routing request",
        )
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph, ins, output, w = elaborate(root, top, source)
            ports = interface(graph["modules"][top])
            result["ports"] = ports
            hit = screen(root, top, ins, output, w, rules)
            require(hit is not None, "no semantic candidate")
            result["match"] = link(root, top, output, hit)
            result["binding_hdl"] = (root / "binding.v").read_text()
            gate = install(root, top, graph, output, hit)
            result["whole"] = final_proof(root, top, ports)
            for seed in seeds:
                a = routed(root, source, top, ports, seed, mhz)
                b = routed(root, gate, top, ports, seed, mhz)
                result["routes"].append({"before": a, "after": b})
            gains = [choose(r["before"], r["after"]) for r in result["routes"]]
            result.update(
                decision="replace", gain_pct=gains, result_sha256=hashlib.sha256(gate).hexdigest()
            )
            return gate, result
    except (
        Invalid,
        ValueError,
        OSError,
        KeyError,
        IndexError,
        TypeError,
        subprocess.SubprocessError,
    ) as exc:
        result["reason"] = str(exc)
        return source, result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path)
    ap.add_argument("--top", required=True)
    ap.add_argument("--rules", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    source = args.source.read_bytes()
    try:
        rules = library(loads(args.rules.read_bytes()))
        data, report = optimize(source, args.top, rules)
    except (ValueError, OSError, RecursionError) as exc:
        data, report = source, {"decision": "keep", "reason": str(exc)}
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.out / "result.v").write_bytes(data)
    print(report["decision"], report.get("reason", report.get("gain_pct")))
    return 0 if report["decision"] == "replace" else 2


if __name__ == "__main__":
    raise SystemExit(main())
