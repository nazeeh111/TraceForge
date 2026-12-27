# TraceForge

A small compiler for testing whether a circuit rewrite survives proof, reuse and physical implementation. Proposals are data. The compiler constructs its own bit-vector obligations, proves the emitted Verilog with a second engine, and accepts a change only if it saves routed logic cells at a fixed clock.

## Run a complete example

Use Python 3.11+ and put Z3, Yosys and nextpnr-ice40 on PATH. We tested the Darwin ARM64 OSS CAD Suite dated 2026-10-25 with Z3 4.15.5, Yosys 0.70+219 and nextpnr 0.11.1-79. The installed compiler needs no Python libraries beyond the standard library.

    python3 -m venv .venv
    . .venv/bin/activate
    python -m pip install .
    traceforge prove examples/manual.json
    traceforge optimize examples/merge.v --rules examples/manual.json --out out
    traceforge check examples/merge.v out/result.v
    (cd out && yosys -s check.ys)

This hand-written example turns the sum of the bitwise union and intersection into a single addition. On our HX8K run it used 26 logic cells instead of 40, including the register wrapper. Both implementations met 50 MHz. The [study plan](study/PROTOCOL.md) separates this development example from the model comparison.

Try a bad rule with "traceforge prove examples/rejected.json". The reported input words, required output, actual output and bit mask show why dropping the carry is unsound. The guarded version in examples/guarded.json requires a proof that the inputs cannot share a set bit. Only the caller supplies the legal-input contract, as in examples/disjoint.json.

## Contract

* One combinational module, homogeneous words of width 2 through 32, two-state bits. Use ANSI declarations with a direction and range per port, inputs first, and a single continuous assignment per output. Size and sign constants explicitly. No state, implicit sizing, macros or X/Z semantics.
* JSON designs specify name, width, signed, overflow, input list, output mapping and legal predicates. Arithmetic wraps after every operation. Signed words use two's complement. Comparisons use the declared order. Logical and arithmetic right shifts are distinct. Shifts are by a fixed count in range.
* Rule operands are patterns. Repeated names must match the same expression. A rule cannot change the client's inputs or preconditions. A guard must hold on at least two assignments and at every legal input at its site. Every selected step and the composite result must pass. The search priority is a heuristic. The decision uses actual routed area.
* Optimization requires a fresh output directory. Exit 0 indicates a verified replacement, 2 retains the original, and 1 indicates a command error. For JSON, result.json preserves the contract. A guarded result.v is only specified on the source's legal inputs. Use the original source when checking it.
* Failure, tool timeout, unavailable information, no usable clock path, an area tie or a missed clock all retain the original. Hardware measurements use automatic pin placement on iCE40 HX8K CT256 and registered I/O. They do not establish timing on a board or ASIC.

Run tests from the repository with "python -m unittest discover -s tests -v". Real proof tests require Yosys and Z3. Source attribution and redistribution terms are in [notices](notices/README.md).
