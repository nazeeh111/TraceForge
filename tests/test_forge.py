import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

from traceforge.compiler import library, pick
from traceforge.forge import forge
from traceforge.frontend import load_input
from traceforge.ir import Invalid, Rule, loads

D, RAW = load_input(Path("examples/merge.v").read_bytes(), "v")
P = loads(Path("examples/proposals.json").read_bytes())


class Forge(unittest.TestCase):
    def test_assumptions_never_taken_from_model(self):
        with patch("traceforge.forge.prove_rule", side_effect=AssertionError):
            rules, history = forge(D, RAW, [{**P[1], "when": [["eq", "a", 0]]}])
            self.assertFalse(rules)
            self.assertIn("unexpected", history[0]["reason"])
        for bad in ("64s", "1u", "8", "signed", "1.5u"):
            with self.assertRaises(Invalid):
                forge(D, RAW, P, [bad])

    def test_guarded_wrong_orientation(self):
        # x must be contained in y, and the OR output can then become y.
        src = b"module part(input [7:0] a, input [7:0] b, output [7:0] y); assign y = a | (a & b); endmodule"
        d, _ = load_input(src, "v")
        r = Rule("or_subset", 8, False, ("or", "x", "y"), "y", (("eq", ("and", "x", "y"), "x"),))
        with patch("traceforge.compiler.Query.ask", return_value={"result": "unsat"}):
            p = pick(d, [r])
        self.assertEqual(p.replacement, "a")

    @unittest.skipUnless(shutil.which("z3") and shutil.which("yosys"), "requires Yosys and Z3")
    def test_width_checks(self):
        rules, history = forge(D, RAW, P, ["8u", "16s"])
        self.assertEqual([r.name for r in library(rules)], ["combine_u8", "combine_s16"])
        self.assertIn("inputs", history[0]["checks"][0]["local"]["counterexample"])
        for check in history[1]["checks"]:
            self.assertEqual(check["rtl"]["status"], "proved")
