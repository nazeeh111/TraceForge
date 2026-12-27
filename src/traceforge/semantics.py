"""Concrete modular semantics. Also used to independently check returned witnesses."""


def evaluate(t, env, w, signed):
    mask = (1 << w) - 1

    def decode(n):
        return n - (1 << w) if n >> (w - 1) else n

    def val(n):
        if isinstance(n, int):
            return n
        if isinstance(n, str):
            return env[n]
        op = n[0]
        x = val(n[1])
        if op == "neg":
            return -x & mask
        if op == "not":
            return ~x & mask
        y = val(n[2])
        if op == "add":
            return (x + y) & mask
        if op == "sub":
            return (x - y) & mask
        if op == "mul":
            return x * y & mask
        if op == "and":
            return x & y
        if op == "or":
            return x | y
        if op == "xor":
            return x ^ y
        if op == "shl":
            return (x << y) & mask
        if op == "shr":
            return x >> y
        if op == "sar":
            return decode(x) >> y & mask
        if signed:
            x, y = decode(x), decode(y)
        if op == "lt":
            return x < y
        if op == "le":
            return x <= y
        if op == "eq":
            return x == y
        if op == "ne":
            return x != y
        if op == "iflt":
            return val(n[3] if x < y else n[4])
        if op == "ifeq":
            return val(n[3] if x == y else n[4])
        raise ValueError(op)

    return val(t)
