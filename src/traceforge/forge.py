"""Compile model RHS expressions against an independently supplied original design."""

from __future__ import annotations

import re
import subprocess

from .ir import Invalid, Rule, name, require
from .proof import prove_rule, whole
from .rtl import check_rtl, verilog


def word(s):
    m = re.fullmatch(r"([0-9]+)(s|u)", s)
    require(m is not None and 2 <= int(m[1]) <= 32, "type must be 2u through 32s")
    return int(m[1]), m[2] == "s"


def forge(design, source, proposals, also=()):
    """Proposals cannot supply a left side, validity predicate, type or proof."""
    require(type(proposals) is list and 1 <= len(proposals) <= 256, "expected 1..256 proposals")
    targets = list(dict.fromkeys([(design.width, design.signed), *map(word, also)]))
    names = set()
    accepted = []
    ledger = []
    for obj in proposals:
        entry = {"proposal": obj, "checks": []}
        ledger.append(entry)
        try:
            require(
                type(obj) is dict and set(obj) == {"name", "output", "rhs"},
                "unexpected proposal fields",
            )
            key = name(obj["output"])
            symbol = name(obj["name"])
            require(symbol not in names, "duplicate proposal name")
            names.add(symbol)
            lhs = dict(design.outputs)[key]
            for w, s in targets:
                rid = symbol + ("_s" if s else "_u") + str(w)
                record = {"name": rid, "decision": "reject"}
                entry["checks"].append(record)
                try:
                    r = Rule.read(
                        dict(
                            name=rid,
                            width=w,
                            signed=s,
                            overflow="wrap",
                            lhs=lhs,
                            rhs=obj["rhs"],
                            when=design.legal,
                        )
                    )
                    proof = prove_rule(r)
                    record["local"] = proof
                    require(proof["counterexample"]["result"] == "unsat", "counterexample")
                    d = type(design).read({**design.data(), "width": w, "signed": s})
                    new = d.change(key, (), r.rhs)
                    record["whole"] = whole(d, new)
                    original = source if (w, s) == targets[0] else verilog(d)
                    record["rtl"] = check_rtl(d, original, verilog(new))
                    record["decision"] = "admit"
                    accepted.append(r.data())
                except (
                    Invalid,
                    ValueError,
                    TypeError,
                    KeyError,
                    IndexError,
                    OSError,
                    RecursionError,
                    subprocess.SubprocessError,
                ) as exc:
                    record["reason"] = str(exc)
                    # A rejected source candidate cannot be resurrected at another width.
                    if (w, s) == targets[0]:
                        break
        except (Invalid, TypeError, KeyError, IndexError) as exc:
            entry["reason"] = str(exc)
    return accepted, ledger
