import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from integration.semantic import (
    elaborate,
    final_proof,
    install,
    interface,
    link,
    optimize,
    parse_samples,
    screen,
)
from traceforge.compiler import library
from traceforge.ir import Invalid, loads


class Netlist(unittest.TestCase):
    def test_yosys_decimal(self):
        s = "Eval result: \\diff = 2.\nEval result: \\diff = 32'" + "1" * 32 + "."
        self.assertEqual(parse_samples(s, "diff", 32, 2), [2, 2**32 - 1])
        for raw in ("8'0000000x", "8'001", "256", "1'1", "-1"):
            with self.assertRaises(Invalid):
                parse_samples("Eval result: \\diff = " + raw + ".", "diff", 8, 1)

    def test_reject_sequential(self):
        src = b"module test(input a, output reg b); always @(posedge a) b<=a; endmodule"
        out, rec = optimize(src, "test", [])
        self.assertEqual(out, src)
        self.assertEqual(rec["decision"], "keep")

    @unittest.skipUnless(all(shutil.which(t) for t in ("yosys", "z3", "yices-sat")), "formal tools")
    def test_auxiliary_output_proved(self):
        top = "sub_8bit"
        src = Path("examples/native/sub_8bit.v").read_bytes()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph, inputs, out, w = elaborate(root, top, src)
            ports = interface(graph["modules"][top])
            rules = library(loads(Path("rules/witness-71.json").read_bytes()))
            h = screen(root, top, inputs, out, w, rules)
            self.assertEqual(link(root, top, out, h)["matching"], "proved")
            gate = install(root, top, graph, out, h)
            self.assertEqual(final_proof(root, top, ports)["yices"], "unsat")
            self.assertIn(b"assign overflow = ", gate)
            (root / "result.v").write_bytes(
                gate.replace(b"assign overflow = ", b"assign overflow = 1'b0 & ")
            )
            with self.assertRaises(Invalid):
                final_proof(root, top, ports)
