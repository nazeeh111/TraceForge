"""Tests for the independent readers, including one-bit and one-clock mutations."""

import copy
import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.check_corpus import family, upstream
from scripts.check_mapped import formula, solve
from study.recheck import route_record


class SourceEvidence(unittest.TestCase):
    def test_group_derivatives(self):
        a = ["sub", ["xor", "k", 255], ["or", "k", "j"]]
        b = ["sub", ["not", "b"], ["or", "a", "b"]]
        self.assertEqual(family(a, 8), family(b, 32))
        self.assertNotEqual(family(a, 8), family(["sub", b[1], ["or", "a", "a"]], 32))
        self.assertNotEqual(family(a, 8), family(["sub", b[2], b[1]], 32))
        self.assertEqual(family(["sub", 0, "p"], 8), family(["neg", "x"], 16))

    def test_upstream(self):
        panel = json.loads(Path("data/screen.json").read_bytes())
        row = next(r for r in panel["rows"] if r.get("function") == "add_and_xor")
        text = [
            "define i8 @add_and_xor(i8 %x, i8 %y) {",
            "; CHECK-NEXT: deliberately misleading text here",
            "  %v = xor i8 %x, -1",
            "  %p = and i8 %v, %y",
            "  %z = add i8 %p, %x",
            "  ret i8 %z",
            "}",
        ]
        row["line"] = 1
        upstream(row, text)
        text[3] = text[3].replace("and", "xor")
        with self.assertRaisesRegex(ValueError, "semantics"):
            upstream(row, text)

    def test_broken_route_receipt(self):
        source = next(Path("results/routes").glob("*.json"))
        self.assertIn("result", route_record(source))
        with TemporaryDirectory() as tmp:
            dup = Path(tmp) / source.name
            rec = json.loads(source.read_bytes())
            rec["cost"]["cpu_s"] += 1
            dup.write_text(json.dumps(rec))
            with self.assertRaisesRegex(ValueError, "seal"):
                route_record(dup)


def toy():
    # Two-bit identity. Capture all inputs, then forward the sampled bits after one more edge.
    top = {
        "ports": {
            "tf_clock": {"direction": "input", "bits": [2]},
            "tf_i0": {"direction": "input", "bits": [3, 4]},
            "tf_o0": {"direction": "output", "bits": [8, 9]},
        },
        "cells": [
            ["SB_DFF", {}, {"Q": 5, "C": 2, "D": 3}],
            ["SB_DFF", {}, {"Q": 6, "C": 2, "D": 4}],
            ["SB_LUT4", {"LUT_INIT": "10" * 8}, {"I0": 5, "I1": 6, "I2": "0", "I3": "0", "O": 7}],
            ["SB_DFF", {}, {"Q": 8, "C": 2, "D": 7}],
            ["SB_DFF", {}, {"Q": 9, "C": 2, "D": 6}],
        ],
    }
    return top, {"width": 2, "signed": False, "inputs": ["x"], "outputs": {"out": "x"}}


class NetEvidence(unittest.TestCase):
    def test_ambiguous_or_unsupported(self):
        top, spec = toy()
        for cell in (
            ["SB_RAM40_4K", {}, {}],
            ["SB_DFF", {}, {"Q": 5, "D": 3, "C": 2}],
            ["SB_DFF", {}, {"Q": 10, "D": 3, "C": 4}],
        ):
            with self.subTest(kind=cell[0]), self.assertRaises(ValueError):
                formula({**top, "cells": top["cells"] + [cell]}, spec)
        top["cells"][2][2]["I0"] = 7
        with self.assertRaisesRegex(ValueError, "logic cycle"):
            formula(top, spec)

    @unittest.skipUnless(shutil.which("yices-smt2"), "Yices required")
    def test_faults(self):
        top, spec = toy()
        solve(formula(top, spec), "yices-smt2")
        for k in ("truth", "early", "late", "output"):
            bad = copy.deepcopy(top)
            if k == "truth":
                bad["cells"][2][1]["LUT_INIT"] = "10" * 7 + "11"
            elif k == "early":
                bad["cells"][3][2]["D"] = 3
            elif k == "late":
                bad["cells"][3][2]["D"] = 8
            else:
                bad["ports"]["tf_o0"]["bits"].reverse()
            with self.subTest(mutation=k), self.assertRaisesRegex(ValueError, "sat"):
                solve(formula(bad, spec), "yices-smt2")


