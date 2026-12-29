#!/usr/bin/env python3
"""Independent Verilog miter and fault injection for TraceForge RTL job bundles.

Uses only Python's standard library, Yosys and Yices. No optimizer imports, no
execution of a supplied script, no model and no assumptions on primary inputs.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import re
import subprocess
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory


def check(ok, why):
    if not ok:
        raise ValueError(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    def unique(pairs):
        obj = dict(pairs)
        check(len(pairs) == len(obj), "duplicate JSON key")
        return obj

    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def ident(name):
    check(isinstance(name, str) and re.fullmatch("[A-Za-z_][A-Za-z0-9_$]*", name), "identifier")
    return name


def run(root, argv):
    res = subprocess.run(
        argv,
        capture_output=True,
        cwd=root,
        timeout=600,
        text=True,
        env={**os.environ, "HOME": str(root), "LC_ALL": "C"},
    )
    check(res.returncode in ((0, 20) if argv[0] == "yices-sat" else (0,)), res.stderr[-600:])
    return res.stdout


def yosys(root, script):
    return run(root, ["yosys", "-QT", "-p", script])


def normalized(file, top):
    read = f"read_rtlil {file}" if file.endswith(".il") else f"read_verilog -sv -noautowire {file}"
    return f"{read}; hierarchy -check -top {top}; proc; flatten -noscopeinfo; opt_clean; check -assert; scc -expect 0; "


def ports(mod):
    return [
        (
            ident(n),
            p["direction"],
            len(p["bits"]),
            bool(p.get("signed")),
            p.get("offset", 0),
            bool(p.get("upto")),
        )
        for n, p in mod["ports"].items()
    ]


def vec(w):
    return f"[{w - 1}:0]"


def assignment(header, name, w):
    header.append(f"input {vec(w)} {name}")
    return name


def compare(root, top, kind):
    # Generate a fresh Verilog assertion over concatenated *positional* outputs
    # and substitute ordinary ports for the two designs. Check metadata apart.
    script = ""
    for orig, key, op in (("source", "old", "tf_orig"), ("result", "new", "tf_final")):
        script += normalized(orig + "." + kind, top)
        script += f"write_json {key}.json; rename {top} {op}; design -stash {key}; "
    script += "design -copy-from old tf_orig; design -copy-from new tf_final; write_rtlil pair.il"
    yosys(root, script)
    g = load(root / "old.json")["modules"][top]
    final = load(root / "new.json")["modules"][top]
    check(ports(g) == ports(final), "port contract")
    header, lines, signals, left, right = [], [], [], [], []
    for i, (_, direction, w, *_) in enumerate(ports(g)):
        if direction == "input":
            name = assignment(header, "pi" + str(i), w)
            signals.append((name, name))
        else:
            check(direction == "output", "inout")
            a, b = f"old{i}", f"new{i}"
            lines.append(f"wire {vec(w)} {a}, {b};")
            signals.append((a, b))
            left.append(a)
            right.append(b)
    header.append("output bad")
    a, b = zip(*signals)
    lines += [
        "tf_orig before_dut(" + ",".join(a) + ");",
        "tf_final after_dut(" + ",".join(b) + ");",
        "assign bad={" + ",".join(left) + "}!={" + ",".join(right) + "};",
    ]
    job(root, "read_rtlil pair.il", header, lines, [])
    return g


def job(root, prefix, header, lines, positive):
    raw = "module audit(" + ", ".join(header) + ");\n" + "\n".join(lines) + "\nendmodule\n"
    (root / "assertion.v").write_text(raw)
    script = (
        prefix + "; read_verilog -sv -noautowire assertion.v; hierarchy -check -top audit; "
        "proc; flatten; opt_clean; check -assert; scc -expect 0; "
    )
    for output in positive:
        script += f"sat -set-def-inputs -set {output} 1 -show {output} audit; "
    script += "sat -set-def-inputs -prove bad 0 -verify -dump_cnf check.cnf audit"
    log = yosys(root, script)
    check(log.count("SAT solving finished - model found:") == len(positive), "vacuous site")
    check("SAT proof finished - no model found: SUCCESS!" in log, "unproved miter")
    check(run(root, ["yices-sat", "check.cnf"]).strip() == "unsat", "Yices disagrees")


def expose(mod, key, direction, pins):
    check(key not in mod["netnames"] and key not in mod["ports"], "probe name collision")
    mod["ports"][key] = dict(direction=direction, bits=pins)
    mod["netnames"][key] = dict(bits=pins, attributes={}, hide_name=0)


def selector(tree, exposed):
    op = tree[0]
    if op == "b":
        return exposed[tree[1]]
    if op in ("1", "0"):
        return "1'b" + op
    if op == "!":
        return "!(" + selector(tree[1], exposed) + ")"
    check(op in ("&", "|"), "control")
    return "(" + op.join(selector(t, exposed) for t in tree[1:]) + ")"


def control_bits(expr):
    if expr[0] == "b":
        yield expr[1]
    elif expr[0] in ("!", "&", "|"):
        for e in expr[1:]:
            yield from control_bits(e)


def integer(v, limit=2**65):
    check(type(v) is int and -limit <= v <= limit, "noninteger parameter")
    return v


def literal(w, n):
    return f"{w}'h{integer(n) % (1 << w):x}"


def sliced(v, start, n, w, sign):
    check(type(sign) is bool and 0 <= integer(start) < w and 0 < integer(n) <= w - start, "slice")
    top = start + n - 1
    bits = f"{v}[{top}:{start}]"
    if n == w:
        return bits
    ext = f"{v}[{top}]" if sign else "1'b0"
    return "{{" + str(w - n) + "{" + ext + "}}," + bits + "}"


def predicate(p, j, index, width, exposed):
    a, b = f"aa{index}", f"bb{index}"
    r = p["rule"]
    if r in ("share-sum", "share-product"):
        return selector(p["selectors"][j], exposed)
    if r == "disjoint-add":
        return f"(({a}&{b})==0)"
    if r == "contained-sub":
        return f"(({a}&{b})=={b})"
    if r == "narrow-product":
        return " && ".join(
            f"({val}=={sliced(val, 0, k, width, sign)})"
            for val, (k, sign) in zip([a, b], p["sizes"], strict=True)
        )
    check(p["operand"] in (0, 1), "operand")
    v = (a, b)[p["operand"]]
    if r == "visible-values":
        return " || ".join(f"({v}=={literal(width, n)})" for n in p["values"])
    check(r == "affine-product", "rule")
    start, k, sign, m, c = p["encoding"]
    return f"({v}==({literal(width, m)}*{sliced(v, start, k, width, sign)}+{literal(width, c)}))"


def cuts(root, g, plans):
    public = ports(g)
    flat = [(p, j, s) for p in plans for j, s in enumerate(p["sites"])]
    sites = [s for p, j, s in flat]
    check(1 <= len(set(sites)) == len(sites) <= 6, "targets")
    cells = [g["cells"][s] for s in sites]
    widths = [len(c["connections"]["Y"]) for c in cells]
    header, lines, inputs, outputs = [], [], [], []
    for i, (name, direction, w, *_) in enumerate(public):
        if direction == "input":
            inputs.append(f".{name}(" + assignment(header, f"pi{i}", w) + ")")
        else:
            outputs.append(name)
    # Disconnect each producer. Expose its true value, both operands, and
    # selector bits as separate observations. Both worlds use the same PIs.
    fresh = 1 + max(
        bit
        for c in g["cells"].values()
        for word in c["connections"].values()
        for bit in word
        if type(bit) is int
    )
    fresh = max(
        fresh, 1 + max(b for d in g["netnames"].values() for b in d["bits"] if type(b) is int)
    )
    extra = []
    for i, c in enumerate(cells):
        check(c["type"] in ("$add", "$sub", "$mul"), "not arithmetic")
        pins = c["connections"]
        w = widths[i]
        assignment(header, f"t{i}", w)
        assignment(header, f"u{i}", w)
        expose(g, f"cut{i}", "input", pins["Y"])
        pins["Y"] = list(range(fresh, fresh + w))
        fresh += w
        expose(g, f"true{i}", "output", pins["Y"])
        extra.append(f"true{i}")
        for key, alias in (("A", "aa"), ("B", "bb")):
            k = f"{alias}_raw{i}"
            expose(g, k, "output", pins[key])
            extra.append(k)
            cast = "$signed" if int(c["parameters"][key + "_SIGNED"], 2) else "$unsigned"
            lines.append(f"wire {vec(w)} {alias}{i};")
            lines.append(f"assign {alias}{i} = {cast}(left_{k});")
    sel_bits = {b for p in plans for expr in p.get("selectors", []) for b in control_bits(expr)}
    exposed = {}
    for i, b in enumerate(sorted(sel_bits)):
        key = f"control{i}"
        expose(g, key, "output", [integer(b)])
        extra.append(key)
        exposed[b] = "left_" + key
    (root / "probes.json").write_text(json.dumps(dict(modules=dict(tf_probe=g))))

    def instance(prefix, flip=None):
        connect = inputs + [f".cut{i}({'u' if i == flip else 't'}{i})" for i in range(len(flat))]
        for name in outputs + (extra if flip is None else []):
            w = len(g["ports"][name]["bits"])
            lines.append(f"wire {vec(w)} {prefix}_{name};")
            connect.append(f".{name}({prefix}_{name})")
        lines.append(f"tf_probe {prefix}(" + ", ".join(connect) + ");")

    instance("left")
    fail, positives = [], []
    for i, (plan, j, site) in enumerate(flat):
        instance(f"right{i}", i)
        gate = predicate(plan, j, i, widths[i], exposed)
        lines.append(f"wire enable{i} = {gate};")
        k = integer(plan["keep"][j])
        check(0 <= k < widths[i], "bad retained prefix")
        same = f"(t{i}[{k - 1}:0]==u{i}[{k - 1}:0])" if k else "1'b1"
        diff = " || ".join(f"(left_{o}!=right{i}_{o})" for o in outputs)
        equal_others = (
            " && ".join(f"(t{h}==left_true{h})" for h in range(len(flat)) if h != i) or "1'b1"
        )
        lines.append(f"wire observes{i}=({diff});")
        fail.append(f"(!enable{i} && {same} && observes{i})")
        positives.append(f"live{i}")
        header.append(f"output live{i}")
        lines.append(f"assign live{i}=enable{i} && {same} && observes{i} && ({equal_others});")
        if k:
            positives.append(f"residue{i}")
            header.append(f"output residue{i}")
            delta = literal(widths[i], 1 << (k - 1))
            lines.append(
                f"assign residue{i}=!enable{i} && ((t{i}^u{i})=={delta}) "
                f"&& observes{i} && ({equal_others});"
            )
    for p in plans:
        for a, b in combinations(p["sites"], 2):
            fail.append(f"(enable{sites.index(a)} && enable{sites.index(b)})")
    header.append("output bad")
    lines.append("assign bad=" + " || ".join(fail) + ";")
    job(root, "read_json probes.json", header, lines, positives)
    return dict(sites=len(sites), nonvacuity=len(positives), adverse_cases=len(fail))


def routes(job, r):
    entry = r["attempts"][r["accepted"]]
    target = r["mhz"]
    check(entry["status"] == "accepted" and entry["after"] == r["after"], "acceptance record")
    check(0 < target <= 1000 and len(set(r["seeds"])) == len(r["seeds"]) > 0, "route settings")
    gain = []
    for seed, a, b in zip(r["seeds"], r["before"], r["after"], strict=True):
        for key, row in [("source", a), ("result", b)]:
            check(row["mhz"] == target and row["seed"] == seed, "budget mismatch")
            name = f"{key}-{integer(seed)}"
            configuration = gzip.decompress((job / (name + ".asc.gz")).read_bytes())
            check(
                sha(configuration) == row["route_sha256"]
                and configuration
                and b".device 8k" in configuration,
                "routed configuration",
            )
            info = load(job / (name + ".json"))
            check(len(info["fmax"]) == 1 and info["critical_paths"], "missing clock path")
            clock = next(iter(info["fmax"].values()))
            check(
                clock["constraint"] == target
                and math.isfinite(clock["achieved"])
                and clock["achieved"] == row["fmax_mhz"] >= target
                and row["meets"],
                "failed clock",
            )
            used = {key: v["used"] for key, v in info["utilization"].items()}
            check(
                used == row["used"] and used["ICESTORM_LC"] == row["cells"],
                "different measured area",
            )
        check(
            a["cells"] > b["cells"] > 0 and all(b["used"][k] <= v for k, v in a["used"].items()),
            "regression",
        )
        gain.append(100 * (a["cells"] - b["cells"]) / a["cells"])
    check(min(gain) == r["gain_pct"], "wrong benefit")
    return min(gain)


def verify(job, source):
    r = load(job / "report.json")
    check(r["state"] == "complete" and r["decision"] == "replace", "no winner")
    top = ident(r["top"])
    kind = r["kind"]
    check(kind in ("v", "il"), "format")
    raw = source.read_bytes()
    result = (job / ("result." + kind)).read_bytes()
    check(
        (job / ("source." + kind)).read_bytes() == raw and sha(raw) == r["source_sha256"], "input"
    )
    check(sha(result) == r["result_sha256"], "result")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / ("source." + kind)).write_bytes(raw)
        (root / ("result." + kind)).write_bytes(result)
        g = compare(root, top, kind)
        check(
            ports(g)
            == [
                (p["name"], p["direction"], p["width"], p["signed"], p["offset"], p["upto"])
                for p in r["ports"]
            ],
            "incorrect saved port list",
        )
        findings = cuts(root, g, r["attempts"][r["accepted"]]["plans"])
    return dict(
        top=top,
        source_sha256=sha(raw),
        result_sha256=sha(result),
        whole="unsat",
        inactive_cuts="unsat",
        **findings,
        placement_pairs=len(r["seeds"]),
        gain_pct=routes(job, r),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    parser.add_argument("source", type=Path)
    a = parser.parse_args()
    print(json.dumps(verify(a.job, a.source), indent=2))
