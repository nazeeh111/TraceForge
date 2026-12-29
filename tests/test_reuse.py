"""Regression cases for rule transport and exhaustive versus partial decoders."""

import copy
import gzip
import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from traceforge_rtl.backend import elaborate
from traceforge_rtl.common import Refuse, Tools, read
from traceforge_rtl.pipeline import compare_evidence, optimize
from traceforge_rtl.portable import pack, validate
from traceforge_rtl.search import discover


def fixtures():
    return {
        Path(r["path"]).stem: r["source"].encode()
        for r in json.loads(gzip.decompress(Path("rtl_study/yosys.json.gz").read_bytes()))
    }


class Records(unittest.TestCase):
    def test_edited_summaries_are_rejected(self):
        r = read(Path("proofs/rtl/rtlopt-add_sub/report.json"))
        compare_evidence(r, r, True)
        for field in ("ports", "source_mapped", "device", "after"):
            bad = copy.deepcopy(r)
            bad[field] = None
            with self.assertRaises(Refuse):
                compare_evidence(bad, r, True)
        for field in ("result_mapped", "readback", "status"):
            bad = copy.deepcopy(r)
            bad["attempts"][0][field] = None
            with self.assertRaises(Refuse):
                compare_evidence(bad, r, True)


@unittest.skipUnless(
    all(shutil.which(k) for k in ("yosys", "z3", "cvc5", "yices-sat")), "formal tools"
)
class Transport(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.t = Tools(self.root)

    def derive(self, raw):
        g = elaborate(self.t, raw, "v", None)
        return pack(g, discover(g, self.t, [])[0], raw)

    def test_one_rule_two_disjoint_sites(self):
        packet = self.derive(Path("examples/rtl/rtl-opt/add_sub.v").read_bytes())
        self.assertEqual(len(packet["rules"]), 1)
        self.assertNotIn("control", json.dumps(packet))
        raw = fixtures()["opt_share_cat"]
        r = optimize(raw, self.root / "new", inspect=True, tries=1, library=packet)
        row = r["attempts"][0]
        self.assertEqual(row["status"], "proved only")
        self.assertEqual(len(row["plans"]), 2)
        self.assertEqual(len(row["sites"]), 4)
        self.assertEqual((self.root / "new" / "result.v").read_bytes(), raw)
        self.assertFalse((self.root / "new" / "rules.json").exists())

    def test_no_trusted_directives_or_saved_locals(self):
        packet = self.derive(Path("examples/rtl/rtl-opt/add_sub.v").read_bytes())
        for extra in (
            {"sites": ["x"]},
            {"overflow": "saturate"},
            {"check": "accept"},
            {"selectors": ["sure"]},
            {"inputs": [["add", True, False]]},
            {"keep": [2, 0]},
            {"condition": "true"},
        ):
            bad = copy.deepcopy(packet)
            bad["rules"][0].update(extra)
            with self.assertRaises(Refuse):
                validate(bad)
        bad = copy.deepcopy(packet)
        bad["rules"][0]["inputs"][0][1] = 15
        bad["rules"][0]["inputs"].sort()
        valid = validate(bad)
        raw = fixtures()["opt_share_add_sub"]
        report = optimize(raw, self.root / "keep", library=valid, tries=1)
        self.assertEqual(report["decision"], "keep")
        self.assertEqual(report["proposals"], 0)
        self.assertEqual((self.root / "keep" / "result.v").read_bytes(), raw)
        # A bad library must preserve the original too.
        report = optimize(raw, self.root / "refuse", library=dict(packet, extra="tool"))
        self.assertEqual(report["decision"], "keep")
        self.assertEqual((self.root / "refuse" / "result.v").read_bytes(), raw)

    def test_rebind_swapped_operand_and_different_residue(self):
        packet = self.derive(Path("examples/rtl/residue.sv").read_bytes())
        raw = b"""module another(input signed [7:0] a,input signed [5:0] b,
              input ready, output [13:0] out,output trace);
          wire signed [13:0] p=a*b;
          assign out=(ready && b==-3)?p:0;
          assign trace=p[0];
          endmodule"""
        r = optimize(raw, self.root / "rebinding", inspect=True, tries=1, library=packet)
        self.assertEqual(r["attempts"][0]["status"], "proved only")
        plan = r["attempts"][0]["plans"][0]
        self.assertEqual((plan["operand"], plan["keep"]), (1, [1]))
        self.assertEqual(plan["values"], [16381])

    def test_no_silent_x_assumption(self):
        cases = fixtures()
        g = elaborate(self.t, cases["opt_share_cat_multiuser"], "v", None)
        self.assertEqual(len(g.unknown_defaults), 1)
        with self.assertRaisesRegex(Refuse, "reachable unknown default"):
            elaborate(self.t, cases["opt_share_extend"], "v", None)
        for z in (b"1'bx", b"1'bz"):
            raw = b"module unknown(input a, output o);assign o=a?~a:" + z + b";endmodule"
            with self.assertRaises(Refuse):
                elaborate(self.t, raw, "v", None)

    def test_residual_alias_cannot_escape(self):
        raw = b"""module twice(input [4:0] a,b,input c,output [4:0] y,output debug);
             wire [4:0] u=a+b; wire [4:0] v=a-b;
             assign y = c ? u : v;
             assign debug = u[4] & v[4];
             endmodule"""
        g = elaborate(self.t, raw, "v", None)
        self.assertFalse(discover(g, self.t, []))