class DenseArithmetic(unittest.TestCase):
    def test_product_diagram_and_fault(self):
        from scripts.check_mapped import product_proof

        # A 4-bit word times -4 has two zero low bits. The high word is a-b modulo 4.
        def port(name, bits):
            return {"direction": name, "bits": bits}

        graph = {
            "ports": {
                "tf_clock": port("input", [2]),
                "tf_i0": port("input", [3, 4, 5, 6]),
                "tf_i1": port("input", [7, 8, 9, 10]),
                "tf_o0": port("output", ["0", "0", 20, 21]),
            },
            "cells": [["SB_DFF", {}, {"D": n, "Q": n + 8, "C": 2}] for n in range(3, 11)],
        }
        spec = {
            "width": 4,
            "signed": False,
            "inputs": ["a", "b"],
            "outputs": {"out": ["mul", ["sub", "b", "a"], 12]},
        }
        for bit in range(2):
            truth = "".join(str((((k % 4) - (k // 4)) >> bit) & 1) for k in reversed(range(16)))
            graph["cells"] += [
                [
                    "SB_LUT4",
                    {"LUT_INIT": truth},
                    {"I0": 11, "I1": 12, "I2": 15, "I3": 16, "O": 30 + bit},
                ],
                ["SB_DFF", {}, {"C": 2, "D": 30 + bit, "Q": 20 + bit}],
            ]
        text = formula(graph, spec)
        self.assertGreater(product_proof(graph, spec), 2)
        if shutil.which("yices-smt2"):
            solve(text, "yices-smt2")
        for wire in (-24, -1, True, 1, 0, 3.5):
            bad = copy.deepcopy(graph)
            bad["cells"].append(["SB_DFF", {}, dict(Q=wire, C=2, D=3)])
            bad["cells"][0][2]["D"] = wire
            for check_net in (formula, product_proof):
                with (
                    self.subTest(wire=wire, reader=check_net),
                    self.assertRaisesRegex(ValueError, "wire"),
                ):
                    check_net(bad, spec)
        # A valid wire carrying an extra delay must also fail the actual proof.
        delayed = copy.deepcopy(graph)
        delayed["cells"].append(["SB_DFF", {}, dict(Q=70, C=2, D=3)])
        delayed["cells"][0][2]["D"] = 70
        with self.assertRaisesRegex(ValueError, "mismatch"):
            product_proof(delayed, spec)
        if shutil.which("yices-smt2"):
            with self.assertRaisesRegex(ValueError, "sat"):
                solve(formula(delayed, spec), "yices-smt2")
        graph["cells"][-1][2]["D"] = 30
        with self.assertRaisesRegex(ValueError, "mismatch"):
            product_proof(graph, spec)
        if shutil.which("yices-smt2"):
            with self.assertRaisesRegex(ValueError, "sat"):
                solve(formula(graph, spec), "yices-smt2")


class Sampling(unittest.TestCase):
    def test_expected_survivors(self):
        from itertools import product

        from scripts.analyze_feedback import expected_errors

        # Two failed queries with overlapping discrepancy sets. The last candidate
        # is correct. Exhaust every combination of legal or disagreement samples.
        sets = [{0, 1, 2}, {1, 3}, {0, 2}, {1, 2, 3}, set()]
        bits = [sum(1 << x for x in s) for s in sets]

        def brute(p, q):
            pairs = list(product(p, q))
            return sum(
                1 for a, b in pairs for v in sets[2:] if v and a not in v and b not in v
            ) / len(pairs)

        general, conditional = expected_errors(15, bits, 3)
        self.assertEqual(general, brute(range(4), range(4)))
        self.assertEqual(conditional, brute(sets[0], sets[1]))

    def test_selection_funnel(self):
        from followup.sources import extract

        # Use a known, unreserved three-instruction input. Renaming and re-width
        # derivatives stay out of the new cohort.
        text = b"""define i8 @op(i8 %x, i8 %y) {
  %xor = xor i8 %x, -1
  %and = and i8 %xor, %y
  %add = add i8 %and, %x
  ret i8 %add
}
"""
        variant = text.replace(b"i8", b"i16").replace(b"@op", b"@op2")
        previous = {k: [] for k in ("fit", "discovery", "screen", "confirmation")}
        meta = {"files": {"previous.ll": {"blob": "fixture"}}}
        one = extract(meta, previous, lambda _: text + variant)
        self.assertEqual(len(one["rows"]), 1)
        self.assertEqual(one["counts"]["duplicate"], 1)
        previous["screen"] = one["rows"]
        none = extract(meta, previous, lambda _: text + variant)
        self.assertEqual(none["counts"]["earlier_family"], 2)
        self.assertEqual(len(none["rows"]), 0)


@unittest.skipUnless(shutil.which("cvc5"), "cvc5 required")
class SiteEvidence(unittest.TestCase):
    def test_resistance_to_wrong_contract_and_binding(self):
        from scripts.check_steps import site, solve

        example = next(
            st
            for p in Path("proofs/steps").glob("*.json")
            if (st := json.loads(p.read_bytes()))["original"]["name"] == "llvm_add_add_and_xor"
            and st["proposal"]["rule"]["name"] == "expert_disjoint_u8"
        )
        d, p, after = example["original"], example["proposal"], example["changed"]
        # The original LLVM test contains an XOR with an all-ones word. The actual
        # matcher substitutes the equivalent bitwise complement. Equality needs proof.
        self.assertEqual(solve([site(d, p, after)])[0], ["unsat"])
        wrong = copy.deepcopy(p)
        wrong["bindings"] = {"x": "a", "y": "b"}
        wrong["replacement"] = ["or", "a", "b"]
        tampered = {**after, "outputs": {"out": wrong["replacement"]}}
        with self.assertRaisesRegex(ValueError, "structural"):
            site(d, wrong, tampered)
        wrong["bindings"] = {"x": ["or", "a", "b"], "y": 0}
        wrong["replacement"] = ["or", ["or", "a", "b"], 0]
        equivalent = {**after, "outputs": {"out": wrong["replacement"]}}
        with self.assertRaisesRegex(ValueError, "structural"):
            site(d, wrong, equivalent)
        guard = copy.deepcopy(p)
        guard["rule"]["when"] = [["eq", "x", "y"]]
        self.assertEqual(solve([site(d, guard, after)])[0], ["sat"])
        with self.assertRaisesRegex(ValueError, "restriction"):
            site({**d, "legal": [["ne", "a", "a"]]}, p, after)
        with self.assertRaisesRegex(ValueError, "order"):
            site(d, p, {**after, "outputs": {"other": "b"}})
        with self.assertRaisesRegex(ValueError, "path"):
            site(d, {**p, "path": [-1]}, after)


class Coverage(unittest.TestCase):
    def test_rows_and_proof_references(self):
        from scripts.check_mapped import verify_ledger

        row = dict(
            design="test",
            policy="p",
            route_seed="19",
            rule="r",
            proof="id",
            trial_route="a",
            status="accept",
        )
        record = dict(original={"name": "test"}, proposal={"rule": {"name": "r"}}, status="proved")
        matches = {"test": {"records": {"p": {"step": "id", "rule": "r", "status": "proved"}}}}

        def verify(rows, proofs):
            verify_ledger(rows, {"test"}, {"p"}, set(), matches, proofs)

        valid = {"id": record}
        verify([row], valid)
        for rows, steps in [
            ([], valid),
            ([row, row], valid),
            ([{**row, "proof": ""}], valid),
            ([row], {}),
            ([row], {**valid, "unused": record}),
        ]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                verify(rows, steps)
