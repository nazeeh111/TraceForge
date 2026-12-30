#!/usr/bin/env python3
"""Check an installed wheel on live Verilog and a Yosys pass, retaining no job directories.

Run from a complete source checkout with traceforge on PATH. The standalone
checker is called in isolated mode and never imports the compiler.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def require(ok, why):
    if not ok:
        raise ValueError(why)


def run(cwd, *argv, codes=(0,)):
    env = {**os.environ, "HOME": str(cwd), "LC_ALL": "C", "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("PYTHONPATH", None)
    result = subprocess.run(argv, cwd=cwd, text=True, capture_output=True, env=env, timeout=5400)
    require(result.returncode in codes, (result.stdout + result.stderr)[-1400:])
    return result.stdout


def read(path):
    return json.loads(path.read_bytes())


def check_job(tmp, job, source):
    return json.loads(
        run(tmp, sys.executable, "-I", ROOT / "scripts/check_rtl_job.py", job, source)
    )


def status(label):
    print(label, file=sys.stderr, flush=True)


def test_install(tmp, full):
    learned = ROOT / "examples/transfer/original.v"
    source = ROOT / "proofs/portable/yosys-consumer/source.v"
    gold = ROOT / "examples/rtl/rtl-opt/add_sub.v"
    clock = ["--mhz", "50", "--seeds", "19,7,43", "--tries", "1"]
    status("Replaying the learned addition on the LLVM source")
    run(tmp, "traceforge", "rtl", learned, "--out", "learned", *clock)
    checked = check_job(tmp, "learned", learned)
    proof = json.loads(
        run(
            tmp,
            sys.executable,
            "-I",
            ROOT / "scripts/check_transfer.py",
            "--emitted",
            "learned/result.v",
        )
    )
    require(
        proof["pairs"] == 65536 and proof["result_sha256"] == checked["result_sha256"],
        "independent exhaustive test",
    )
    require(
        read(tmp / "learned/report.json")["attempts"][0]["plans"][0].get("origin")
        == "r591bdc88e074f4a11_u5_u8",
        "unexpected learned identity",
    )
    status("Testing an unchanged output with no retained job")
    raw = ROOT / "examples/rtl/live_flag.sv"
    before = set(tmp.iterdir())
    run(tmp, "traceforge", raw, "--result-only", "-o", "preserved.v", codes=(2,))
    require(
        (tmp / "preserved.v").read_bytes() == raw.read_bytes()
        and set(tmp.iterdir()) - before == {tmp / "preserved.v"},
        "unexpected retained state",
    )
    status("Building and loading the native pass")
    run(tmp, "traceforge", "plugin", "-o", "traceforge.so")
    for old, new in [
        (source, "consumer.v"),
        (gold, "producer.v"),
        (raw, "blocked.sv"),
        (ROOT / "examples/rtl/packet_merge.sv", "merge.sv"),
    ]:
        shutil.copyfile(old, tmp / new)
    status("Checking fail-closed behavior and the learned-rule ablation")
    script = """read_verilog -sv blocked.sv
hierarchy -check -top live_flag
write_rtlil before.il
traceforge -out refused
scratchpad -assert traceforge.changed false
write_rtlil after.il
design -reset
read_verilog -sv merge.sv
hierarchy -check -top packet_merge
traceforge -inspect -no-learned -out ablated
scratchpad -assert traceforge.changed false
"""
    (tmp / "reject.ys").write_text(script)
    run(tmp, "yosys", "-QT", "-m", "./traceforge.so", "-s", "reject.ys")
    require(
        (tmp / "before.il").read_bytes() == (tmp / "after.il").read_bytes(), "refusal changed RTLIL"
    )
    denied = read(tmp / "refused/report.json")
    require(
        denied["decision"] == "keep" and denied["counterexamples"][0]["mismatches"].get("overflow"),
        "expected unsafe shortcut witness",
    )
    ablation = read(tmp / "ablated/report.json")
    require(not ablation["learned"] and ablation["proposals"] == 0, "ablation did not take effect")
    status("Proving a rule on the external producer and its unedited control")
    run(tmp, "traceforge", "rtl", "producer.v", "--out", "producer", "--distill", *clock)
    made = check_job(tmp, "producer", gold)
    require(
        read(tmp / "producer/rules.json")
        == read(ROOT / "proofs/portable/rtlopt-producer/rules.json"),
        "exported rule differs",
    )
    status("Rebinding that rule twice through the installed Yosys pass")
    script = """read_verilog -sv -noautowire consumer.v
hierarchy -check -top opt_share_test
traceforge -reuse producer/rules.json -mhz 50 -seeds 19,7,43 -tries 1 -out live
scratchpad -assert traceforge.changed true
check -assert
write_verilog -noattr installed.v
"""
    (tmp / "consumer.ys").write_text(script)
    run(tmp, "yosys", "-QT", "-m", "./traceforge.so", "-s", "consumer.ys")
    require(
        (tmp / "installed.v").read_bytes() == (tmp / "live/result.v").read_bytes(),
        "live module differs from checked Verilog",
    )
    consumer = check_job(tmp, "live", "live/source.il")
    live = read(tmp / "live/report.json")
    require(
        consumer["sites"] == 4
        and len(live["attempts"][0]["plans"]) == 2
        and live["library"] == read(tmp / "producer/rules.json")
        and live["attempts"][0]["gain_over_control_pct"] > 0,
        "bad native transfer",
    )
    # A different boundary from the native worker. Compare the raw upstream HDL
    # directly against a serialization of the module installed in this process.
    script = """read_verilog -sv -noautowire consumer.v
hierarchy -top opt_share_test
proc
rename opt_share_test original
read_verilog -sv -noautowire installed.v
proc
miter -equiv -flatten original opt_share_test proof
hierarchy -check -top proof
check -assert
sat -verify -set-def-inputs -prove trigger 0 -dump_cnf compare.cnf proof
"""
    (tmp / "bridge.ys").write_text(script)
    r = run(tmp, "yosys", "-QT", "-s", "bridge.ys")
    require(
        "SAT proof finished - no model found: SUCCESS!" in r
        and run(tmp, "yices-sat", "compare.cnf", codes=(0, 20)).strip() == "unsat",
        "raw to live miter",
    )
    replay = None
    if full:
        status("Replaying the shipped rule transfer from scratch with all three placements")
        replay = json.loads(
            run(
                tmp,
                "traceforge",
                "replay",
                ROOT / "proofs/portable/yosys-consumer",
                "--source",
                source,
            )
        )
        require(replay["routed"] and replay["equivalent"], "incomplete replay")
    return dict(
        learned=checked,
        exhaustive_inputs=proof["pairs"],
        unchanged_rtlil=True,
        ablation=True,
        exported=made,
        consumer=consumer,
        verilog_sha256=hashlib.sha256((tmp / "installed.v").read_bytes()).hexdigest(),
        original_to_installed="unsat",
        original_cells=[r["cells"] for r in live["before"]],
        control_cells=[r["cells"] for r in live["control"]["routes"]],
        installed_cells=[r["cells"] for r in live["after"]],
        replay=replay,
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--full", action="store_true", help="also replay the shipped transfer bundle")
    options = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="tf-accept-") as tmp:
        print(json.dumps(test_install(Path(tmp), options.full), indent=2))
