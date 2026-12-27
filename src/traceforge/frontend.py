"""A closed subset of ANSI Verilog. Reject implicit sizing and mixed signedness."""

import re

from .ir import Design, Invalid, loads, name, require
from .rtl import verilog

TOKEN = re.compile(
    r"\s+|//[^\n]*|/\*.*?\*/|\\[A-Za-z][A-Za-z_0-9]*(?=\s)|"
    r"(?:[0-9]+'s?[hdb][0-9a-fA-F]+)|[0-9]+|[A-Za-z][A-Za-z_0-9]*|"
    r"\$(?:signed|unsigned)|>>>|>>|<<|==|[()\[\],;:~*+<^|&?=-]",
    re.DOTALL,
)
PREC = {"|": 1, "^": 2, "&": 3, "==": 4, "<": 5, "<<": 6, ">>": 6, ">>>": 6, "+": 7, "-": 7, "*": 8}
OPS = {
    "|": "or",
    "^": "xor",
    "&": "and",
    "==": "eq",
    "<": "lt",
    "<<": "shl",
    ">>": "shr",
    ">>>": "sar",
    "+": "add",
    "-": "sub",
    "*": "mul",
}


def lex(text):
    require(len(text) <= 262144, "source too large")
    i = 0
    while i < len(text):
        m = TOKEN.match(text, i)
        require(m is not None, f"unsupported token at {i}")
        s = m[0]
        i = m.end()
        if s.startswith("/"):
            require(
                re.search(
                    r"translate|synthesis|synopsys|pragma|full_case|parallel_case|[$\x60]", s, re.I
                )
                is None,
                "directive in comment",
            )
        elif not s.isspace():
            yield s


class Reader:
    def __init__(self, text):
        self.tokens = list(lex(text))
        self.i = 0
        self.type = None

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def take(self, want=None):
        s = self.peek()
        require(s is not None and (want is None or s == want), f"expected {want or 'token'}")
        self.i += 1
        return s

    def accept(self, s):
        if self.peek() == s:
            self.take()
            return True
        return False

    def identifier(self):
        return name(self.take().removeprefix("\\"))

    def module(self):
        self.take("module")
        module = self.identifier()
        self.take("(")
        ins = []
        outs = []
        while True:
            direction = self.take()
            require(direction in ("input", "output"), "direction required on every port")
            self.accept("wire")
            signed = self.accept("signed")
            self.take("[")
            w = int(self.take()) + 1
            self.take(":")
            self.take("0")
            self.take("]")
            require(
                2 <= w <= 32 and self.type in (None, (w, signed)), "mixed or unsupported port types"
            )
            self.type = (w, signed)
            p = self.identifier()
            require(p not in ins + outs, "duplicate port")
            if direction == "input":
                require(not outs, "inputs must precede outputs")
                ins.append(p)
            else:
                outs.append(p)
            if not self.accept(","):
                break
        self.take(")")
        self.take(";")
        body = {}
        while self.accept("assign"):
            k = self.identifier()
            require(k in outs and k not in body, "unknown output or multiple drivers")
            self.take("=")
            body[k] = self.expr()
            self.take(";")
        self.take("endmodule")
        require(
            self.peek() is None and body.keys() == set(outs), "trailing text or undriven output"
        )
        return Design.read(
            dict(
                name=module,
                width=w,
                signed=signed,
                overflow="wrap",
                inputs=ins,
                outputs={k: body[k] for k in outs},
                legal=[],
            )
        )

    def expr(self, minimum=0):
        w, signed = self.type
        sym = self.peek()
        if self.accept("("):
            x = self.expr()
            self.take(")")
        elif sym in {"~", "-"}:
            x = ("not" if self.take() == "~" else "neg", self.expr(9))
        elif sym in ("$signed", "$unsigned"):
            # Only the fixed re-cast around a lowered logical/arithmetic shift.
            self.take("$signed" if signed else "$unsigned")
            self.take("(")
            mode = self.take()
            require(mode in ("$signed", "$unsigned"), "unexpected cast")
            self.take("(")
            v = self.expr()
            self.take(")")
            self.take(">>>" if mode == "$signed" else ">>")
            amount = int(self.take())
            self.take(")")
            x = ("sar" if mode == "$signed" else "shr", v, amount)
        elif sym and sym[0].isdigit():
            m = re.fullmatch(r"(\d+)'(s?)([hdb])([0-9a-fA-F]+)", self.take())
            require(
                m and int(m[1]) == w and bool(m[2]) == signed, "explicit same-type literal required"
            )
            x = int(m[4], {"h": 16, "d": 10, "b": 2}[m[3]])
        else:
            x = self.identifier()
        while (op := self.peek()) in PREC and PREC[op] >= minimum:
            self.take()
            if op in ("<<", ">>", ">>>"):
                require(op != ">>>" or signed, "unsigned arithmetic shift unsupported")
                if self.peek() and self.peek().isdigit():
                    y = int(self.take())
                else:
                    y = self.expr(9)
                    require(type(y) is int, "literal shift count required")
                require(
                    self.peek() not in PREC or PREC[self.peek()] <= PREC[op],
                    "parenthesize shift count",
                )
            else:
                y = self.expr(PREC[op] + 1)
            x = (OPS[op], x, y)
        if minimum == 0 and self.accept("?"):
            require(isinstance(x, tuple) and x[0] in ("lt", "eq"), "conditional needs a comparison")
            a = self.expr()
            self.take(":")
            b = self.expr()
            x = ("if" + x[0], x[1], x[2], a, b)
        return x


def load_input(raw, fmt):
    if fmt == "json":
        d = Design.read(loads(raw))
        return d, verilog(d)
    if fmt == "v":
        text = raw.decode("ascii")
        return Reader(text).module(), text
    raise Invalid("expected .v or .json")
