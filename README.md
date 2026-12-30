# TraceForge

Give TraceForge a combinational Verilog module. It looks for arithmetic that a control signal makes unnecessary, proves the condition where the operation occurs, and returns a smaller circuit if it still meets the chosen clock. Otherwise you get the original bytes. You can run it from the command line or inside Yosys.

[Run the Yosys pass](docs/rtl.md) · [Examples](examples/rtl) · [All 58 results](rtl_study/README.md) · [RTL paper](output/pdf/conditional-arithmetic.pdf) · [LaTeX](output/pdf/conditional-arithmetic-source.zip) · [Original learning study](#replay-the-learned-rewrite)

## Try an unmodified module

Use Python 3.11+ with Yosys, nextpnr-ice40, Z3, cvc5 and yices-sat on PATH. There are no runtime Python package dependencies. From the repository root, run

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
traceforge rtl examples/rtl/rtl-opt/add_sub.v --mhz 50 --seeds 19,7,43 --out job
traceforge replay job --source examples/rtl/rtl-opt/add_sub.v
```

Open `job/report.html` for the guard, protected bits, concrete counterexamples and timing measurements. Use `job/result.v` as the implementation. For low disk usage, `traceforge rtl chip.sv --result-only -o smaller.v` keeps only the output and runs the same checks. Add `--readback` with IceStorm installed to prove the logic extracted from each passing FPGA configuration. For a fast diagnosis without placement, run `traceforge rtl examples/rtl/live_flag.sv --inspect`.

The [original add/subtract module](examples/rtl/rtl-opt/add_sub.v) from RTL-OPT used 96 logic cells in development. Sharing one carry chain used 68. Both met 50 MHz on the same pins and three seeds. A [second example](examples/rtl/interleaved.sv) has an unrestricted eight-bit coefficient. The compiler discovered that whenever the high product bits matter, the coefficient equals 17 times its low nibble. It narrowed one multiplier input and preserved a two-bit tap on every input, reducing 151 cells to 106.

The comparison uses registered I/O on an iCE40 HX8K CT256. A lower maximum frequency can still meet the required target. These selected examples illustrate what works. The [RTL guide](docs/rtl.md) covers limits, failed edits, the fixed pin map and how to repeat the proofs. The new integration includes one frozen learned addition rule alongside engineering rules and solver-inferred conditions. It runs without model inference.

## Load the native pass

```sh
traceforge plugin -o traceforge.so
yosys -m ./traceforge.so -p 'read_verilog -sv examples/rtl/residue.sv; hierarchy -top residue; traceforge -mhz 50 -out signed-job; write_verilog -noattr installed.v'
```

This requires a matching Yosys development installation and C++ compiler. The pass only replaces the live top after equivalence and routing. The scratchpad entry `traceforge.changed` reports the decision. A signed example with a three-bit monitor and opposite bus directions reduced 147 cells to 65 at 50 MHz.

## Reuse one verified rule

[One rule from RTL-OPT](proofs/portable/rtlopt-producer/rules.json) applied twice inside an independently authored Yosys test. The original implementation used 221 cells, an unedited round trip used 219, and the rewritten design used **164**. All placements met 50 MHz. To use that exact rule without a model, run

```sh
traceforge rtl proofs/portable/yosys-consumer/source.v --reuse proofs/portable/rtlopt-producer --seeds 19,7,43 --out target-job
python -I scripts/check_rtl_job.py target-job proofs/portable/yosys-consumer/source.v
```

[Rebuild the rule](proofs/portable/README.md) · [Inspect the consumer proofs](proofs/portable/yosys-consumer) · [Read the eight-page paper](output/pdf/conditional-arithmetic.pdf)

**Coverage matters.** The [frozen evaluation](rtl_study/README.md) accepted 10 of 58 files. Nine also beat a no-edit control. Two of ten prospective Yosys fixtures improved. The full ledger counts rejected candidates, unknowns, unsupported modules and timing failures. The separate learning experiment below addresses how model feedback changes discovery.

## Original learning experiment

TraceForge turns a model's suggested replacement expression into a typed, reusable circuit rule. It rebuilds the proof from the caller's source, checks the rule at each use, proves the emitted Verilog and compares routed area at a common clock. Deployment uses no model inference.

**One rule transferred from a five-bit discovery problem to an eight-bit LLVM circuit.** The compiler replaced a carry chain with bitwise OR, saving 7 of 33 routed logic cells at 50 MHz. All 65,536 input pairs remained legal. The gain held on three placement seeds.

[Paper](output/pdf/datapath-rewrites.pdf) · [LaTeX bundle](output/pdf/datapath-rewrites-source.zip) · [Offline results explorer](viewer/README.md) · [Reproduction guide](docs/reproduce.md) · [Rule library](rules) · [Proofs](proofs)

## Replay the learned rewrite

Use Python 3.11 or newer. Put Z3, Yosys and nextpnr-ice40 on PATH. Add iverilog, vvp and yices-sat for the independent acceptance test. The compiler has no third-party Python dependencies. A wheel and the complete repository archive are available in [the release](https://github.com/nazeeh111/TraceForge/releases/tag/v0.1.0).

```sh
git clone https://github.com/nazeeh111/TraceForge.git
cd TraceForge
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
python scripts/replay.py .work/demo
python -I scripts/check_transfer.py .work/demo/transfer/result.v
(cd .work/demo/transfer && yosys -s check.ys)
```

The replay retrieves the successes-only decoder's first choice on a [source problem](examples/transfer/source.json), proves it again at both widths and applies it to the [other author's circuit](examples/transfer/original.v). The selected rule replaces `x + y` with `x | y` when `x & y` is zero. The second circuit adds `a` and `(~a) & b`. Those operands can never share a set bit. The new proof uses the entire input space.

The [independent checker](scripts/check_transfer.py) reads only the resulting Verilog. It compares every input pair to a separate transcription of the LLVM instructions, builds its own equivalence circuit in Yosys and asks Yices to check the resulting Boolean formula. [Provenance and ready-to-run proof files](proofs/transfer/README.md) are included. LLVM already tests this simplification. This illustration was chosen after measurement.

## Did counterexamples help?

**The structured feedback model proved more rules and saved less area.** On this benchmark it also yielded fewer useful patterns per discovery CPU second than either successes alone or pass/fail feedback. A useful pattern must lead to at least one verified reduction on another design. Every design receives equal weight. Ties, missed clocks, absent paths and unchanged designs contribute zero.

| Feedback given to the decoder | Proved source rules | Useful rules / CPU s | Mean area saved |
|---|---:|---:|---:|
| Successful examples | 27.8 | 0.0412 | 0.143% |
| Pass/fail | 28.2 | 0.0685 | 0.176% |
| Structured counterexamples | 36.4 | 0.0251 | 0.034% |
| Random legal inputs plus pass/fail | 31.2 | 0.0539 | 0.158% |

These are paired five-seed means. All four arms start from the same 70,656-parameter [AutoResearch-X decoder](study/decoder.py), use the same 24,576 training calls and 384 updates, and try three candidates on each of 396 discovery problems. The denominator includes labeling, training, rejected proposals and rule certification. We report actual times separately because equal work can consume different CPU time.

* The fixed [expert library](rules/expert.json) saved **1.664%** over 181 designs. Adding each structured library left this result unchanged. Removing all rules gave zero. For this workload, start with expert rules.
* Full enumeration, an eight-probe filter and the boosted rankers reached **0.474%** with identical rule libraries. [Individual runs](results/summary.csv) include Extra Trees, adaptive counterexample search and the unfitted decoder.
* The two structured runs with profitable matches would require about **20,000 repeated profitable uses** to recover up-front CPU against a warm model given the original source task. The other three had no observed profitable demand. This is a conditional estimate. It excludes any price for FPGA area. [Timing samples](results/recovery.json)
* Given the pass/fail masks, [3,378 selected refutations](docs/trajectories.md) out of 24,313 reconstruct every structured training mask exactly. This retrospective compression leaves collection costs unchanged.

The primary panel contains 169 straight-line functions lowered from one LLVM repository and 12 authored applications. Only six eligible functions were opened after the freeze. None improved. The primary reader accepted zero of 40 additional RTL-OPT originals. A [separate Yosys experiment](integration/PLAN.md) on four native subtractors after the screen saved two cells on the eight-bit module and kept the other three. This small domain and five training seeds limit generalization.

## Does a different counterexample help?

The first failing input often exposed the same mistake across many actions. We [reserved a second test](followup/PLAN.md), sampled one actual failure uniformly per rejected query and repeated all four original controls. In the 32-action bank the number of wrong choices left unchallenged fell from **1,286 to one**. A control that sampled any legal input left three. These counts measure training information.

The [second study](followup/README.md) kept 128 new LLVM circuit families separate from the first 181 designs. Across 25 matched decoder runs, 76 proposed changes passed logical verification. Sixty-six failed the strict area test and ten lacked timing measurements. **None saved area.** One expert transformation improved a masked subtraction from 14 to 6 cells on all three placements. Its source pattern was excluded from discovery because the earlier screen contained plain subtraction outputs. The fixed expert library could supply this identity directly.

**How much could better ranking buy?** We [exhausted every allowed one-step rewrite](diagnostics/README.md), including alternatives that the full-bank policy passed over. An independent reader reconstructed 629 site proposals, checked 577 concrete guard violations and proved all 52 applicable changes. Picking the best routed choice for each design could save at most 0.474% on the primary panel and zero on the new families. The full-bank baseline attained both bounds. This limit depends on the discovery sources, action bank, matching rules and physical objective.

[Both panels](viewer/README.md) can be explored offline. The [site checker](scripts/check_steps.py) independently reconstructed all 79 distinct applied transformations. An additional [post-synthesis audit](docs/mapped.md) proved all 230 registered primary implementations against their input specifications.

## Optimize a word program with the v0.1 frontend

```sh
traceforge optimize examples/merge.v --rules rules/expert.json --out .work/merge
traceforge check examples/merge.v .work/merge/result.v
traceforge prove examples/guarded.json
```

Use a fresh output directory. Exit 0 from `optimize` means a replacement passed all checks. Exit 2 keeps the original. Exit 1 is a command error. Read `report.json` before consuming `result.v`. For JSON inputs, `result.json` carries the legal-input contract. Keep that contract with the HDL.

* **Inputs.** One stateless two-state module with uniform 2–32 bit words. Signed words use two's complement. Arithmetic wraps at the word width. The restricted Verilog reader accepts explicit ANSI ports and direct continuous assignments. The [language guide](docs/language.md) covers preconditions and proposal format.
* **Proof.** The model supplies a replacement. The compiler gets the source, widths and assumptions from the caller. It rejects empty and singleton rule domains, rechecks substitutions and proves all outputs over every legal input. Yosys also checks the emitted module and port contract.
* **Acceptance.** Both implementations must meet the same clock and the replacement must use strictly fewer occupied logic cells. Uncertainty keeps the original. Measurements use an iCE40 HX8K CT256 with registered I/O and automatic pin placement. Board timing and ASIC area require separate measurements.

The [study protocol](study/PROTOCOL.md), [fit plan](study/FIT.md), [freeze](results/frozen.json), [datasets](data), [checkpoints](checkpoints), [per-design decisions](results/designs.csv.gz) and [repeat routes](results/repeats.csv) support independent audits. See [licenses and attribution](notices/README.md) before redistributing inputs.
