"""Prove the two-edge relation against the very LUT/carry/DFF net sent to nextpnr."""

from __future__ import annotations

from functools import cache

from .common import digest, require
from .logic import Formula, any_of, bit, concat, extract, ite, neq


def lut(init, wires):
    require(isinstance(init, str) and len(init) == 16 and set(init) <= {"0", "1"}, "undefined LUT")
    table = ["#b" + x for x in reversed(init)]
    for pin in wires:  # I0 is the least significant address bit.
        table = [
            lo if lo == hi else ite(bit(pin), hi, lo)
            for lo, hi in zip(table[::2], table[1::2], strict=True)
        ]
    return table[0]


def mapped_formula(graph, module):
    f = Formula(graph)
    ports = module["ports"]
    require(len(ports) == 1 + len(graph.ports), "different physical port count")

    def port(name, direction, w):
        p = ports[name]
        require(
            p["direction"] == direction
            and len(p["bits"]) == w
            and not any(p.get(k) for k in ("offset", "upto", "signed")),
            "physical port mismatch",
        )
        return p["bits"]

    clock = port("tfclk", "input", 1)[0]
    require(type(clock) is int, "invalid clock")
    signals, outputs, drivers = {}, {}, {}
    for i, p in enumerate(graph.ports):
        wires = port(f"p{i}", p["direction"], p["width"])
        name = p["name"]
        if p["direction"] == "input":
            times = [f.pi[name], f.fresh(p["width"]), f.fresh(p["width"])]
            for j, b in enumerate(wires):
                require(
                    type(b) is int and b != clock and b not in signals, "aliased physical input"
                )
                signals[b] = [extract(v, j, j) for v in times]
        else:
            outputs[name] = wires
    for cell in module["cells"].values():
        op, config, pins = cell["type"], cell["parameters"], cell["connections"]
        if op == "$scopeinfo":
            require(not pins, "nonempty scope cell")
            continue
        require(all(len(v) == 1 for v in pins.values()), "unexpected physical bus")
        pins = {k: v[0] for k, v in pins.items()}
        if op in {"SB_DFF", "SB_DFFSR", "SB_DFFSS"}:
            reset = {"SB_DFF": set(), "SB_DFFSR": {"R"}, "SB_DFFSS": {"S"}}[op]
            require(
                set(pins) == {"Q", "D", "C"} | reset and pins["C"] == clock and not config,
                "unexpected register",
            )
            y = pins["Q"]
        elif op == "SB_CARRY":
            require(set(pins) == {"CO", "CI", "I0", "I1"} and not config, "unexpected carry")
            y = pins["CO"]
        elif op == "SB_LUT4":
            require(
                set(pins) == {"O", "I0", "I1", "I2", "I3"} and set(config) == {"LUT_INIT"},
                "unexpected LUT",
            )
            y = pins["O"]
        else:
            raise ValueError(f"unmodeled device primitive {op}")
        require(
            type(y) is int and y != clock and y not in signals and y not in drivers,
            "physical driver collision",
        )
        drivers[y] = (op, pins, config)
    stack = set()

    @cache
    def value(b, t):
        if b in ("0", "1"):
            return "#b" + b
        if b in signals:
            return signals[b][t]
        require(
            type(b) is int and b in drivers and (b, t) not in stack, "unknown or cyclic mapped wire"
        )
        stack.add((b, t))
        op, p, c = drivers[b]
        if op.startswith("SB_DFF"):
            # Initial registers and inputs after the launch edge are arbitrary.
            d = value(p["D"], t - 1) if t else None
            for gate, forced in (("R", "#b0"), ("S", "#b1")):
                if t and gate in p:
                    d = ite(bit(value(p[gate], t - 1)), forced, d)
            node = f.fresh(1, d)
        elif op == "SB_CARRY":
            a, b0, cin = [value(p[k], t) for k in ("I0", "I1", "CI")]
            node = f.fresh(1, f"(bvor (bvand {a} {b0}) (bvand {cin} (bvor {a} {b0})))")
        else:
            node = f.fresh(1, lut(c["LUT_INIT"], [value(p[f"I{i}"], t) for i in range(4)]))
        stack.remove((b, t))
        return node

    diff = any_of(
        neq(f.base.outputs[name], concat([value(b, 2) for b in reversed(word)]))
        for name, word in outputs.items()
    )
    if f.default_hits:
        diff = any_of([diff, *f.default_hits])
    return f.script([diff])


def verify_map(tools, graph, module, key):
    program = mapped_formula(graph, module)
    (tools.root / f"{key}-mapped.smt2").write_text(program)
    result = tools.call(["z3", "-in", "-smt2"], stdin=program, limit=240)
    require(result.strip() == "unsat", "mapped function unproved")
    return dict(z3="unsat", launch_to_capture_edges=2, proof_sha256=digest(program.encode()))
