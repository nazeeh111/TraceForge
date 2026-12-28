# What could a perfect ranking achieve?

This is a retrospective upper bound on the measured search procedure. It asks how much area could be saved if a selector knew the routed result of every allowed single step. It uses the same 396 discovery problems, 32 actions, type checks, matcher, full original input domains, route seed 19 and 50 MHz gate as the studies. It gives the selector every possible eligible choice and site. It cannot be used to train or select a policy on these consumers.

| Stage | Primary | Follow-up |
|---|---:|---:|
| Consumer designs | 181 | 128 |
| Designs with a syntactic match | 93 | 46 |
| Distinct site and binding proposals | 447 | 182 |
| Rejected by a concrete guard violation | 411 | 166 |
| Applicable and verified steps | 36 | 16 |
| Designs with at least one applicable step | 14 | 7 |
| Designs with at least one physical win | 8 | 0 |
| Best attainable mean area reduction | 0.4741% | 0% |

Full enumeration in the original study picked one cheapest choice per discovery source. In this audit we retain **every** strictly cheaper action equivalent at the five-bit source. That gives 102 source–action pairs from 98 sources. We checked all 612 signed and unsigned target instances and tried every syntactic binding that the compiler can propose, retaining alternate operand orders, actions and sites. There is no second rewrite. The independent checker enumerates bindings by walking the target and backtracking on operand order. It checks a concrete violation for each failed guard and issues new cvc5 queries for every admissible step.

For each implementation, we linked an identical measured harness or routed a new one. The audit added 22 distinct route jobs. The 361 baseline and candidate measurements collectively include missing paths and one missed clock. Every case without a usable measurement contributes zero under the fixed objective. Neither a successful proof nor a smaller expression suffices.

The full-bank policy already attained each design's maximum. This explains the follow-up tie. On the primary panel a better decoder ranking could still close part of the gap to enumeration. The bounds permit no conclusion about another action bank, source generator, semantic matcher, toolchain, multistep policy, device or clock.

## A missing pattern

The extra test's only expert win used a guarded subtraction. The [split generator](../study/grammar.py) excludes a discovery root whenever the same normalized output shape occurs on the original screen. Three applications have status outputs that are plain subtraction. The generator therefore discarded all guards on that root, including the containment guard. The expert is free to supply the identity independently. No learning policy could request that source within this study.

## Reproduce

From the checkout with the compiler installed, verify the archived observations, then replay the retrospective analysis to a new directory. The audit uses the same pinned Yosys and nextpnr builds as the [reproduction guide](../docs/reproduce.md). The second command additionally requires Z3. Read the [summary](bounds.json), [primary choices](primary.csv), [new-family choices](followup.csv) and [independent audit](independent.json).

```sh
python -m scripts.check_space
python -m diagnostics.space --out .work/check-space
cmp diagnostics/bounds.json .work/check-space/bounds.json
```

The diagnostics are separate from the matched discovery budgets. The individual [site records](sites) include proof and rejection times. The [additional routes](routes) record their own costs. The model never reads these files.
