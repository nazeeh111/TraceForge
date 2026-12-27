"""The trusted input boundary. No expression strings or user solver programs."""

import hashlib
import json
import re
from dataclasses import dataclass, replace

OPS = {
    "neg": 1,
    "not": 1,
    "and": 2,
    "or": 2,
    "xor": 2,
    "add": 2,
    "sub": 2,
    "mul": 2,
    "shl": 2,
    "shr": 2,
    "sar": 2,
    "iflt": 4,
    "ifeq": 4,
}
SHIFTS = {"shl", "shr", "sar"}
CMPS = {"lt", "le", "eq", "ne"}
# Verilog identifiers are rendered escaped. Reserve names used by the backend.
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,62}")
RESERVED = {"tf_clock", "tf_gold", "tf_gate", "tf_top", "tf_valid", "tf_miter"}


class Invalid(ValueError):
    """Outside the closed circuit language or the proof contract."""


def require(test, message):
    if not test:
        raise Invalid(message)


def unique(items):
    obj = dict(items)
    require(len(obj) == len(items), "duplicate JSON key")
    return obj


def loads(raw):
    require(len(raw) <= 4_194_304, "file too large")
    return json.loads(raw, object_pairs_hook=unique)


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(obj):
    return hashlib.sha256(encode(obj).encode()).hexdigest()


def name(s):
    require(
        type(s) is str and NAME.fullmatch(s) and not s.startswith("tf_") and s not in RESERVED,
        "invalid identifier",
    )
    return s


def head(raw, keys):
    require(
        type(raw) is dict and raw.keys() == set(keys.split()),
        "unexpected or missing fields",
    )
    require(type(raw["width"]) is int and 2 <= raw["width"] <= 32, "width must be 2..32")
    require(type(raw["signed"]) is bool, "signed must be Boolean")
    require(raw["overflow"] == "wrap", "only modular arithmetic is supported")
    name(raw["name"])


def parse(x, width, scope=None, depth=0):
    require(depth <= 32, "expression too deep")
    if type(x) is int:
        require(0 <= x < 1 << width, "constant must be a raw word")
        return x
    if type(x) is str:
        require(scope is None or x in scope, "unbound input " + x)
        return name(x)
    require(type(x) in (list, tuple) and 0 < len(x) <= 5 and type(x[0]) is str, "bad node")
    op = x[0]
    require(OPS.get(op) == len(x) - 1, "unrecognized operation or arity")
    if op in SHIFTS:
        require(type(x[2]) is int and 0 <= x[2] < width, "shift count outside word")
    return (op, *(parse(t, width, scope, depth + 1) for t in x[1:]))


def predicates(raw, width, scope):
    require(
        type(raw) in (tuple, list) and len(raw) <= 16,
        "condition must be a short conjunction",
    )
    out = []
    for p in raw:
        require(
            type(p) in (list, tuple) and len(p) == 3 and type(p[0]) is str and p[0] in CMPS,
            "bad predicate",
        )
        out.append((p[0], parse(p[1], width, scope), parse(p[2], width, scope)))
    return tuple(out)


def names(t):
    if isinstance(t, str):
        return {t}
    if isinstance(t, int):
        return set()
    return set().union(*(names(child) for child in t[1:]))


def subst(t, env):
    if isinstance(t, tuple):
        return (t[0], *(subst(i, env) for i in t[1:]))
    return env[t] if isinstance(t, str) else t


def match(pattern, node, env):
    if isinstance(pattern, str):
        return env.setdefault(pattern, node) == node
    if isinstance(pattern, int):
        return node == pattern
    return (
        isinstance(node, tuple)
        and pattern[0] == node[0]
        and all(match(a, b, env) for a, b in zip(pattern[1:], node[1:], strict=True))
    )


def sites(t, path=()):
    if isinstance(t, tuple):
        yield path, t
        for i, child in enumerate(t[1:], 1):
            yield from sites(child, (*path, i))


def put(t, path, repl):
    if not path:
        return repl
    i, *rest = path
    return (*t[:i], put(t[i], rest, repl), *t[i + 1 :])


def cost(t):
    """Ordering for search only. Never report this as physical area."""
    return sum(
        {
            "mul": 12,
            "add": 4,
            "sub": 4,
            "neg": 4,
            "iflt": 6,
            "ifeq": 3,
            "shl": 0,
            "shr": 0,
            "sar": 0,
        }.get(n[0], 1)
        for _, n in sites(t)
    )


@dataclass(frozen=True)
class Design:
    name: str
    width: int
    signed: bool
    inputs: tuple
    outputs: tuple
    legal: tuple

    @classmethod
    def read(cls, obj):
        head(obj, "name width signed overflow inputs outputs legal")
        ins, outs, w = obj["inputs"], obj["outputs"], obj["width"]
        require(type(ins) in (list, tuple) and 1 <= len(ins) <= 12, "bad inputs")
        require(type(outs) is dict and 1 <= len(outs) <= 8, "bad outputs")
        ids = [name(i) for i in (*ins, *outs)]
        require(len(set(ids)) == len(ids), "duplicate port")
        return cls(
            obj["name"],
            w,
            obj["signed"],
            tuple(ins),
            tuple((k, parse(v, w, ins)) for k, v in outs.items()),
            predicates(obj["legal"], w, ins),
        )

    def data(self):
        return dict(
            name=self.name,
            width=self.width,
            signed=self.signed,
            overflow="wrap",
            inputs=self.inputs,
            outputs=dict(self.outputs),
            legal=self.legal,
        )

    def change(self, key, path, repl):
        outs = dict(self.outputs)
        outs[key] = parse(put(outs[key], path, repl), self.width, self.inputs)
        return replace(self, outputs=tuple(outs.items()))

    def interface(self):
        return (
            self.name,
            self.width,
            self.signed,
            self.inputs,
            tuple(k for k, _ in self.outputs),
            self.legal,
        )


@dataclass(frozen=True)
class Rule:
    name: str
    width: int
    signed: bool
    lhs: tuple
    rhs: object
    when: tuple

    @classmethod
    def read(cls, obj):
        head(obj, "name width signed overflow lhs rhs when")
        w = obj["width"]
        lhs = parse(obj["lhs"], w)
        scope = names(lhs)
        require(
            isinstance(lhs, tuple) and 1 <= len(scope) <= 8,
            "pattern needs inputs and an operator",
        )
        rhs = parse(obj["rhs"], w, scope)
        require(lhs != rhs, "identity rewrite")
        return cls(obj["name"], w, obj["signed"], lhs, rhs, predicates(obj["when"], w, scope))

    def data(self):
        return dict(
            name=self.name,
            width=self.width,
            signed=self.signed,
            overflow="wrap",
            lhs=self.lhs,
            rhs=self.rhs,
            when=self.when,
        )
