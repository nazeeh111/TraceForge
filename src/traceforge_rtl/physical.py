"""Paired registered iCE40 HX8K mapping and actual placement and routing."""

from __future__ import annotations

import gzip
import math

from .backend import read_source
from .common import digest, read, require

HARNESS = "traceforge_clocked"

# Package ball names (iCE40 HX8K CT256). Fixed bench assignment, unrelated
# to source or candidate logic. J3 is a global clock capable input.
PADS = """
A15 C12 G5 G14 F11 K13 C1 L3 J10 B9 F15 E6 D4 F16 A16 B5 A5 R14 B15 A2 T11 D14 B10 R4 C8
A7 K11 N4 K16 J16 E16 H4 B11 T6 K15 F12 E5 L4 D7 H14 J2 C9 C3 B2 C4 R12 L10 H12 D10 B12 R1
D8 E13 K3 L12 J4 T9 M8 C14 T3 M6 F2 M11 G3 D6 M15 E14 B8 R15 T13 B7 P5 T10 M16 F3 G16 E2
R11 J11 P13 D13 D9 R2 T15 P9 L7 M4 J15 H2 M1 M3 L13 N6 P2 A10 L5 F13 D3 J14 G10 K12 N10 G4
P14 F7 C10 C16 B1 L14 M14 C2 G2 L11 F14 C13 H3 E3 D5 P10 C11 N5 E9 E11 D16 P1 P4 N12 K14
H1 F9 D11 K1 F1 L6 P11 R3 T1 M9 F5 G12 B6 E4 H5 F4 J13 J5 K4 A11 N16 D1 K9 M7 R16 T2 N9
M12 M5 N3 P6 A1 A9 P8 R10 P12 T14 K5 H11 C5 E10 J12 B4 C6 G13 G1 B16 D2 B14 D15 H6 M13 P15
L16 N7 T16 N2 L9 H16 L1 J1 A6 T5 B13 G11 B3 G15 H13 P7 M2 T7 R5 P16 T8 R9 R6 C7
""".split()


def constraints(graph):
    names = []
    for i, p in enumerate(graph.ports):
        if p["width"] == 1:
            names.append(f"p{i}")
        else:
            names.extend(f"p{i}[{j}]" for j in range(p["width"]))
    require(len(names) <= len(PADS), "too many IOs for HX8K CT256")
    return "set_io tfclk J3\n" + "".join(f"set_io {name} {pad}\n" for name, pad in zip(names, PADS))


def harness(graph):
    require(graph.top != HARNESS, "reserved harness name")
    ports = ["input tfclk"]
    body, conns, sample = [], [], []
    for i, p in enumerate(graph.ports):
        inp = p["direction"] == "input"
        width = f"[{p['width'] - 1}:0]"
        ports.append(("input" if inp else "output reg") + f" {width} p{i}")
        body.append(("reg" if inp else "wire") + f" {width} d{i};")
        conns.append(f".{p['name']}(d{i})")
        sample.append(f"  d{i} <= p{i};" if inp else f"  p{i} <= d{i};")
    return "\n".join(
        [
            f"module {HARNESS}(" + ", ".join(ports) + ");",
            *body,
            f"{graph.top} dut(" + ", ".join(conns) + ");",
            "always @(posedge tfclk) begin",
            *sample,
            "end",
            "endmodule",
            "",
        ]
    )


def synth(tools, graph, key, kind):
    root = tools.root
    require(key in ("source", "result") and kind in ("v", "il"), "invalid map target")
    (root / "clocked.v").write_text(harness(graph))
    (root / "pins.pcf").write_text(constraints(graph))
    script = f"{read_source(key + '.' + kind)}; read_verilog -sv -noautowire clocked.v; "
    # Keep only the actual top. Exclude library definitions and host-specific
    # source locations *before* hashing, independently checking and routing.
    script += (
        f"synth_ice40 -top {HARNESS}; check -assert; select -module {HARNESS}; "
        "setattr -unset src -unset module_src -unset cell_src; "
        f"write_json -selected {key}-net.json"
    )
    (root / f"{key}-synth.ys").write_text(script.replace("; ", "\n") + "\n")
    tools.call(["yosys", "-QT", "-s", f"{key}-synth.ys"])
    net = root / f"{key}-net.json"
    data = net.read_bytes()
    mod = read(net)["modules"][HARNESS]
    require(mod["cells"], "no mapped cells")
    (root / f"{key}-net.json.gz").write_bytes(gzip.compress(data, mtime=0))
    return mod, digest(data)


def route(tools, key, mhz, seed):
    require(key in ("source", "result"), "route target")
    base = f"{key}-{seed}"
    root = tools.root
    argv = [
        "nextpnr-ice40",
        "--hx8k",
        "--package",
        "ct256",
        "--seed",
        str(seed),
        "--freq",
        str(mhz),
        "--json",
        f"{key}-net.json",
        "--asc",
        base + ".asc",
        "--report",
        base + ".json",
        "--threads",
        "1",
        "--pcf",
        "pins.pcf",
        "--timing-allow-fail",
    ]
    tools.call(argv)
    r = read(root / (base + ".json"))
    asc = (root / (base + ".asc")).read_bytes()
    require(
        len(r["fmax"]) == 1 and r["critical_paths"] and len(asc) > 0, "missing clock path or route"
    )
    path = next(iter(r["fmax"].values()))
    require(
        path["constraint"] == mhz and math.isfinite(path["achieved"]) and path["achieved"] > 0,
        "invalid clock result",
    )
    used = {k: v["used"] for k, v in r["utilization"].items()}
    require(
        all(type(n) is int and 0 <= n <= r["utilization"][k]["available"] for k, n in used.items()),
        "invalid utilization",
    )
    require(used["ICESTORM_LC"] > 0, "empty implementation")
    (root / (base + ".asc.gz")).write_bytes(gzip.compress(asc, mtime=0))
    return dict(
        seed=seed,
        mhz=mhz,
        fmax_mhz=path["achieved"],
        meets=path["achieved"] >= mhz,
        cells=used["ICESTORM_LC"],
        used=used,
        route_sha256=digest(asc),
        argv=argv,
    )


def improvement(before, after):
    require(before and len(before) == len(after), "incomplete route pairs")
    gains = []
    for a, b in zip(before, after):
        require((a["seed"], a["mhz"]) == (b["seed"], b["mhz"]), "unpaired physical budgets")
        require(a["meets"] and b["meets"], "missed clock target")
        require(a["cells"] > b["cells"], "no strict routed area reduction")
        require(
            set(a["used"]) == set(b["used"])
            and all(b["used"][key] <= n for key, n in a["used"].items()),
            "increased auxiliary resources",
        )
        gains.append(100 * (a["cells"] - b["cells"]) / a["cells"])
    return min(gains)
