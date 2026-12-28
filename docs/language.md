# Circuit and rule contract

TraceForge operates on one two-state, combinational circuit at a time. The caller owns the design and legal inputs. A proposal can select one of its outputs and offer an alternative expression. These two sources must be kept separate when collecting model responses.

## A complete example

The [discovery circuit](../examples/transfer/source.json) adds two unsigned five-bit inputs. Its environment permits only pairs with no overlapping set bits.

```json
{
  "name": "cone_591bdc88e074f4",
  "width": 5,
  "signed": false,
  "overflow": "wrap",
  "inputs": ["x", "y"],
  "outputs": {"o": ["add", "x", "y"]},
  "legal": [["eq", ["and", "x", "y"], 0]]
}
```

The [proposal file](../examples/transfer/proposals.json) contains only this choice.

```json
[{"name": "r591bdc88e074f4a11_u5", "output": "o", "rhs": ["or", "x", "y"]}]
```

Use new output directories on each invocation. Run these commands from the repository after installation.

```sh
traceforge forge examples/transfer/source.json \
  --proposals examples/transfer/proposals.json --also 8u --out .work/rules
traceforge prove .work/rules/rules.json
traceforge optimize examples/transfer/original.v \
  --rules .work/rules/rules.json --out .work/deploy
traceforge check examples/transfer/original.v .work/deploy/result.v
```

The suffix in `8u` means unsigned. For an eight-bit signed instance, pass `8s`. The first proof uses the source type. Each requested additional type requires its own fresh proof, including a full-design check. A source rejection ends that proposal. Read `checks.json` for admissions, rejections, proof inputs and any solver witnesses. A proved rule can still increase area.

## Data types and syntax

* One width from 2 through 32 and one signedness apply to all inputs, outputs and intermediate words. Every arithmetic operation wraps modulo two to the power of the width. The signed interpretation is two's complement. A constant is an unsigned raw bit pattern in range. For example, use 255 for signed eight-bit minus one.
* Input order and the insertion order of the output object specify port order. There are 1–12 inputs and 1–8 outputs. Each output uses only input names and literals. Names start with an ASCII letter and can contain letters, digits and underscores up to length 63. The prefix `tf_` is reserved.
* Expressions use JSON arrays in prefix order. Unary operators are `not` and `neg`. Binary operators are `add sub mul and or xor shl shr sar`. Shifts use a constant count from zero through width minus one. `shr` inserts zeroes and `sar` repeats the sign bit. `["iflt", a, b, x, y]` selects x when a is less than b, otherwise y. `ifeq` compares for equality.
* The legal domain is a conjunction of at most 16 predicates. `[]` means every input is legal. Each predicate is a three-element array with `eq ne lt le` and two word expressions. Signed order applies exactly when the design is signed. A target design keeps its own domain unchanged.
* A library is an array of typed rules with distinct names. See [a guarded example](../examples/guarded.json). A pattern has an operator and 1–8 variables. Every name in the guard or replacement must occur on the left. The compiler rejects identity rewrites, unsatisfiable guards and guards admitting only a single assignment. An equal result across a sampled subset cannot establish a proof.

## Restricted Verilog

The core reader accepts one ASCII module, explicit ANSI declarations per port with ranges down to zero, inputs before outputs, and one continuous assignment per output. It supports same-width literals, basic word arithmetic, bitwise operators, constant shifts and ternaries guarded by `<` or `==`. Parenthesize nested expressions. A bare Verilog input has no extra assumptions. The core reader excludes state, macros, inferred widths, X/Z values, mixed types, arbitrary casts, extra wires and procedural logic. See [merge.v](../examples/merge.v).

## Deploying safely

For each site, the matcher binds repeated names to identical expressions and checks the type. Input probes can reject a guard. Only a proof can establish that all legal inputs imply it. A selected step requires the local rule proof, the actual binding, all-output equivalence and a SAT check comparing the emitted Verilog modules. The optional `--steps` limit is 1–16. Multi-step changes get an additional end-to-end check. The study used one step and no second choice after a physical rejection.

With `optimize`, only exit 0 authorizes replacement. Verify the report and keep the source alongside guarded output. On exit 2 use the original input. On any other exit, interruption or incomplete directory, leave the source in place. The CLI creates new files and never overwrites its input. Ignore an old report after changing an input, library or tool.

For a negative control, `traceforge prove examples/rejected.json` exits 1. Find `inputs`, `expected`, `actual` and `differing_bits` under `counterexample`. Removing the disjointness guard allows carries and invalidates OR. For an independent check of a guarded result, pass the caller's original JSON as the first argument to `traceforge check`.

## Native Yosys experiment

A separate [adapter](../integration/semantic.py) can match some stateless RTL that the syntax reader rejects. It screens a restricted netlist interface using concrete samples, establishes semantic equality by SAT, preserves fanout including auxiliary flags, then rechecks all outputs and three placements. Use the repository with the installed package and Yices available.

```sh
python -m integration.semantic examples/native/sub_8bit.v --top sub_8bit \
  --rules rules/witness-71.json --out .work/native-demo
```

The [pilot plan](../integration/PLAN.md) explains its deliberately narrow scope. The selected subtractor family was inspected after the main comparison.
