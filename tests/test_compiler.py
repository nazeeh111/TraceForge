import os
import shutil
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from traceforge.cli import main
from traceforge.compiler import choose, library, optimize, proposals, verify_step
from traceforge.frontend import Reader, load_input
from traceforge.ir import Design, Invalid, Rule, loads
from traceforge.proof import applicable, prove_rule, whole
from traceforge.rtl import check_rtl, verilog
from traceforge.semantics import evaluate

D, RAW = load_input(Path("examples/merge.v").read_bytes(), "v")
R = library(loads(Path("examples/manual.json").read_bytes()))[0]
G = library(loads(Path("examples/guarded.json").read_bytes()))[0]
Q, _ = load_input(Path("examples/disjoint.json").read_bytes(), "json")
have_tools = all(shutil.which(x) for x in ("z3", "yosys"))


class Syntax(unittest.TestCase):
    def test_roundtrip(self):
        for signed in (False, True):
            for term in (
                ("shl", "a", 2),
                ("sar", "a", 7),
                ("shr", "b", 3),
                ("iflt", "a", 128, ("neg", "b"), "a"),
                ("ifeq", "a", 3, ("not", "b"), "a"),
            ):
                d = replace(D, outputs=(("y", term),), signed=signed)
                self.assertEqual(Reader(verilog(d)).module(), d)

    def test_closed_language(self):
        for s in (
            RAW + "module foo; endmodule",
            RAW.replace("[7:0] a", "[4:0] a"),
            RAW.replace("a | b", "1 | b"),
            RAW.replace("a | b", "a >> b"),
            RAW.replace("assign", "always"),
            RAW.replace("y =", "z ="),
            RAW.replace("assign", "// synopsys translate_off\nassign"),
            '\x60include "x"\n' + RAW,
        ):
            with self.subTest(s=s), self.assertRaises(ValueError):
                Reader(s).module()

    def test_bad_proposals(self):
        for bad in (
            {"width": True},
            {"signed": 1},
            {"width": 0},
            {"overflow": "saturate"},
            {"lhs": "x"},
            {"rhs": "z"},
            {"rhs": ["shl", "x", 8]},
            {"rhs": ["eq", "x", "x"]},
            {"rhs": True},
            {"rhs": -2},
            {"rhs": R.lhs},
            {"when": [["lt", "unbound", 0]]},
            {"smt": "(check-sat)"},
        ):
            with self.subTest(bad=bad), self.assertRaises(Invalid):
                Rule.read({**R.data(), **bad})
        for k in ("duplicate", "extra"):
            with self.assertRaises(Invalid):
                loads('{"' + k + '":0,"' + k + '":1}')

    def test_enforce_contract(self):
        for changes in ({"inputs": ["a", "a"]}, {"outputs": {"a": 3}}, {"inputs": ["a", "tf_o_1"]}):
            with self.assertRaises(Invalid):
                Design.read({**D.data(), **changes})
        for changes in (
            {"legal": (("lt", "a", "b"),)},
            {"signed": True},
            {"width": 7},
            {"inputs": ("b", "a")},
            {"name": "changed"},
        ):
            with self.assertRaisesRegex(Invalid, "interface"):
                whole(D, replace(D, **changes))

    def test_matching(self):
        self.assertTrue(proposals(D, [R]))
        self.assertFalse(proposals(D, [replace(R, width=7)]))
        self.assertFalse(proposals(D, [replace(R, signed=True)]))
        d = D.change("y", (1, 1), "b")
        self.assertFalse(proposals(d, [R]))
        p = proposals(D, [R])[0]
        with self.assertRaisesRegex(Invalid, "unmatched"):
            verify_step(D, replace(p, replacement="b"))

    def test_sign_and_wrap(self):
        self.assertEqual(evaluate(("add", 255, 1), {}, 8, False), 0)
        self.assertEqual(evaluate(("neg", 128), {}, 8, True), 128)
        self.assertEqual(evaluate(("sar", 128, 3), {}, 8, False), 240)
        self.assertEqual(evaluate(("shr", 128, 3), {}, 8, True), 16)
        self.assertFalse(evaluate(("lt", 128, 0), {}, 8, False))
        self.assertTrue(evaluate(("lt", 128, 0), {}, 8, True))

    def test_physical_gate(self):
        a = {"meets": True, "mhz": 50, "fmax_mhz": 75, "cells": 50, "seed": 19}
        b = {**a, "cells": 45}
        self.assertAlmostEqual(choose(a, b), 10)
        for bad in (
            {"cells": 50},
            {"cells": 60},
            {"cells": 0},
            {"seed": 2},
            {"mhz": 60},
            {"meets": False},
            {"fmax_mhz": 49},
            {"fmax_mhz": float("nan")},
        ):
            with self.assertRaises(Invalid):
                choose(a, {**b, **bad})

    def test_fail_closed(self):
        with patch("traceforge.proof.run", return_value="unknown"):
            d, raw, report = optimize(D, [R], RAW)
            self.assertEqual((d, raw, report["decision"]), (D, RAW, "keep"))
        with patch.dict(os.environ, {"PATH": ""}):
            self.assertEqual(optimize(D, [R], RAW)[1], RAW)

    def test_unsupported_unchanged(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "test.v"
            raw = b"module nope;\r\nwire x;\r\nendmodule\r\n"
            p.write_bytes(raw)
            q = Path(tmp) / "out"
            argv = ["optimize", str(p), "--rules", "examples/manual.json", "--out", str(q)]
            self.assertEqual(main(argv), 2)
            self.assertEqual(main(argv), 1)
            self.assertEqual((q / "result.v").read_bytes(), raw)
            self.assertEqual(p.read_bytes(), raw)


@unittest.skipUnless(have_tools, "Z3 and Yosys required")
class RealProof(unittest.TestCase):
    def test_vacuity(self):
        with self.assertRaisesRegex(Invalid, "vacuous"):
            prove_rule(replace(G, when=(("ne", "x", "x"),)))
        with self.assertRaisesRegex(Invalid, "singleton"):
            prove_rule(replace(G, when=(("eq", "x", 0), ("eq", "y", 0))))
        with self.assertRaisesRegex(Invalid, "empty"):
            applicable(replace(Q, legal=(("lt", "a", "a"),)), G, {"x": "a", "y": "b"})

    def test_guard(self):
        self.assertEqual(prove_rule(G)["counterexample"]["result"], "unsat")
        applicable(Q, G, {"x": "a", "y": "b"})
        with self.assertRaisesRegex(Invalid, "guard not implied"):
            applicable(replace(Q, legal=()), G, {"x": "a", "y": "b"})
        # Substitution matters even with the original contract.
        with self.assertRaisesRegex(Invalid, "guard not implied"):
            applicable(Q, G, {"x": "a", "y": "a"})
        new, _ = verify_step(Q, proposals(Q, [G])[0])
        self.assertEqual(new.legal, Q.legal)
        with self.assertRaises(Invalid):
            check_rtl(replace(Q, legal=()), verilog(Q), verilog(new))

    def test_witness(self):
        e = prove_rule(replace(G, when=()))["counterexample"]
        self.assertEqual(e["result"], "sat")
        self.assertNotEqual(e["differing_bits"], 0)
        x, y = e["inputs"]["x"], e["inputs"]["y"]
        self.assertEqual(e["expected"], (x + y) & 255)
        self.assertEqual(e["actual"], x | y)

    def test_yosys_full_outputs(self):
        d = replace(D, outputs=(*D.outputs, ("other", "a")))
        new = d.change("y", (), ("add", "a", "b"))
        whole(d, new)
        check_rtl(d, verilog(d), verilog(new))
        bad = new.change("other", (), "b")
        with self.assertRaises(Invalid):
            whole(d, bad)
        with self.assertRaises(Invalid):
            check_rtl(d, verilog(d), verilog(bad))
        with self.assertRaises(Invalid):
            check_rtl(d, verilog(d), verilog(replace(new, signed=True)))

    def test_recheck_on_accept(self):
        changed, proof = verify_step(D, proposals(D, [R])[0], RAW)
        self.assertEqual(proof["rtl"]["status"], "proved")
        self.assertEqual(changed.interface(), D.interface())
        with patch("traceforge.compiler.route", side_effect=OSError("backend unavailable")):
            self.assertEqual(optimize(D, [R], RAW)[:2], (D, RAW))
