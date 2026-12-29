"""Portable typed rules. A packet carries no wires, snippets, assumptions or proof status."""

from __future__ import annotations

from .common import digest, dump, require
from .graph import signed

SCHEMA = "traceforge-portable/1"
SHARE = {"share-product": "exclusive-product-uses", "share-sum": "exclusive-sum-uses"}
LOCAL = {
    "affine-product": "affine-encoding",
    "visible-values": "projected-coefficients",
    "narrow-product": "operand-ranges",
    "disjoint-add": "disjoint-bits",
    "contained-sub": "contained-bits",
}


def shape(g, sites):
    return sorted([[g.cells[s]["type"][1:], len(g.y(s)), signed(g.cells[s])] for s in sites])


def compile_rule(g, p):
    r = {k: v for k, v in p.items() if k not in ("sites", "selectors", "keep", "fused_low")}
    r["inputs"] = shape(g, p["sites"])
    r["condition"] = (SHARE | LOCAL)[p["rule"]]
    r["overflow"] = "wrap"
    return r


def unique(plans):
    result = []
    for p in plans:
        if p not in result:
            result.append(p)
    return result


def pack(g, plans, source):
    rules = unique(compile_rule(g, p) for p in plans)
    return validate(dict(schema=SCHEMA, source_sha256=digest(source), rules=rules))


def validate(packet):
    from .search import learned_add

    require(
        len(dump(packet)) <= 65536
        and set(packet) == {"schema", "rules", "source_sha256"}
        and packet["schema"] == SCHEMA,
        "unsupported rule library",
    )
    sha = packet["source_sha256"]
    require(
        type(sha) is str and len(sha) == 64 and set(sha) <= set("0123456789abcdef"), "source digest"
    )
    rules = packet["rules"]
    require(type(rules) is list and 1 <= len(rules) <= 16 and unique(rules) == rules, "rule count")
    base = {"rule", "inputs", "condition", "overflow"}
    for p in rules:
        op = p["rule"]
        require(
            op in SHARE | LOCAL
            and p["overflow"] == "wrap"
            and p["condition"] == (SHARE | LOCAL)[op],
            "unknown rule or arithmetic",
        )
        operands = p["inputs"]
        require(
            type(operands) is list and operands == sorted(operands), "unsorted operation shapes"
        )
        for kind, w, sign in operands:
            require(
                kind in {"mul", "add", "sub"}
                and type(w) is int
                and 2 <= w <= 64
                and type(sign) is bool,
                "word shape",
            )
        if op in SHARE:
            require(
                set(p) == base
                and 2 <= len(operands) <= 4
                and all((t[0] == "mul") == (op == "share-product") for t in operands),
                "sharing rule",
            )
            continue
        require(len(operands) == 1, "local rule arity")
        kind, w, _ = operands[0]
        extras = {
            "affine-product": {"operand", "encoding"},
            "visible-values": {"operand", "values"},
            "narrow-product": {"sizes"},
            "disjoint-add": {"origin"},
            "contained-sub": set(),
        }[op]
        require(
            set(p) == base | extras
            and kind == {"disjoint-add": "add", "contained-sub": "sub"}.get(op, "mul"),
            "unexpected rule fields",
        )
        if "operand" in extras:
            require(type(p["operand"]) is int and p["operand"] in (0, 1), "operand role")
        if op == "disjoint-add":
            require(p["origin"] == learned_add(), "learned identity")
        elif op == "visible-values":
            values = p["values"]
            require(
                type(values) is list
                and 1 <= len(values) <= 4
                and values == sorted(set(values))
                and all(type(n) is int and 0 <= n < 1 << w for n in values),
                "coefficient table",
            )
        elif op == "affine-product":
            start, k, sign, m, c = p["encoding"]
            require(
                all(type(n) is int for n in (start, k, m, c))
                and type(sign) is bool
                and 1 <= k < w
                and 0 <= start <= w - k
                and 0 < abs(m) < 1 << w
                and abs(c) < 1 << w,
                "encoding",
            )
        elif op == "narrow-product":
            require(
                len(p["sizes"]) == 2
                and all(
                    type(k) is int and 1 <= k <= w and type(sign) is bool for k, sign in p["sizes"]
                ),
                "operand range",
            )
    return packet


def instantiate(packet, g, s):
    """Try both operand orders for commutative products. Recompute every tap."""
    options = []
    for rule in packet["rules"]:
        if rule["inputs"] != shape(g, [s]):
            continue
        p = {k: v for k, v in rule.items() if k not in ("inputs", "condition", "overflow")}
        p["sites"] = [s]
        options.append(p)
        if "operand" in p:
            options.append(dict(p, operand=1 - p["operand"]))
        if "sizes" in p:
            options.append(dict(p, sizes=p["sizes"][::-1]))
    return unique(options)
