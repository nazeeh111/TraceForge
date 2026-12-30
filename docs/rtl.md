# Prove a conditional arithmetic rewrite

Start from the Verilog you use. TraceForge takes a self-contained, synthesizable combinational module and returns the same interface. Both implementations must meet the chosen registered clock. A replacement must also use fewer logic cells on every requested placement. A tie, failure or unresolved proof leaves the original in place.

## Run one design

Use Python 3.11 or later with Yosys, nextpnr-ice40, Z3, cvc5 and yices-sat on PATH. The optional configuration check needs icebox_vlog. The Yosys plugin also needs the matching yosys-config, C++ compiler and development headers. A complete OSS CAD Suite installation supplies the FPGA and proof tools in the tested environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
traceforge rtl examples/rtl/rtl-opt/add_sub.v --mhz 50 --seeds 19,7,43 --out job
traceforge replay job --source examples/rtl/rtl-opt/add_sub.v
```

`job/result.v` is the deliverable. Use `-o new.v` for another copy or `-o -` for stdout. `traceforge chip.sv` is shorthand that chooses a new directory in the working directory. Use `--top chip` if there are multiple roots. Existing files and job directories are never reused. Run the compiler only on trusted source with trusted tools. Native compilers and plugins run with the caller's privileges.

The default target is 50 MHz and the first placement uses seed 19. Supply multiple seeds as a comma-separated list. The default budget allows three proposed sets of edits, in deterministic order, stopping at the first certified improvement. Use `--tries 1` to measure the first choice or `--no-learned` to disable the learned disjoint-add rule. `--timeout` caps each external invocation in seconds. Proof searches have additional shorter limits. The CLI exits 0 for a replacement or inspection, 2 for an unchanged optimization, and 1 for an invocation or evidence error. Argument parsing errors can also return 2. Check the job's completion state before consuming a result. Interrupted jobs leave progress in report.json and are never a certificate.

For proof-only diagnosis, run `traceforge rtl chip.sv --inspect`. It checks proposed replacements and returns the source unchanged without doing any placement. Add `--readback` to a full run to recover logic from every passing candidate configuration and prove its observed behavior. Proof-only replay verifies the local and whole-module obligations without repeating mapping and routing.

## In Yosys

Build the shared object once for the running Yosys installation. Keep the installed Python environment on PATH. Invoke the pass on a full selection after hierarchy resolution, before technology mapping.

```sh
traceforge plugin -o traceforge.so
yosys -m ./traceforge.so -p '
  read_verilog -sv examples/rtl/rtl-opt/add_sub.v
  hierarchy -check -top add_sub
  traceforge -mhz 50 -seeds 19,7,43 -out native-job
  scratchpad -get traceforge.changed
  check -assert
  write_verilog -noattr installed.v
