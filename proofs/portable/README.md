# One typed rule, two independent repositories

The [producer](rtlopt-producer/source.v) is unchanged RTL-OPT Verilog. Its controller selects a 16-bit addition or subtraction. The [consumer](yosys-consumer/source.v) comes from the Yosys optimization tests. It selects a concatenation of two arithmetic pairs. Both are distributed with [attribution](../../notices/README.md).

The [portable rule](rtlopt-producer/rules.json) records two unsigned 16-bit result types, the operation names, wrapping semantics, a requirement of exclusive uses and the producer digest. It contains no net IDs, input assumptions, guard expressions, solver statuses or executable templates. A new consumer must supply its own matching arithmetic, infer its own controls and prove the contract at each site. The implementation binds this proposal twice and checks four arithmetic producers together. The sharing template is an engineering rule. No learned model runs on either design.

| File | Original | Same lowering without edits | Verified result | Lowest result clock |
|---|---:|---:|---:|---:|
| [Producer](rtlopt-producer/report.json) | 96 | 95 | 68 | 180.6 MHz |
| [Consumer](yosys-consumer/report.json) | 221 | 219 | 164 | 137.4 MHz |

All six pairs met the 50 MHz requirement with fixed pin assignments. The transfer is an explicit follow-up using two previously measured files. The independent checker found no mismatch for the [producer](rtlopt-producer/independent.json) or [consumer](yosys-consumer/independent.json).

```sh
traceforge rtl examples/rtl/rtl-opt/add_sub.v --distill --seeds 19,7,43 --tries 1 --out origin-job
traceforge rtl proofs/portable/yosys-consumer/source.v --reuse origin-job --seeds 19,7,43 --tries 1 --out target-job
python -I scripts/check_rtl_job.py target-job proofs/portable/yosys-consumer/source.v
traceforge replay target-job --source proofs/portable/yosys-consumer/source.v
```

To apply the exported file directly without running discovery again, pass `--reuse proofs/portable/rtlopt-producer/rules.json`. To reproduce the [affine example](affine/report.json), run

```sh
traceforge rtl examples/rtl/interleaved.sv --distill --readback --seeds 19,7,43 --tries 1 --out encoded-job
```

The affine rule represents the relation between the coefficient and the low four bits, including the scale factor and bias. A live two-bit tap always requires the correct value. In this case the cheaper expression already reproduces the residue. A separate unconditional proof checks that fact.
