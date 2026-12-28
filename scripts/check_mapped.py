#!/usr/bin/env python3
"""Prove a two-edge property of the actual registered iCE40 logic sent to routing.

This checker uses Python's standard library, decision diagrams and an SMT solver.
It imports neither the compiler nor the study. All measured input domains are full.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import re
import subprocess
from collections import Counter
from functools import cache, lru_cache
from pathlib import Path


def check(ok, why):
    if not ok:
        raise ValueError(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(obj):
    return sha(json.dumps(obj, separators=(",", ":"), sort_keys=True, allow_nan=False).encode())


def read(p):
    return json.loads(Path(p).read_bytes())


REPEATED = set(
    """
app_layer_mix app_capacity app_tile_cost app_auction app_pixel_merge app_counter_step
app_distance app_window app_pulse app_threshold app_priority app_backlog
llvm_sub_test6 llvm_sub_test45 llvm_sub_test46 llvm_sub_and_test llvm_sub_or_test
llvm_add_add_and_xor llvm_sub_test8 llvm_add_test5 llvm_add_test6 llvm_mul_combine_shl
llvm_xor_test19 llvm_and_test34
""".split()
)


def verify_ledger(rows, names, tags, repeats, matches, steps):
    """Associate every measured decision with its unique caller, placement and selected step."""
    needed = {
        (tag, name, seed)
        for tag in tags
        for name in names
        for seed in (("19", "7", "43") if name in repeats else ("19",))
    }
    proofs = set()
    for row in rows:
        n, t, s = row["design"], row["policy"], row["route_seed"]
        check((t, n, s) in needed, "unexpected or duplicate decision")
        needed.remove((t, n, s))
        hit = matches[n]["records"][t]
        ident = hit.get("step", "")
        check(
            row["proof"] == ident
            and bool(row["trial_route"]) == (hit["status"] == "proved")
            and row["rule"] == hit.get("rule", ""),
            "wrong decision association",
        )
        if ident:
            check(ident in steps, "missing step")
            st = steps[ident]
            check(
                st["original"]["name"] == n
                and st["proposal"]["rule"]["name"] == row["rule"]
                and st["status"] == hit["status"] == "proved",
                "unrelated step",
            )
            proofs.add(ident)
        else:
            check(row["status"] == hit["status"] == "unchanged", "missing proposal")
    check(not needed, "missing decisions")
    check(proofs == steps.keys(), "unreferenced proof")


def ledger(root, designs, steps):
    followup = root != Path(".")
    lock = root / "results/frozen.json"
    freeze = sha(lock.read_bytes())
    if followup:
        p = root / "data/panel.json"
        panel = read(p)
        tags = read(lock)["policies"]
        repeats = set(panel["repeats"])
        check(
            repeats == set(list(designs)[:24]) and panel["frozen"] == freeze, "wrong test tranche"
        )
        freeze = digest([freeze, sha(p.read_bytes())])
    else:
        tags = [
            "empty",
            *read(lock)["tags"],
            *[f"expert+witness-{s}" for s in (11, 23, 37, 53, 71)],
        ]
        repeats = REPEATED
    check(
        len(set(tags)) == len(tags) == (52 if followup else 42)
        and len(repeats) == 24
        and repeats <= designs.keys(),
        "bad policy or placement inventory",
    )
    matches = {}
    snapshots = {k: sha((root / "proofs/steps" / (k + ".json")).read_bytes()) for k in steps}
    for name, design in designs.items():
        rec = read(root / "results/matches" / (name + ".json"))
        check(
            rec.pop("seal") == digest(rec)
            and rec["freeze"] == freeze
            and rec["design"] == digest(design)
            and set(rec["records"]) == set(tags),
            "wrong site table",
        )
        matches[name] = rec
        for hit in rec["records"].values():
            if hit.get("step"):
                check(snapshots[hit["step"]] == hit["proof_sha256"], "different proof bytes")
    for k, rec in steps.items():
        check(
            rec["seal"] == digest({n: v for n, v in rec.items() if n != "seal"})
            and rec["freeze"] == freeze
            and k == digest([freeze, rec["original"], rec["proposal"]])
            and rec["original"] == designs[rec["original"]["name"]],
            "step identity mismatch",
        )
    with gzip.open(root / "results/designs.csv.gz", "rt") as stream:
        rows = list(csv.DictReader(stream))
    verify_ledger(rows, designs, tags, repeats, matches, steps)
    check(len(rows) == (9152 if followup else 9618), "incorrect decision count")
    return rows


def references():
    """Tie measured harness hashes to independent benchmark rows, including rejected changes."""
    refs = {}
    for panel in ("screen", "confirmation"):
        for r in read(f"data/{panel}.json")["rows"]:
            d = r["design"]
            check(not d["legal"] and d["overflow"] == "wrap", "expected full legal domain")
            check(d["name"] not in refs, "duplicate design")
            refs[d["name"]] = d
    routes = {p.stem: read(p)["key"] for p in Path("results/routes").glob("*.json")}
    steps = {p.stem: read(p) for p in Path("proofs/steps").glob("*.json")}
    jobs = {}
    seen = set()

    def bind(row, column, d, ref):
        rid = row[column]
        route = routes[rid]
        seen.add(rid)
        check(
            digest(route) == rid
            and route["id"] == ref["name"]
            and route["seed"] == int(row["route_seed"])
            and route["mhz"] == 50,
            "route mismatch",
        )
        key = route["sha256"]
        binding = (ref, digest(d), route["flow"]["versions"]["yosys"])
        check(jobs.setdefault(key, binding) == binding, "harness serves different interfaces")

    for row in ledger(Path("."), refs, steps):
        ref = refs[row["design"]]
        bind(row, "base_route", ref, ref)
        if row["trial_route"]:
            st = steps[row["proof"]]
            check(st["original"] == ref, "different consumer")
            bind(row, "trial_route", st["changed"], ref)
    check(seen == routes.keys() and len(jobs) == 230 and len(refs) == 181, "incomplete inventory")
    return jobs


def word(t, w, signed, env):
    if isinstance(t, str):
        return env[t]
    if type(t) is int:
        check(0 <= t < 2**w, "literal outside word")
        return "#b" + format(t, f"0{w}b")
    op, *xs = t
    terms = [word(c, w, signed, env) for c in xs]
    if op in {"ifeq", "iflt"}:
        rel = "=" if op == "ifeq" else ("bvslt" if signed else "bvult")
        a, b, x, y = terms
        return f"(ite ({rel} {a} {b}) {x} {y})"
    check(op in "not neg and or xor add sub mul shl sar shr".split(), "unknown word operator")
    name = {"sar": "bvashr", "shr": "bvlshr"}.get(op, "bv" + op)
    return "(" + name + " " + " ".join(terms) + ")"


def lut(truth, inputs):
    """I0 selects neighboring truth bits. I3 selects the lower or upper half."""
    values = ["#b" + s for s in reversed(truth)]
    for p in inputs:
        paired = zip(values[::2], values[1::2], strict=True)
        values = [lo if lo == hi else f"(ite (= {p} #b1) {hi} {lo})" for lo, hi in paired]
    check(len(values) == 1, "LUT width")
    return values[0]


def validate_wires(net):
    # Yosys numbers real wires from 2. The constants are one-character strings.
    def valid(n):
        return (type(n) is int and n >= 2) or (type(n) is str and n in {"0", "1"})

    for p in net["ports"].values():
        check(all(map(valid, p["bits"])), "invalid port wire")
    for _, _, pins in net["cells"]:
        check(all(map(valid, pins.values())), "invalid primitive wire")


def formula(net, ref):
    validate_wires(net)
    w = ref["width"]
    lines = ["(set-logic QF_BV)"]
    inputs = {}
    outputs = []
    ports = net["ports"]
    check(len(ports) == 1 + len(ref["inputs"]) + len(ref["outputs"]), "interface size")

    def port(name, direction, width):
        p = ports[name]
        check(
            p["direction"] == direction
            and len(p["bits"]) == width
            and not any(p.get(k) for k in ["offset", "upto", "signed"]),
            "bad port " + name,
        )
        return p["bits"]

    clock = port("tf_clock", "input", 1)[0]
    check(type(clock) is int, "clock")
    env = {}
    for i, name in enumerate(ref["inputs"]):
        env[name] = f"a0_{i}"
        for tick in range(3):
            lines.append(f"(declare-const a{tick}_{i} (_ BitVec {w}))")
        for j, bit in enumerate(port("tf_i" + str(i), "input", w)):
            check(type(bit) is int and bit not in inputs and bit != clock, "input collision")
            inputs[bit] = (i, j)
    for i, t in enumerate(ref["outputs"].values()):
        outputs.append((port("tf_o" + str(i), "output", w), word(t, w, ref["signed"], env)))

    drivers = {}
    for kind, config, pins in net["cells"]:
        if kind == "$scopeinfo":
            check(not pins, "scope contains logic")
            continue
        if kind == "SB_DFF":
            check(
                set(pins) == {"Q", "D", "C"} and pins["C"] == clock and not config, "clock domain"
            )
            y = pins["Q"]
        elif kind == "SB_CARRY":
            check(set(pins) == {"CO", "CI", "I0", "I1"} and not config, "carry primitive")
            y = pins["CO"]
        elif kind == "SB_LUT4":
            check(set(pins) == {"O", "I0", "I1", "I2", "I3"} and set(config) == {"LUT_INIT"}, "LUT")
            check(re.fullmatch("[01]{16}", config["LUT_INIT"]), "unresolved LUT")
            y = pins["O"]
        else:
            raise ValueError("unsupported primitive " + kind)
        check(
            type(y) is int and y not in drivers and y not in inputs and y != clock,
            "ambiguous driver",
        )
        drivers[y] = (kind, config, pins)

    active = set()

    @cache
    def signal(bit, tick):
        if bit in ("0", "1"):
            return "#b" + bit
        check(type(bit) is int and (bit, tick) not in active, "unknown bit or logic cycle")
        if bit in inputs:
            i, j = inputs[bit]
            return f"((_ extract {j} {j}) a{tick}_{i})"
        active.add((bit, tick))
        kind, config, pins = drivers[bit]
        node = f"s{tick}_{bit}"
        if kind == "SB_DFF" and tick == 0:
            lines.append(f"(declare-const {node} (_ BitVec 1))")
        else:
            if kind == "SB_DFF":
                term = signal(pins["D"], tick - 1)
            elif kind == "SB_CARRY":
                a, b, c = [signal(pins[p], tick) for p in ("I0", "I1", "CI")]
                term = f"(bvor (bvand {a} {b}) (bvand {c} (bvor {a} {b})))"
            else:
                bits = [signal(pins[f"I{i}"], tick) for i in range(4)]
                term = lut(config["LUT_INIT"], bits)
            lines.append(f"(define-fun {node} () (_ BitVec 1) {term})")
        active.remove((bit, tick))
        return node

    matches = []
    for bits, target in outputs:
        result = signal(bits[0], 2)
        for bit in bits[1:]:
            result = f"(concat {signal(bit, 2)} {result})"
        matches.append(f"(= {result} {target})")
    # No hypothesis is asserted. A SAT model would be a violating arbitrary input,
    # follow-up input or initial register valuation after the two rising edges.
    lines += ["(assert (not (and true " + " ".join(matches) + ")))", "(check-sat)", "(exit)"]
    return "\n".join(lines) + "\n"


class Diagram:
    """Reduced ordered binary decision diagram. Terminals have identifiers 0 and 1."""

    def __init__(self):
        self.nodes = [(float("inf"), 0, 0), (float("inf"), 1, 1)]
        self.unique = {}
        self.ite = lru_cache(maxsize=200000)(self.split)

    def node(self, bit, zero, one):
        if zero == one:
            return zero
        key = (bit, zero, one)
        ident = self.unique.get(key)
        if ident is None:
            ident = len(self.nodes)
            check(ident < 1250000, "decision diagram exceeds audit budget")
            self.unique[key] = ident
            self.nodes.append(key)
        return ident

    def split(self, test, yes, no):
        if test == 1 or yes == no:
            return yes
        if test == 0:
            return no
        if yes == 1 and no == 0:
            return test
        a, b, c = self.nodes[test], self.nodes[yes], self.nodes[no]
        bit = min(a[0], b[0], c[0])
        zero = self.ite(
            a[1] if a[0] == bit else test, b[1] if b[0] == bit else yes, c[1] if c[0] == bit else no
        )
        one = self.ite(
            a[2] if a[0] == bit else test, b[2] if b[0] == bit else yes, c[2] if c[0] == bit else no
        )
        return self.node(bit, zero, one)

    def xor(self, a, b):
        return self.ite(a, self.ite(b, 0, 1), b)

    def add(self, a, b, carry=0):
        out = []
        for x, y in zip(a, b, strict=True):
            parity = self.xor(x, y)
            out.append(self.xor(parity, carry))
            carry = self.ite(parity, carry, x)
        return out


def dense_product(ref):
    term = ref["outputs"].get("out")
    w = ref["width"]
    if len(ref["outputs"]) != 1 or not isinstance(term, list):
        return False
    if term[0] == "mul" and term[2] == (1 << w) - 4:
        return True
    return (
        term[0] == "sub"
        and isinstance(term[2], list)
        and term[2][0] == "mul"
        and (1 << w) - 8 in term[2][1:]
    )


def product_proof(net, ref):
    """Check dense constant multipliers without a general multiplier SAT search.

    First call formula() to check all ports, clocks, primitives and the dependency graph.
    Canonical diagram equality is then sufficient, with no unproved internal cutpoints.
    """
    validate_wires(net)
    check(dense_product(ref) and len(ref["inputs"]) <= 2, "outside the product subproblem")
    b = Diagram()
    w = ref["width"]
    ports = net["ports"]
    source = {}
    words = {}
    for i, name in enumerate(ref["inputs"]):
        wires = ports[f"tf_i{i}"]["bits"]
        words[name] = [b.node(2 * j + i, 0, 1) for j in range(w)]
        source.update({wire: (i, j) for j, wire in enumerate(wires)})
    if len(words) == 2 and ref["outputs"]["out"][0] == "mul":
        # (u,v) -> (u,u+v mod 2^w) is a bijection. Its inverse subtracts the first
        # word from the second. This keeps the subtraction cone compact without
        # excluding inputs. The netlist and the reference use the same basis.
        first, second = ref["inputs"]
        words[second] = b.add(words[first], words[second])
    drivers = {}
    for kind, config, pins in net["cells"]:
        if kind != "$scopeinfo":
            out = {"SB_DFF": "Q", "SB_CARRY": "CO", "SB_LUT4": "O"}[kind]
            drivers[pins[out]] = (kind, config, pins)

    # Allocate a separate namespace for arbitrary initial flip-flop values.
    # Raw net identifiers never select variables in the decision diagram.
    initial = {
        q: 6 * w + i
        for i, q in enumerate(sorted(n for n, (k, _, _) in drivers.items() if k == "SB_DFF"))
    }

    @cache
    def signal(wire, tick):
        if wire in ("0", "1"):
            return int(wire)
        if wire in source:
            i, j = source[wire]
            if tick == 0:
                return words[ref["inputs"][i]][j]
            return b.node(2 * w * tick + 2 * j + i, 0, 1)
        kind, config, pins = drivers[wire]
        if kind == "SB_DFF":
            if tick == 0:
                return b.node(initial[wire], 0, 1)
            return signal(pins["D"], tick - 1)
        if kind == "SB_CARRY":
            x, y, c = [signal(pins[k], tick) for k in ("I0", "I1", "CI")]
            return b.ite(x, b.ite(y, 1, c), b.ite(y, c, 0))
        vals = [int(v) for v in reversed(config["LUT_INIT"])]
        for k in range(4):
            sel = signal(pins[f"I{k}"], tick)
            vals = [b.ite(sel, hi, lo) for lo, hi in zip(vals[::2], vals[1::2], strict=True)]
        return vals[0]

    def evaluate(t):
        if isinstance(t, str):
            return words[t]
        if type(t) is int:
            return [t >> i & 1 for i in range(w)]
        op, left, right = t
        if op == "mul":
            if isinstance(left, int):
                left, right = right, left
            check(
                type(right) is int and right in {(1 << w) - 4, (1 << w) - 8}, "unsupported product"
            )
            amount = 2 if right == (1 << w) - 4 else 3
            # Multiplication by -2^k modulo the word is a shift of the modular negation.
            operand = evaluate(left)
            negated = b.add([0] * w, [b.ite(i, 0, 1) for i in operand], 1)
            return ([0] * amount + negated)[:w]
        x, y = evaluate(left), evaluate(right)
        if op == "add":
            return b.add(x, y)
        if op == "sub":
            return b.add(x, [b.ite(i, 0, 1) for i in y], 1)
        check(op == "xor", "unexpected multiplier operand")
        return [b.xor(i, j) for i, j in zip(x, y, strict=True)]

    target = evaluate(ref["outputs"]["out"])
    for j, wire in enumerate(ports["tf_o0"]["bits"]):
        check(signal(wire, 2) == target[j], f"mismatch on product bit {j}")
    nodes = len(b.nodes)
    b.ite.cache_clear()
    signal.cache_clear()
    b.unique.clear()
    b.nodes.clear()
    return nodes


def solve(source, solver):
    cmd = [solver, "--lang", "smt2"] if solver == "cvc5" else [solver]
    run = subprocess.run(cmd, input=source, timeout=240, text=True, capture_output=True)
    check(
        run.returncode == 0 and run.stdout.strip() == "unsat",
        (run.stderr + run.stdout)[-500:] or "incomplete proof",
    )


def inspect(row, refs):
    k = row["key"]
    h = k["harness_sha256"]
    ref, d, build = refs[h]
    check(k["design_sha256"] == d and k["yosys"] == build, "mapped identity")
    return h, formula(row["net"], ref)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--graphs", type=Path, default=Path("data/netlists.jsonl.gz"))
    ap.add_argument("--solver", choices=["cvc5", "yices-smt2"], default="yices-smt2")
    ap.add_argument("--dump", type=Path, help="emit solver inputs into a new directory")
    args = ap.parse_args()
    if args.dump:
        args.dump.mkdir(parents=True, exist_ok=False)
    refs = references()
    hashes = {}
    kinds = Counter()
    diagrams = {}
    with gzip.open(args.graphs, "rt") as stream:
        for line in stream:
            row = json.loads(line)
            h, src = inspect(row, refs)
            check(h not in hashes, "duplicate graph")
            if args.dump:
                (args.dump / (h + ".smt2")).write_text(src)
            ref = refs[h][0]
            if dense_product(ref):
                diagrams[h] = product_proof(row["net"], ref)
            else:
                solve(src, args.solver)
            hashes[h] = sha(src.encode())
            kinds.update(c[0] for c in row["net"]["cells"] if c[0] != "$scopeinfo")
    check(hashes.keys() == refs.keys(), "missing graphs")
    print(
        json.dumps(
            dict(
                graphs_sha256=sha(args.graphs.read_bytes()),
                obligations_sha256=digest(hashes),
                solver=args.solver,
                proved=len(hashes),
                smt=len(hashes) - len(diagrams),
                diagram_nodes=dict(sorted(diagrams.items())),
                primitives=dict(sorted(kinds.items())),
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
