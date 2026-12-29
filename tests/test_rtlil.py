"""Exercise real RTL, failure recovery, adversarial claims and a mapped mutation."""

import shutil
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from traceforge_rtl.backend import elaborate, emit, whole
from traceforge_rtl.certify import certify
from traceforge_rtl.cli import main
from traceforge_rtl.common import Refuse, Tools, digest, read
from traceforge_rtl.explain import describe, illustrations
from traceforge_rtl.graph import Graph
from traceforge_rtl.guards import controls
from traceforge_rtl.mapped import verify_map
from traceforge_rtl.physical import PADS, constraints, improvement
from traceforge_rtl.pipeline import optimize, replay, valid_budget
from traceforge_rtl.readback import audit_registers, readback
from traceforge_rtl.recode import field, regress
from traceforge_rtl.search import discover, learned_add

RTL = Path("examples/rtl")
READY = all(shutil.which(k) for k in ("yosys", "z3", "cvc5", "yices-sat"))


class Contracts(unittest.TestCase):
    def test_pinned_learned_rule(self):
        rule = read(Path("src/traceforge_rtl/learned.json"))
        self.assertEqual(rule["name"], learned_add())
        self.assertIn(rule, read(Path("rules/success-11.json")))

    def test_regression_signed_and_wrapping(self):
        for k, sign, m, c in [(4, False, 17, 0), (3, True, -7, 8), (3, False, 9, 16)]:
            values = [(m * field(i, 0, k, sign) + c) % 256 for i in range(1 << k)]
            fit = regress(values, 8, 0, k, sign)
            self.assertIsNotNone(fit)
            self.assertTrue(
                all((fit[0] * field(v, 0, k, sign) + fit[1] - v) % 256 == 0 for v in values)
            )
        self.assertIsNone(regress([3, 19, 22], 8, 0, 4, False))

    def test_pair_gate_fails_closed(self):
        a = dict(seed=19, mhz=50, meets=True, cells=40, used={"LC": 40, "RAM": 0})
        b = dict(a, cells=26, used={"LC": 26, "RAM": 0})
        self.assertEqual(improvement([a], [b]), 35)
        for bad in [
            dict(b, meets=False),
            dict(b, cells=40),
            dict(b, seed=7),
            dict(b, mhz=25),
            dict(b, used={"LC": 26, "RAM": 1}),
        ]:
            with self.assertRaises(Refuse):
                improvement([a, a], [b, bad])
        with self.assertRaises(Refuse):
            improvement([dict(a, meets=False)], [b])
        for seeds in ([], [19, 19], [-1], [True]):
            with self.assertRaises(Refuse):
                valid_budget(50, seeds, 1, 90)
        self.assertEqual(len(set(PADS)), 205)
        self.assertNotIn("J3", PADS)

    def test_replay_refuses_partial_job(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            (root / "report.json").write_text('{"schema":"traceforge-rtl/2","state":"running"}')
            with self.assertRaises(Refuse):
                replay(root)


@unittest.skipUnless(READY, "requires the formal toolchain")
class Proofs(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tools = Tools(self.root)

    def graph(self, name):
        return elaborate(self.tools, (RTL / (name + ".sv")).read_bytes(), "v", None)

    def test_signed_residue_and_exact_ports(self):
        g = self.graph("residue")
        self.assertEqual(
            (g.ports[0]["signed"], g.ports[0]["offset"], g.ports[0]["upto"]), (True, 1, True)
        )
        choices = discover(g, self.tools, [])
        selected = choices[0][0]
        self.assertEqual((selected["values"], selected["keep"]), ([2**14 - 3], [3]))
        edited, _, claims = certify(g, choices[0], self.tools)
        self.assertTrue(any("residual boundary" in q["claim"] for q in claims))
        emit(self.tools, edited)
        whole(self.tools, g, "v")
        for change in [dict(keep=[0]), dict(keep=[4]), dict(values=[0])]:
            with self.assertRaises(Refuse):
                certify(g, [dict(selected, **change)], self.tools)
        # Bitwise equality does not authorize dropping signedness.
        result = self.root / "result.v"
        # Yosys emits *two* declarations for each port. Changing only the
        # input line leaves the signed wire declaration in effect.
        original = result.read_text()
        self.assertEqual(original.count("signed [1:6] gain"), 2)
        result.write_text(original.replace("signed [1:6] gain", "[1:6] gain"))
        self.tools.yosys("read_verilog -sv result.v; proc; write_json mutated.json")
        self.assertFalse(
            read(self.root / "mutated.json")["modules"][g.top]["ports"]["gain"].get("signed")
        )
        with self.assertRaises(Refuse):
            whole(self.tools, g, "v")

    def test_recovered_guard_and_flag_witness(self):
        g = self.graph("live_flag")
        choices = discover(g, self.tools, [])
        self.assertEqual(choices, [])
        ex = illustrations(g, self.tools, choices, [])[0]
        a = ex["inputs"]
        self.assertEqual(ex["mismatches"]["overflow"]["original"], (a["x"] * a["gain"]) >> 11)
        self.assertNotEqual(a["x"] * a["gain"] >> 11, a["x"] * 4 >> 11)
        with self.assertRaises(Refuse):
            certify(g, [ex["shortcut"]], self.tools)

    def test_learned_site_and_ablation(self):
        g = self.graph("packet_merge")
        plan = discover(g, self.tools, [])[0]
        self.assertEqual(plan[0]["origin"], learned_add())
        self.assertEqual(plan[0]["keep"], [2])
        self.assertFalse(discover(g, self.tools, [], learned=False))
        certify(g, plan, self.tools)
        with self.assertRaises(Refuse):
            certify(g, [dict(plan[0], keep=[0])], self.tools)
        self.assertEqual(len(constraints(g).splitlines()), 1 + sum(p["width"] for p in g.ports))

    def test_cli_ablation_is_honored(self):
        job = self.root / "ablation"
        code = main(
            [
                "rtl",
                str(RTL / "packet_merge.sv"),
                "--no-learned",
                "--inspect",
                "--quiet",
                "--out",
                str(job),
            ]
        )
        r = read(job / "report.json")
        self.assertEqual(code, 0)
        self.assertFalse(r["learned"])
        self.assertEqual(r["proposals"], 0)

    def test_unrelated_guards_shared_fanout(self):
        g = self.graph("dispatch")
        group = g.sites()
        self.assertEqual(len(controls(g, group)), 2)
        choices = discover(g, self.tools, [])
        plan = choices[0][0]
        self.assertEqual(plan["rule"], "share-sum")
        self.assertEqual(sorted(plan["keep"]), [0, 2])
        edited, _, _ = certify(g, [plan], self.tools)
        emit(self.tools, edited)
        whole(self.tools, g, "v")
        for fake in [[("1",), ("1",)], [("0",), ("1",)], [("b", g.y(group[0])[0]), ("1",)]]:
            with self.assertRaises((Refuse, ValueError)):
                certify(g, [dict(plan, selectors=fake)], self.tools)

    def test_control_text_keeps_operator_semantics(self):
        for op in ("!", "~"):
            raw = f"""module d(input [3:0] a,b, input [4:0] x,y, output [4:0] r);
                        assign r=({op}a==b) ? x+y : x-y; endmodule""".encode()
            g = elaborate(self.tools, raw, "v", None)
            plan = discover(g, self.tools, [], learned=False)[0]
            gates = describe(g, plan)
            self.assertTrue(all(op + "(a)" in site["guard"] for site in gates))

    def test_signed_controls_are_not_rendered_as_unsigned(self):
        for test, literal in [
            ("$signed(a) < -4'sd2", "4'sb1110"),
            ("$signed(a) < 4'sd1", "4'sb0001"),
        ]:
            raw = f"""module d(input [3:0] a, input [4:0] x,y, output [4:0] r);
                assign r=({test}) ? x+y : x-y; endmodule""".encode()
            g = elaborate(self.tools, raw, "v", None)
            plan = discover(g, self.tools, [], learned=False)[0]
            gate = next(site["guard"] for site in describe(g, plan) if site["operation"] == "$add")
            self.assertIn("$signed(a)", gate)
            self.assertIn(literal, gate)

    def test_dead_state_is_still_out_of_scope(self):
        for logic in (
            "reg [7:0] hidden; always @(posedge c) hidden <= a;",
            "reg [7:0] mem[0:7]; always @(posedge c) mem[a[2:0]] <= a;",
        ):
            raw = f"module d(input [7:0] a,b,input c,output [7:0] o);assign o=c?a+b:a-b; {logic} endmodule"
            with self.assertRaises(Refuse):
                elaborate(self.tools, raw.encode(), "v", None)

    def test_free_inputs_and_nonvacuity(self):
        raw = b"""module off(input [3:0] a,b, input en, output [3:0] y);
            wire p = (a == b) && (a != b);
            assign y = en && p ? a+b : b; endmodule"""
        g = elaborate(self.tools, raw, "v", None)
        self.assertEqual(discover(g, self.tools, []), [])
        with self.assertRaisesRegex(Refuse, "reachable and observable"):
            certify(g, [dict(rule="disjoint-add", sites=g.sites(), keep=[0])], self.tools)

    def test_hierarchy_and_parameters_inside_top(self):
        raw = b"""module leaf #(parameter N=3)(input [N-1:0] a,b, output [N-1:0] z);
        assign z=a+b; endmodule
        module word(input [4:0] x,y,input ok,output [4:0] z, output tag);
        wire [4:0] total;
        leaf #(.N(5)) child (.a(x),.b(y),.z(total));
        assign z=ok && !(x&y) ? total : y; assign tag=total[0];
        endmodule"""
        g = elaborate(self.tools, raw, "v", None)
        self.assertEqual(g.top, "word")
        plan = discover(g, self.tools, [])[0]
        edited, _, _ = certify(g, plan, self.tools)
        emit(self.tools, edited)
        whole(self.tools, g, "v")

    def test_affine_recovery(self):
        g = self.graph("interleaved")
        p = discover(g, self.tools, [])[0][0]
        self.assertEqual(
            (p["rule"], p["keep"], p["encoding"]), ("affine-product", [2], [0, 4, False, 17, 0])
        )

    def test_refuse_state_unknowns_and_ambiguous_top(self):
        inputs = [
            b"module d(input a,clk,output reg q); always @(posedge clk) q<=a; endmodule",
            b"module d(input a,output w);assign w = a ? 1'bx : a; endmodule",
            b"module d(input a,output w);assign w = ~a; endmodule module t; endmodule",
            b"module d(input a, inout w);assign w=~a; endmodule",
            b"module d(input a,output w); (* keep *) wire n=~a;assign w=n; endmodule",
            b"module d #(parameter P=0)(input a,output w);assign w=a^P; endmodule",
            b'`include "file.v"\n',
        ]
        for i, raw in enumerate(inputs):
            job = self.root / str(i)
            r = optimize(raw, job)
            self.assertEqual(r["decision"], "keep")
            self.assertEqual((job / "result.v").read_bytes(), raw)
            with self.assertRaises(FileExistsError):
                optimize(b"another", job)
            self.assertEqual((job / "result.v").read_bytes(), raw)

    def test_invalid_graph_and_invalid_register(self):
        g = self.graph("packet_merge")
        for value in ("x", -24, True):
            design = deepcopy(g.design)
            design["modules"][g.top]["ports"]["east"]["bits"][0] = value
            with self.assertRaises(Refuse):
                Graph(design, g.top)
        reg = {"type": "$dff", "connections": {"CLK": [5]}, "parameters": {"CLK_POLARITY": "0"}}
        with self.assertRaises(Refuse):
            audit_registers(
                {"ports": {"tfclk": {"direction": "input", "bits": [5]}}, "cells": {"q": reg}}
            )

    def test_recovered_registers_belong_in_the_harness(self):
        from traceforge_rtl.physical import harness

        raw = b"module inv(input i,output o);assign o=~i;endmodule"
        g = elaborate(self.tools, raw, "v", None)
        (self.root / "clocked.v").write_text(harness(g))
        (self.root / "result-19.asc").write_bytes(b"test")
        capture = """module routed(input tfclk,p0,output reg p1);
          reg d;always @(posedge tfclk) begin d<=p0;p1<=~d;end endmodule"""
        # Stub only the extraction. Exercise the actual sequential miter, clock
        # validation and independent CNF check against a known register pair.
        invoke = self.tools.call
        self.tools.call = lambda argv, **kw: (
            capture if argv[0] == "icebox_vlog" else invoke(argv, **kw)
        )
        info = readback(self.tools, "v", 19, digest(b"test"))
        self.assertEqual(info["register_cells"], 2)
        capture = capture.replace("~d", "d")
        with self.assertRaises(Refuse):
            readback(self.tools, "v", 19, digest(b"test"))

    def test_actual_mapped_mutation(self):
        g = elaborate(self.tools, b"module inv(input i,output o);assign o=~i;endmodule", "v", None)

        def dff(d, q):
            return dict(type="SB_DFF", parameters={}, connections={"D": [d], "C": [2], "Q": [q]})

        net = dict(
            ports=dict(
                tfclk=dict(direction="input", bits=[2]),
                p0=dict(direction="input", bits=[3]),
                p1=dict(direction="output", bits=[4]),
            ),
            cells=dict(
                launch=dff(3, 5),
                capture=dff(6, 4),
                lut=dict(
                    type="SB_LUT4",
                    parameters=dict(LUT_INIT="01" * 8),
                    connections=dict(I0=[5], I1=["0"], I2=["0"], I3=["0"], O=[6]),
                ),
            ),
        )
        verify_map(self.tools, g, net, "mapped")
        wrong = deepcopy(net)
        wrong["cells"]["lut"]["parameters"]["LUT_INIT"] = "10" * 8
        with self.assertRaises(Refuse):
            verify_map(self.tools, g, wrong, "mapped")
        net["cells"]["launch"]["connections"]["C"] = [3]
        with self.assertRaises(Refuse):
            verify_map(self.tools, g, net, "mapped")
