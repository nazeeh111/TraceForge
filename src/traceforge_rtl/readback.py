"""Optional end-to-end check of the routed configuration through IceStorm."""

from __future__ import annotations

import gzip

from .backend import VERIFIED, read_source
from .common import digest, read, require
from .graph import BINARY, MUX, UNARY, param
from .physical import HARNESS

# The timing harness intentionally contains launch and capture registers.
# Its clocking is validated separately by audit_registers and the timed miter.
REGISTERED = "proc; flatten -noscopeinfo; opt_clean; check -assert; scc -expect 0"


def audit_registers(module):
    clock = module["ports"]["tfclk"]
    require(clock["direction"] == "input" and len(clock["bits"]) == 1, "missing readback clock")
    count = 0
    for c in module["cells"].values():
        if c["type"] == "$dff":
            require(
                param(c, "CLK_POLARITY") == 1 and c["connections"]["CLK"] == clock["bits"],
                "unexpected recovered clock, gating or edge",
            )
            count += 1
        else:
            require(c["type"] in UNARY | BINARY | MUX, "unknown recovered primitive")
    require(count > 0, "no recovered registers")
    return count


def readback(tools, kind, seed, route_digest):
    root = tools.root
    base = f"result-{seed}"
    require(
        digest((root / (base + ".asc")).read_bytes()) == route_digest, "different configuration"
    )
    argv = [
        "icebox_vlog",
        "-d",
        "ct256",
        "-p",
        "pins.pcf",
        "-s",
        "-c",
        "-n",
        "routed",
        base + ".asc",
    ]
    raw = tools.call(argv)
    require("endmodule" in raw and "unmatched port" not in raw, "incomplete readback")
    (root / (base + "-extracted.v")).write_text(raw)
    script = "\n".join(
        [
            read_source("source." + kind),
            "read_verilog -sv -noautowire clocked.v",
            f"hierarchy -check -top {HARNESS}",
            REGISTERED,
            "design -stash gold",
            f"read_verilog -sv -noautowire {base}-extracted.v",
            "hierarchy -check -top routed",
            REGISTERED,
            "setattr -unset init w:*",
            "write_json extracted.json",
            f"design -copy-from gold {HARNESS}",
            f"miter -equiv -flatten {HARNESS} routed compare",
            "hierarchy -check -top compare",
            "check -assert",
            "sat -verify -seq 3 -prove-skip 2 -set-init-def -set-def-inputs -prove trigger 0 "
            "-dump_cnf routed.cnf compare",
            "",
        ]
    )
    (root / (base + "-readback.ys")).write_text(script)
    log = tools.call(["yosys", "-QT", "-s", base + "-readback.ys"])
    require(VERIFIED in log, "routed configuration unproved")
    n = audit_registers(read(root / "extracted.json")["modules"]["routed"])
    require(
        tools.call(["yices-sat", "routed.cnf"], codes=(0, 20)).strip() == "unsat",
        "routed CNF not confirmed",
    )
    cnf = (root / "routed.cnf").read_bytes()
    (root / (base + "-routed.cnf.gz")).write_bytes(gzip.compress(cnf, mtime=0))
    return dict(
        seed=seed,
        register_cells=n,
        argv=argv,
        extracted_sha256=digest(raw.encode()),
        cnf_sha256=digest(cnf),
        yosys="unsat",
        yices="unsat",
    )
