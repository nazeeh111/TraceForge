# One rule, two circuits

The five-bit [source](../../examples/transfer/source.json) promises disjoint input bits. The first ranked action from [the successes-only decoder, seed 11](../../results/search/success-11.jsonl.gz) was bitwise OR, bank index 11, on source cone_591bdc88e074f4. The same action was third for pass/fail seed 11. This is a selected illustration. The primary witness-11 model did not propose it.

The [second program](../../examples/transfer/original.v) is a lowering of [LLVM add_and_xor](https://github.com/llvm/llvm-project/blob/b2a99071d764f2f65aa5b4e0bac0e7fae0b8ba47/llvm/test/Transforms/InstCombine/add.ll#L1999) at its original eight-bit width, with renamed inputs. LLVM already tests this simplification. We use the source instructions, excluding CHECK expectations. The operands to the addition are a and the bits of b outside a. They can never overlap. No input pairs are excluded on the second circuit.

The compiler proved the rule again at eight bits, proved the overlap guard from the consumer alone, and checked both emitted modules. For a fresh check, run "python scripts/check_transfer.py proofs/transfer/transfer/result.v" from the root. For the standalone SAT job run "yosys -s check.ys" inside the transfer subdirectory. The two proof paths build different miters. The first also compares all input pairs to an independent rendering of the three upstream instructions and checks the resulting CNF in Yices.

The original and candidate used 33 and 26 cells at a common 50 MHz target under placement seeds 19, 7 and 43. The demonstration command uses seed 19. See [reuse instructions](../../README.md) to reconstruct both the rule and its deployment.
