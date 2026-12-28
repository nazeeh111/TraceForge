#!/usr/bin/env python3
"""Independent acceptance test for the released adder-to-OR demonstration.

Reads only the resulting HDL. No TraceForge code, reported solver statuses,
generated solver scripts, proposal files or learned weights participate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

# Independent direct transcription of the three source instructions in
# llvm/test/Transforms/InstCombine/add.ll, add_and_xor, at b2a99071.
GOLD = """module gold(input [7:0] a, input [7:0] b, output [7:0] out);
wire [7:0] inverse = a ^ 8'hff;
wire [7:0] masked = inverse & b;
assign out = masked + a;
endmodule
"""
TB = """module tb;
  reg [7:0] a,b;
  wire [7:0] want,got;
  integer n;
  gold orig(a,b,want);
  llvm_add_add_and_xor dut(a,b,got);
  initial begin
    for (n=0;n<65536;n=n+1) begin
      {a,b} = n[15:0];
      #1;
      if (got !== want || want !== (a|b)) $fatal(1,"mismatch %d",n);
    end
    $display("PASS 65536");
  end
endmodule
"""
YS = """read_verilog result.v gold.v
proc
check -assert
write_json ports.json
miter -equiv -flatten gold llvm_add_add_and_xor proof
hierarchy -check -top proof
check -assert
sat -set-def-inputs -prove trigger 0 -verify -dump_cnf proof.cnf proof
"""


def check(flag, why):
    if not flag:
        raise ValueError(why)


def verify(target):
    raw = target.read_bytes()
    code = raw.decode("ascii")
    check(
        len(code) < 2048 and re.fullmatch(r"[a-zA-Z0-9_\\\s(),;:\[\]~=|&+^'-]+", code),
        "unexpected HDL text",
    )
    check(
        code.count("module") == 2
        and code.count("assign") == 1
        and not re.search(r"\b(initial|always|generate|function|task|primitive|reg)\b", code),
        "expected one assignment",
    )
    with tempfile.TemporaryDirectory() as wd:
        root = Path(wd)

        def run(*args, allowed=(0,)):
            p = subprocess.run(
                args,
                cwd=wd,
                env={**os.environ, "HOME": wd},
                timeout=180,
                capture_output=True,
                text=True,
            )
            check(p.returncode in allowed, (p.stdout + p.stderr)[-700:])
            return p.stdout.strip()

        for name, s in (("result.v", code), ("gold.v", GOLD), ("tb.v", TB), ("audit.ys", YS)):
            (root / name).write_text(s)
        run("iverilog", "-g2012", "-s", "tb", "-o", "check.vvp", "tb.v", "gold.v", "result.v")
        sim = run("vvp", "check.vvp")
        check("PASS 65536" in sim, "Icarus did not exhaust the input space")
        proof = run("yosys", "-Q", "-T", "-s", "audit.ys")
        modules = json.loads((root / "ports.json").read_text())["modules"]
        ports = modules["llvm_add_add_and_xor"]["ports"]
        check(list(ports) == ["a", "b", "out"], "changed interface")
        for key, v in ports.items():
            check(
                v["direction"] == ("output" if key == "out" else "input")
                and len(v["bits"]) == 8
                and not any(v.get(k) for k in ("signed", "offset", "upto")),
                "port mismatch",
            )
        check("SAT proof finished - no model found: SUCCESS!" in proof, "no matching SAT verdict")
        cnf = (root / "proof.cnf").read_bytes()
        check(b"p cnf " in cnf, "no Boolean formula")
        verdict = run("yices-sat", "proof.cnf", allowed=(0, 20))
        check(
            re.search(r"(?im)^(?:s\s+)?unsat(?:isfiable)?\s*$", verdict),
            "Yices did not certify UNSAT: " + verdict[:160],
        )
        return {
            "result_sha256": hashlib.sha256(raw).hexdigest(),
            "pairs": 65536,
            "ports": ["a", "b", "out"],
            "yosys": "unsat",
            "yices": "unsat",
            "cnf_sha256": hashlib.sha256(cnf).hexdigest(),
        }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("result", type=Path)
    print(json.dumps(verify(ap.parse_args().result), indent=2))