'
```

The plugin snapshots live RTLIL, including processes. An isolated worker runs the checks. It reopens both the emitted Verilog and the candidate RTLIL in separate equivalence jobs. The RTLIL is the physical input and the replacement imported into Yosys. The pass rechecks the ports of a staged module before replacing the selected top. A failed helper, missing winner, incomplete selection or refused edit leaves the module in place and sets `traceforge.changed` to false. Other loaded modules are not rewritten. Use `-python /path/to/python` to name an interpreter with the package installed. See `help traceforge` for the matching pass options.

## What the compiler can change

Each operation has explicit operand widths and a result width. The graph uses Yosys's elaborated signedness. Operands are sign-extended for signed arithmetic and zero-extended for unsigned arithmetic. Integer results wrap modulo two to the power of the result width. The proof compares **all** output words for **every** two-state input assignment. No constraint on the caller's inputs is introduced. Port names, order, directions, signedness, ranges and offsets must survive re-elaboration.

The bounded graph admits ordinary word arithmetic, comparisons, bitwise and reduction logic, shifts, muxes and parallel muxes with a proved one-hot-or-zero select. It flattens hierarchy. Child parameters may be elaborated. Use a fixed wrapper for a parameterized top. State, memory, inouts, active unknown bits, combinational loops, protected hierarchy, black boxes and unmodeled cells cause a refusal. This is synthesis-level combinational equivalence. Four-state simulation, delays, internal hierarchical probes, arbitrary compile-time macro environments, timing exceptions and board interfaces are out of scope. Keep named external observations as outputs.

A graph may contain up to 2,048 cells. Eligible arithmetic results are 2 to 64 bits. The search visits at most 12 sites, tests up to 64 groups, and limits a group to four operators and a proposal to six sites. A limit can leave useful edits undiscovered.

| Input | What to inspect |
|---|---|
| [residue](../examples/rtl/residue.sv) | A signed negative coefficient, opposite range directions and a permanently live monitor |
| [two_rates](../examples/rtl/two_rates.sv) | Two observable coefficients selected by separate conditions |
| [interleaved](../examples/rtl/interleaved.sv) | An inferred encoding for 16 coefficients with no explicit multiplication by a literal in the design |
| [crossfade](../examples/rtl/crossfade.sv) | Separate masked destinations, disjoint controls and parity from both products |
| [live_flag](../examples/rtl/live_flag.sv) | A counterexample to replacing the full product with a shift |
| [packet_merge](../examples/rtl/packet_merge.sv) | A correct application of the learned rule that can lose after physical mapping |
| [dispatch](../examples/rtl/dispatch.sv) | A correct sharing proposal whose extra logic can cost more than it saves |
| [add_sub](../examples/rtl/rtl-opt/add_sub.v) and [alu_8bit](../examples/rtl/rtl-opt/alu_8bit.v) | The same sharing rule applied to external procedural Verilog |

## How a site is checked

For fixed primary inputs I, let F(I, t) be the vector of all outputs with one arithmetic producer disconnected and **all** its uses driven by the same fresh word t. Define D(I, t, u) to be true exactly when F(I, t) differs from F(I, u). The pair of values ranges over the entire result width. This catches hidden taps and reconvergence. When checking simultaneous edits, all other selected sites take independent arbitrary words, held equal across the two copies. Participating operands and selectors must be independent of the replaced sites.

Search proposes a condition G and a count k of low bits to preserve. It can infer a condition from decoded enables and masks, project possible coefficients when a result is observable, infer a smaller signed or unsigned range, or fit an affine encoding of a bit slice. A failed hypothesis produces another visible coefficient and refines the fit. The learned addition-to-OR rule comes from the frozen successes-only decoder. The other templates are engineering rules. No model runs at use time.

For each site, both Z3 and cvc5 must agree on the regenerated obligations in `site.smt2`.

1. Prove the word identity at the selected width. Show that G can be reached and that bits above the preserved prefix can affect an original output.
2. Prove the patched producer is exact under G and the k low bits are exact everywhere. If k is positive, demonstrate that changing bit k−1 outside G can affect the output.
3. Refute **a joint change of any upper bits** outside G that leaves the k low bits equal and changes any output. Single-bit experiments only guide search.
4. Prove exclusivity of controls for shared operators, validate parallel muxes, then refute a difference between complete original and patched graphs.

This allows every consumer to keep its original wire identities in the proposed edit. For example, a live two-bit tap can retain the low two bits of a full-width multiplication using a separate two-bit product. When its high bits are observed only for a specific rate, the rest of the multiplier can become a shift. The site proof checks the actual network built by the patcher.

## Independent physical checks

A new Yosys process reopens the original and output artifacts. The miter compares every port and uses only defined primary inputs. Yices checks the Boolean CNF exported by the Yosys SAT job. To repeat that part directly, run these commands in the accepted job directory.

```sh
yosys -s check.ys
yices-sat whole.cnf
z3 site.smt2
cvc5 --incremental site.smt2
```

The site job intentionally contains both satisfiable reachability questions and unsatisfiable counterexample searches. Compare the responses in order to the obligations in the accepted attempt. Use `traceforge replay` to regenerate obligations instead of trusting saved status fields. Run scripts from trusted sources only.

The physical comparison uses the same stock `synth_ice40` flow and a wrapper with input and output registers. An independent Boolean interpretation checks the exact LUT, carry and register network sent to nextpnr. The captured output after two rising edges must equal the function of the first sampled input, for arbitrary initial registers and later inputs. Both sides use the same HX8K CT256 pin map, target frequency and placement seeds. Each placement needs a real path and a completed route. Both frequencies must reach the target, ICESTORM_LC usage must strictly decrease, and no other counted resource may increase. A lower maximum frequency can still pass if both meet the common target.

Readback uses IceStorm on the actual routed ASCII configuration. The recovered module must have the expected clock edge and no unmodeled state. A new sequential SAT miter checks capture after two edges from arbitrary initial state. Yices independently checks its CNF. The PCF is a synthetic benchmark assignment. These checks establish neither timing closure on a different board nor suitability for programming a device.

See [the package](../src/traceforge_rtl), [negative and mutation tests](../tests/test_rtlil.py) and [license notices](../notices/README.md). The original word compiler and frozen feedback experiment remain available through [the reproduction guide](reproduce.md).

## Export a rule and use it on another design

Add `--distill` to a full run. An edit is exportable only when it beats both the original and the unedited lowering and the winning edit uses a single isolatable rule type and shape. A successful job writes `rules.json`. Supply the file or its job directory to `--reuse`. This restricts candidates to the supplied library. A guarded product can bind to either operand order. Preserved bits and control signals are inferred afresh. The new design still faces the same full proofs, routing and no-edit control. In Yosys use `-distill -out DIR` or `-reuse FILE`. See the [two-repository walkthrough](../proofs/portable/README.md).

The current implementation can handle unknowns confined to a parallel mux default after proving that no input can activate it, including in the two-copy obligations. A reachable unknown remains unsupported. Large graphs prioritize sharing groups and stop repeated uncertain searches. These are changes after the [frozen evaluation](../rtl_study/README.md). The offline report uses `uN` and `sN` for unsigned and signed words of width N. Literal values in the counterexamples are raw bit patterns in decimal. The timing slider compares the existing placements to a hypothetical threshold. It performs no extra placement and never changes the acceptance decision.

## Minimize disk usage

Use `traceforge rtl chip.sv --result-only -o smaller.v` to keep just the output. All verification and route checks still run. Temporary evidence is removed on exit. Use a fresh output path. This mode cannot export a rule or retain a report. The Yosys pass already discards temporary files unless you supply `-out`.

## Check an installation

From a checkout with the installed wheel and FPGA tools on PATH, run `python -I scripts/accept_rtl.py --full`. This includes an exhaustive 65,536-case LLVM simulation, a live native-pass refusal with byte-identical RTLIL, the learned-rule ablation, cross-repository rule export and reuse, and a fresh miter between the original Verilog and what Yosys installed. It uses temporary directories and removes them on exit. The optional HTML test `node scripts/check_rtl_report.cjs` checks local evidence links and compares the slider logic against the measured placements. It does not render a browser.
