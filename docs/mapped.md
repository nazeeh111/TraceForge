# Independent check of the mapped logic

The primary physical measurements use registered inputs and outputs around a combinational function. A post-study audit synthesized the exact 230 distinct measured harnesses again with the recorded Yosys build and flags. A checker outside the compiler proved a property of all their iCE40 logic. This covers the mapped design before placement. The placer, routing fabric, serialized configuration, analogue delays and physical board remain outside that proof.

## What the checker proves

Sample any legal input word tuple at the first rising edge. Let every register initially contain an arbitrary bit and let later inputs vary independently. Immediately after the second rising edge, every output word must equal the original reference function of the first sample. All primary consumer designs admit all input tuples. This makes the check sensitive to omitted status bits, stale state and changes of cycle as well as arithmetic errors.

The checker gets the source specification from the two original panels. It joins all 9,618 decision rows to the route keys and proof identities. It compares a candidate graph directly to the original words even if that candidate failed the physical gate. The [graph archive](../data/netlists.jsonl.gz) holds the generated primitive types, truth tables, parameters, wiring and complete wrapper ports. The export discards unused library definitions, names and debugging fields. No vendor simulation library is included.

Each flip-flop samples its D input on the shared clock. The carry element computes the majority of its three inputs. Each lookup table selects one of 16 configuration bits with I0 as the least significant index. The checker rejects numeric wire IDs below two, unexpected primitives, unknown bits, conflicting drivers, cycles in the output cone and incorrect clocks. Variables for arbitrary initial register states have their own index range, independent of net identifiers. It emits a violation formula from these primitive definitions and a separate implementation of the word language.

Yices found the discrepancy formula unsatisfiable on 224 implementations. Six implementations use dense constants representing negative powers of two. For those, the checker constructs reduced ordered binary decision diagrams for the primitive network and for each output bit of the reference separately. A product by minus four or minus eight shifts the modular negation by two or three places. For one two-input subtraction the diagram uses the bijection from (u, v) to (u, u + v) modulo the word size. Subtracting u recovers v, so the change of variables covers every input. Equality of the canonical node IDs proves equality over all assignments. The fixed node cap aborts the audit on exhaustion.

## Run the checks

From the checkout, the first command requires Python and yices-smt2. It imports no TraceForge, Yosys or model code. The other commands exercise the independent checker on wrong circuits, generate fresh mapped graphs and compare the exact archive. Use the installed package and original CAD build for regeneration.

```sh
python -I scripts/check_mapped.py
python -m unittest discover -s tests -p test_evidence.py -v
python -m study.netlists
cmp data/netlists.jsonl.gz .work/mapped/netlists.jsonl.gz
```

Use `--dump .work/obligations` with the first command to inspect the word-vs-gate SMT formulas. The six dense cases have formulas for inspection as well as diagram checks. The [receipt](../results/mapped.json) records the graph and query digests, solver counts, primitive census and per-case diagram sizes. Those node counts include temporary subfunctions. They have no role in the physical area metric.

The independent graph reader detected a corrupted truth bit, swapped output bits, missing and excess clock delays, a logic cycle and a faulty dense product. An independent compilation of the transfer example also checks every input pair and checks a Boolean equivalence formula with two SAT engines. These paths exercise different parts of the pipeline.
