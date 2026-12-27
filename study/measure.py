"""Cache keyed by rendered RTL, pinned tools, backend, device and routing seed.

The cache is for the study only. The end-user optimizer always reruns all checks.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from traceforge.ir import Design, Invalid, digest
from traceforge.rtl import harness, route, verilog

from .common import Clock, read, stamp, write

CLOCK = 50
MAIN = 19
REPEATS = (7, 43)
CONFIRM = {
    "app_layer_mix",
    "app_capacity",
    "app_tile_cost",
    "app_auction",
    "app_pixel_merge",
    "app_counter_step",
    "app_distance",
    "app_window",
    "app_pulse",
    "app_threshold",
    "app_priority",
    "app_backlog",
    "llvm_sub_test6",
    "llvm_sub_test45",
    "llvm_sub_test46",
    "llvm_sub_and_test",
    "llvm_sub_or_test",
    "llvm_add_add_and_xor",
    "llvm_sub_test8",
    "llvm_add_test5",
    "llvm_add_test6",
    "llvm_mul_combine_shl",
    "llvm_xor_test19",
    "llvm_and_test34",
}


def versions():
    result = {}
    for exe, flag in [
        ("yosys", "-V"),
        ("nextpnr-ice40", "--version"),
        ("z3", "-version"),
    ]:
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as home:
            v = subprocess.check_output(
                [exe, flag],
                text=True,
                stderr=subprocess.STDOUT,
                env={**os.environ, "HOME": home},
            )
        result[exe] = v.strip().splitlines()[-1]
    return result


def make_key(d, seed, tools):
    code = verilog(d) + "\n" + harness(d)
    return dict(
        id=d.name,
        sha256=hashlib.sha256(code.encode()).hexdigest(),
        seed=seed,
        mhz=CLOCK,
        flow=tools,
    )


def measure_one(args):
    row, seed, tools, where = args
    d = Design.read(row)
    key = make_key(d, seed, tools)
    p = Path(where) / (digest(key) + ".json")
    if p.exists():
        saved = read(p)
        if saved["key"] != key or saved["seal"] != digest([key, saved["result"], saved["cost"]]):
            raise RuntimeError("altered route checkpoint")
        return "cache"
    c = Clock()
    try:
        result = route(d, verilog(d), seed, CLOCK)
    except (Invalid, subprocess.TimeoutExpired, KeyError, ValueError, OSError) as e:
        # Avoid publishing paths. A missing path through a constant is still a fallback.
        result = {
            "error": type(e).__name__,
            "kind": "no_path" if "absent clock" in str(e) else "tool",
        }
        write(".work/errors/" + digest(key) + ".json", {"key": key, "detail": str(e)})
    cost = c.elapsed()
    obj = {
        "key": key,
        "result": result,
        "cost": cost,
        "seal": digest([key, result, cost]),
    }
    write(p, obj)
    return [
        d.name,
        seed,
        result.get("cells", result.get("kind")),
        round(cost["wall_s"], 1),
    ]


def batch(rows, workers=2, where="results/routes"):
    flow = {
        "versions": versions(),
        "sources": stamp(["src/traceforge/rtl.py", "src/traceforge/proof.py"]),
    }
    print(flow, flush=True)
    tasks = {}
    for row in rows:
        d = Design.read(row)
        for seed in [MAIN, *REPEATS] if d.name in CONFIRM else [MAIN]:
            tasks[digest(make_key(d, seed, flow))] = (row, seed, flow, where)
    print(len(tasks), "requests", flush=True)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for i, t in enumerate(pool.map(measure_one, tasks.values())):
            if t != "cache":
                print(i, t, flush=True)


if __name__ == "__main__":
    batch([r["design"] for p in sys.argv[1:] for r in read(p)["rows"]])
