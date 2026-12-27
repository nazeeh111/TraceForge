"""Fixed-width Verilog lowering, independent SAT miter, and timing-constrained iCE40 flow."""

import hashlib
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from .ir import require
from .proof import run

SYMBOLS = dict(
    add="+",
    sub="-",
    neg="-",
    mul="*",
    shl="<<",
    shr=">>",
    sar=">>>",
    lt="<",
    le="<=",
    eq="==",
    ne="!=",
    **{"and": "&", "or": "|", "xor": "^", "not": "~"},
)


def ident(key):
    return "\\" + key + " "


def expression(t, w, signed):
    cast = "$signed" if signed else "$unsigned"

    def expr(t):
        if isinstance(t, str):
            return ident(t)
        if isinstance(t, int):
            sign = "s" if signed else ""
            return f"{w}'{sign}h{t:x}"
        op = t[0]
        args = [expr(x) for x in t[1:]]
        x = args[0]
        if len(args) == 1:
            return f"({SYMBOLS[op]}{x})"
        y = args[1]
        if op in ("iflt", "ifeq"):
            return f"(({x} {SYMBOLS[op[2:]]} {y}) ? {args[2]} : {args[3]})"
        if op in ("shr", "sar"):
            inner = "$signed" if op == "sar" else "$unsigned"
            return f"{cast}({inner}({x}) {SYMBOLS[op]} {t[2]})"
        return f"({x} {SYMBOLS[op]} {y})"

    return expr(t)


def ports(d):
    return (*d.inputs, *(k for k, _ in d.outputs))


def verilog(d):
    typ = ("signed " if d.signed else "") + f"[{d.width - 1}:0]"
    io = ", ".join(
        ("input " if k in d.inputs else "output ") + typ + " " + ident(k) for k in ports(d)
    )
    body = "".join(
        f"  assign {ident(k)}= {expression(v, d.width, d.signed)};\n" for k, v in d.outputs
    )
    return f"module {ident(d.name)}({io});\n{body}endmodule\n"


def monitor(d, module):
    """Wrap the emitted artifact, never a re-rendered candidate expression."""
    typ = ("signed " if d.signed else "") + f"[{d.width - 1}:0]"
    decls = ["input " + typ + " " + ident(k) for k in d.inputs]
    decls += [f"output {typ} tf_o_{i}" for i in range(len(d.outputs))]
    out = f"module {module}(" + ", ".join(decls) + ");\n"
    actual = [ident(k) for k in d.inputs]
    for i in range(len(d.outputs)):
        out += f"wire {typ} tf_y_{i};\n"
        actual.append(f"tf_y_{i}")
    out += f"{ident(d.name)}tf_dut(" + ", ".join(actual) + ");\n"
    valid = " && ".join(expression(t, d.width, d.signed) for t in d.legal) or "1'b1"
    out += f"wire tf_valid = {valid};\n"
    for i in range(len(d.outputs)):
        out += f"assign tf_o_{i} = tf_valid ? tf_y_{i} : {d.width}'h0;\n"
    return out + "endmodule\n"


def sat_files(d, original, changed):
    # Isolate original and transformed DUTs before combining the flattened wrappers.
    lines = []
    files = {}
    for which, raw in (("tf_gold", original), ("tf_gate", changed)):
        files[which + ".v"] = raw + "\n" + monitor(d, which)
        lines.extend(
            [
                f"read_verilog {which}.v",
                f"hierarchy -check -top {which}",
                f"write_json {which}.json",
                "proc",
                "flatten",
                "opt_clean",
                "check -assert",
                f"design -stash {which}",
            ]
        )
    lines.extend(
        [
            "design -copy-from tf_gold tf_gold",
            "design -copy-from tf_gate tf_gate",
            "miter -equiv -flatten tf_gold tf_gate tf_miter",
            "hierarchy -top tf_miter",
            "opt_clean",
            "check -assert",
            "sat -verify -prove trigger 0 -set-def-inputs -show-inputs -show-outputs tf_miter",
        ]
    )
    files["check.ys"] = "\n".join(lines) + "\n"
    return files


