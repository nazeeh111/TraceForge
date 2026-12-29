"""Validate the elaborated combinational contract and keep Yosys bit identities."""

from __future__ import annotations

from graphlib import CycleError, TopologicalSorter

from .common import Refuse, identifier, require

ARITH = {"$mul", "$add", "$sub"}
UNARY = {
    "$" + k
    for k in "neg pos not logic_not reduce_and reduce_or reduce_xor reduce_xnor reduce_bool".split()
}
BINARY = ARITH | {
    "$" + k
    for k in "and or xor xnor logic_and logic_or eq ne lt le gt ge shl shr sshl sshr".split()
}
MUX = {"$mux", "$pmux"}
FORBIDDEN = {
    "blackbox",
    "whitebox",
    "init",
    "keep",
    "keep_hierarchy",
    "dont_touch",
    "anyconst",
    "anyseq",
}


def integer(raw):
    if type(raw) is int:
        return raw
    require(isinstance(raw, str) and raw and set(raw) <= {"0", "1"}, "non-binary parameter")
    return int(raw, 2)


def param(cell, key):
    return integer(cell["parameters"][key])


def signed(cell):
    return bool(param(cell, "A_SIGNED") and param(cell, "B_SIGNED"))


def extend(word, width, sign=False):
    fill = word[-1] if sign else "0"
    return word[:width] + [fill] * max(0, width - len(word))


def constant(n, width):
    return [str((n >> i) & 1) for i in range(width)]


def interface(module):
    return [
        dict(
            name=identifier(name),
            direction=p["direction"],
            width=len(p["bits"]),
            signed=bool(p.get("signed", 0)),
            offset=p.get("offset", 0),
            upto=bool(p.get("upto", 0)),
        )
        for name, p in module["ports"].items()
    ]


def inputs(cell):
    # Preserve the actual X in the serialized design. Only a parallel
    # mux default is eligible for a separate unreachability proof.
    return [
        b
        for key, word in cell["connections"].items()
        if key != "Y"
        for b in word
        if not (cell["type"] == "$pmux" and key == "A" and b == "x")
    ]


def valid_cell(c):
    op = c["type"]
    pins = c["connections"]
    w = len(pins.get("Y", []))
    require(op in UNARY | BINARY | MUX, f"unsupported or stateful cell {op}")
    require(0 < w <= 128, "word outside 1..128 bits")
    expected = {"A", "Y"}
    if op not in UNARY:
        expected.add("B")
    if op in MUX:
        expected.add("S")
    require(set(pins) == expected, "unexpected cell ports")
    require(
        c["port_directions"] == {p: "output" if p == "Y" else "input" for p in expected},
        "unexpected cell directions",
    )
    if op in MUX:
        sw = len(pins["S"])
        require(
            0 < sw <= 64
            and sw == (param(c, "S_WIDTH") if op == "$pmux" else 1)
            and param(c, "WIDTH") == w == len(pins["A"])
            and len(pins["B"]) == sw * w,
            "invalid mux shape",
        )
    else:
        for p in expected:
            require(
                0 < len(pins[p]) <= 128 and param(c, p + "_WIDTH") == len(pins[p]),
                "invalid pin width",
            )
            if p != "Y":
                require(param(c, p + "_SIGNED") in (0, 1), "invalid signedness")
        if op in {"$shl", "$shr", "$sshl", "$sshr"}:
            require(not param(c, "B_SIGNED"), "signed shift amount")
        elif op in BINARY:
            require(param(c, "A_SIGNED") == param(c, "B_SIGNED"), "ambiguous signed operands")


class Graph:
    def __init__(self, design, top):
        self.design, self.top = design, identifier(top)
        require(set(design["modules"]) == {top}, "top must flatten to a single module")
        m = self.module = design["modules"][top]
        require(not m.get("memories") and not m.get("processes"), "state or memory")
        require(not m.get("parameter_default_values"), "parameterized top needs a fixed wrapper")
        self.cells = m["cells"]
        self.ports = interface(m)
        self.driver = {}
        self.users = {}
        self.outputs = {}
        self.ins = {}
        require(0 < len(self.cells) <= 2048, "empty or oversized combinational graph")
        require(
            0 < len(self.ports) <= 128 and sum(p["width"] for p in self.ports) <= 1024,
            "port budget",
        )
        for item in [m, *m["netnames"].values(), *self.cells.values()]:
            blocked = FORBIDDEN.intersection(item.get("attributes", {}))
            require(not blocked, f"protected or initialized logic {sorted(blocked)}")
        for name, p in m["ports"].items():
            pins = p["bits"]
            require(p["direction"] in {"input", "output"} and 0 < len(pins) <= 128, "invalid port")
            if p["direction"] == "input":
                self.ins[name] = pins
                self.drive(pins, None)
            else:
                self.outputs[name] = pins
        require(self.outputs and self.ins, "need input and output ports")
        for name, c in self.cells.items():
            valid_cell(c)
            self.drive(c["connections"]["Y"], name)
        self.unknown_defaults = [
            name
            for name, c in self.cells.items()
            if c["type"] == "$pmux" and "x" in c["connections"]["A"]
        ]
        dependencies = {}
        for name, c in self.cells.items():
            deps = []
            for b in inputs(c):
                producer = self.source(b)
                if producer is not None and producer not in deps:
                    deps.append(producer)
                self.users.setdefault(b, set()).add(name)
            dependencies[name] = deps
        self.outbits = {b for pins in self.outputs.values() for b in pins}
        for b in self.outbits:
            self.source(b)
        try:
            self.order = list(TopologicalSorter(dependencies).static_order())
        except CycleError as exc:
            raise Refuse("combinational cycle") from exc
        self.parents = {}
        for name in self.order:
            deps = dependencies[name]
            self.parents[name] = set(deps).union(*(self.parents[d] for d in deps))

    def drive(self, word, parent):
        for b in word:
            require(
                type(b) is int and b >= 2 and b not in self.driver, "invalid or multiply driven net"
            )
            self.driver[b] = parent

    def source(self, b):
        if b in ("0", "1"):
            return None
        require(type(b) is int and b in self.driver, "unknown, high impedance or undriven bit")
        return self.driver[b]

    def y(self, name):
        return self.cells[name]["connections"]["Y"]

    def operands(self, name):
        c = self.cells[name]
        return [extend(c["connections"][key], len(self.y(name)), signed(c)) for key in "AB"]

    def sites(self):
        return [
            s for s in self.order if self.cells[s]["type"] in ARITH and 2 <= len(self.y(s)) <= 64
        ]

    def describe(self, name):
        c = self.cells[name]
        lives = [
            o
            for o, bits in self.outputs.items()
            if any(
                (source := self.source(b)) is not None
                and (source == name or name in self.parents[source])
                for b in bits
            )
        ]
        return dict(
            cell=name,
            operation=c["type"],
            location=c.get("attributes", {}).get("src", ""),
            width=len(self.y(name)),
            signed=signed(c),
            operands=[len(c["connections"][p]) for p in "AB"],
            outputs=lives,
        )

    def independent(self, bits, sites):
        return all(
            (producer := self.source(b)) is None
            or (producer not in sites and self.parents[producer].isdisjoint(sites))
            for b in bits
        )
