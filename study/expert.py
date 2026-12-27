"""Fixed engineering baseline including strength reduction, absorption and guarded carry removal."""

from traceforge.ir import Rule

from .grammar import GUARDS


def experts():
    x, y = "x", "y"
    union = ("or", x, y)
    both = ("and", x, y)
    parity = ("xor", x, y)
    total = ("add", x, y)
    terms = [
        ("cancel", ("sub", total, y), x),
        ("undo", ("add", ("sub", x, y), y), x),
        ("cancelxor", ("xor", parity, y), x),
        ("double", ("add", x, x), ("shl", x, 1)),
        ("invert", ("not", ("not", x)), x),
        ("invertneg", ("add", ("not", x), 1), ("neg", x)),
        ("minussign", ("add", ("neg", x), y), ("sub", y, x)),
        ("subneg", ("sub", x, ("neg", y)), total),
        ("union", ("add", union, both), total),
        ("fulladder", ("add", parity, ("shl", both, 1)), total),
        ("removeand", ("sub", total, both), union),
        ("removeor", ("sub", total, union), both),
        ("removexor", ("sub", union, parity), both),
        ("borrow", ("sub", x, both), ("and", x, ("not", y))),
        ("difference", ("sub", union, x), ("and", y, ("not", x))),
        ("absorband", ("and", x, union), x),
        ("absorbor", ("or", x, both), x),
        ("disjoint", total, union, "disjoint"),
        ("subset", ("sub", x, y), parity, "contained"),
    ]
    for k in (1, 2, 3, 4):
        terms.extend(
            [
                (f"times{k}", ("mul", x, 1 << k), ("shl", x, k)),
                (f"plus{k}", ("add", ("mul", x, (1 << k) - 1), x), ("shl", x, k)),
                (f"minus{k}", ("sub", ("mul", x, (1 << k) + 1), x), ("shl", x, k)),
            ]
        )
    for name, lhs, rhs, *domain in terms:
        yield Rule("expert_" + name, 5, False, lhs, rhs, GUARDS[domain[0] if domain else "free"])