def check_rtl(d, original, changed):
    files = sat_files(d, original, changed)
    with TemporaryDirectory(prefix="tfsat-") as tmp:
        for name, raw in files.items():
            (Path(tmp) / name).write_text(raw)
        log = run(["yosys", "-Q", "-T", "-s", "check.ys"], cwd=tmp)
        for mod in ("tf_gold", "tf_gate"):
            top = json.loads((Path(tmp) / (mod + ".json")).read_text())["modules"][d.name]
            info = [
                (
                    k,
                    p["direction"],
                    len(p["bits"]),
                    bool(p.get("signed", 0)),
                    p.get("offset", 0),
                    p.get("upto", 0),
                )
                for k, p in top["ports"].items()
            ]
            expected = [
                (k, "input" if k in d.inputs else "output", d.width, d.signed, 0, 0)
                for k in ports(d)
            ]
            require(info == expected, "elaborated port mismatch")
        require(
            "SAT proof finished - no model found: SUCCESS!" in log,
            "unconfirmed SAT proof",
        )
    return {
        "engine": "yosys-sat",
        "status": "proved",
        "sha256": {n: hashlib.sha256(v.encode()).hexdigest() for n, v in files.items()},
    }


def harness(d):
    w = d.width
    typ = f"[{w - 1}:0]"
    decls = ["input tf_clock"] + [f"input {typ} tf_i{i}" for i in range(len(d.inputs))]
    decls += [f"output reg {typ} tf_o{i}" for i in range(len(d.outputs))]
    lines = ["module tf_top(" + ", ".join(decls) + ");"]
    regs = [f"tf_r{i}" for i in range(len(d.inputs))]
    ys = [f"tf_q{i}" for i in range(len(d.outputs))]
    lines += [
        f"reg {typ} {', '.join(regs)};",
        f"wire {typ} {', '.join(ys)};",
        f"{ident(d.name)}tf_dut(" + ", ".join(regs + ys) + ");",
        "always @(posedge tf_clock) begin",
    ]
    lines.extend(f"  {k} <= tf_i{i};" for i, k in enumerate(regs))
    lines.extend(f"  tf_o{i} <= {k};" for i, k in enumerate(ys))
    return "\n".join(lines + ["end", "endmodule", ""])


def route(d, raw, seed=19, mhz=50):
    require(
        type(seed) is int and 1 <= seed < 2**31 and type(mhz) is int and 1 <= mhz <= 1000,
        "bad target",
    )
    with TemporaryDirectory(prefix="tfroute-") as tmp:
        root = Path(tmp)
        code = raw + "\n" + harness(d)
        (root / "top.v").write_text(code)
        run(
            [
                "yosys",
                "-q",
                "-p",
                "read_verilog top.v; synth_ice40 -top tf_top -json net.json; check -assert",
            ],
            cwd=tmp,
            seconds=300,
        )
        run(
            [
                "nextpnr-ice40",
                "--hx8k",
                "--package",
                "ct256",
                "--json",
                "net.json",
                "--seed",
                str(seed),
                "--freq",
                str(mhz),
                "--report",
                "report.json",
                "--asc",
                "route.asc",
                "--pcf-allow-unconstrained",
                "--timing-allow-fail",
                "--threads",
                "1",
            ],
            cwd=tmp,
            seconds=240,
        )
        report = json.loads((root / "report.json").read_text())
        require(
            len(report["fmax"]) == 1
            and report["critical_paths"]
            and (root / "route.asc").stat().st_size > 0,
            "absent clock path or routed output",
        )
        clock = next(iter(report["fmax"].values()))
        cells = report["utilization"]["ICESTORM_LC"]["used"]
        fmax = clock["achieved"]
        require(
            type(cells) is int
            and cells > 0
            and math.isfinite(fmax)
            and fmax > 0
            and clock["constraint"] == mhz,
            "invalid timing report",
        )
        return dict(
            cells=cells,
            fmax_mhz=fmax,
            meets=fmax >= mhz,
            seed=seed,
            mhz=mhz,
            harness_sha256=hashlib.sha256(code.encode()).hexdigest(),
            asc_sha256=hashlib.sha256((root / "route.asc").read_bytes()).hexdigest(),
        )
