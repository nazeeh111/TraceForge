# Reproduce the experiment

All commands start at the repository root. Keep the released files intact. The reproduction commands below use new subdirectories of `.work`. The [fitting plan](../study/FIT.md) and [physical protocol](../study/PROTOCOL.md) specify the estimand, controls and fallback rules.

## Installation and the shortest independent check

Use Python 3.11 or newer for the standalone compiler. The recorded study used CPython 3.12 for learning and 3.13 for deployment on an ARM64 Mac. Put the required CAD executables on PATH. The measured suite was OSS CAD Suite for Darwin ARM64 dated 2026-10-25, including Z3 4.15.5, Yosys 0.70+219 and nextpnr-ice40 0.11.1-79. Independent checks also use iverilog, vvp, yices-sat, yices-smt2 and cvc5. [A route record](../results/routes/549460d96e2e1db60841ed85cbb449582017d6da7faa1b60870e2801e6113599.json) contains the exact build strings. Other builds may change placement or timing.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
python -m unittest discover -s tests -v
python scripts/replay.py .work/demo
python -I scripts/check_transfer.py .work/demo/transfer/result.v
(cd .work/demo/transfer && yosys -s check.ys)
```

A wheel install also works. The scripts and data are in the checkout. The wheel contains the compiler. The demonstration requires no PyTorch or network. Expect an eight-bit module named `llvm_add_add_and_xor`, a `replace` decision with 33 and 26 cells on the reference build, 65,536 passing simulations and two unsatisfiable discrepancy checks. Each exit status matters. For a direct check without installing the compiler, substitute `proofs/transfer/transfer/result.v` in the independent checker command.

## Audit archived decisions

```sh
python -I scripts/audit.py
python -I scripts/check_corpus.py
python -I scripts/check_feedback.py
python -I scripts/check_rules.py rules/*.json followup/rules/*.json --sources proofs/rules
python -m scripts.check_steps
python -m scripts.check_costs
python -m scripts.check_space
python -m study.freeze
```

* The standard-library accounting audit reads the frozen file digests, fit pairs, search logs, rule memberships, proof links, route measurements and 9,618 decision rows. It recomputes the all-design denominator, outcomes, costs and summary statistics.
* The split checker independently normalizes renamed inputs, commutative operand order, complements, unary negation and width changes. It checks the actual output trees as well as the recorded origins. The paper's count of 160 consumer families groups multi-output applications by case. The checker's distinct output trees are a separate leakage test.
* The feedback checker represents all 1,024 assignments as bits of Python integers. A ripple-carry adder and other bitwise circuits independently evaluate all queries, verify first refutations and prove minimum witness set sizes by checking smaller subsets.
* The cvc5 rule checker constructs fresh formulas from expressions. It checks two distinct inputs satisfy each guard and looks for a violation on any admissible assignment. Expect 130 source rules and 780 typed variants, with duplicates across libraries counted once.
* A separate cvc5 checker verifies the actual match, every precondition and the complete output transformation on all 62 primary and 17 follow-up steps. It gets the caller from the original cohort and computes the replacement from the serialized binding. The independent cost checker reconstructs recovery estimates from hits and timing blocks. Policies with no successful use receive no estimated payback.
* The freeze check hashes the training inputs, scripts, weights, proposals, rule libraries and proof data. It excludes the confirmation set that was opened later. The confirmation set records the freeze it followed.

### Optional LLVM source verification

Point the split checker to the InstCombine directory from [the pinned LLVM revision](https://github.com/llvm/llvm-project/tree/b2a99071d764f2f65aa5b4e0bac0e7fae0b8ba47/llvm/test/Transforms/InstCombine). It needs only add.ll, and.ll, mul.ll, or.ll, sub.ll, xor.ll, lshr.ll and rem.ll. It checks all eight file digests and independently reconstructs the named instructions of 169 functions. No optimization expectations are read into the expressions.

```sh
python -I scripts/check_corpus.py --llvm ../llvm-project/llvm/test/Transforms/InstCombine
```

## Repeat selection, proofs and routing

```sh
python -m study.recheck --only proofs
python -m study.recheck --only routes --workers 1
python -m integration.batch --root .work/native-repeat
```

The first two commands accept `--work .work/another-run` to start a fresh replay. They regenerate all selection decisions from the frozen rule lists, all 62 distinct step proofs and all 322 physical jobs. Results are checked against the originals, including the routed configuration hashes. Exact route replay requires the recorded builds. Changing hardware or CAD builds is a separate experiment. Physical runs can take hours. Rerun an interrupted command with its existing work path to validate and reuse completed jobs. A new directory forces a fresh run. For a recorded timeout during reproduction, use the same work path with `--retry-timeouts` for a serial job in a separate folder with an extended wall-clock allowance of 1,800 seconds. The first failure and its cost remain available. Neither a mismatch nor a failure in the published panel is eligible for this retry.

The last command evaluates the separate four-source [native pilot](../integration/PLAN.md), including all original outputs and three placements. The primary result excludes this pilot. The primary CLI and the pilot perform fresh verification on deployment.

The [reproduction records](../results/reproduction) include the 20 identical decoder refits, 10 identical tree refits, full discovery replay, 62 distinct step proofs and all 322 identical physical outcomes. One multiplier timed out twice on the shared host before the longer allowance reproduced its original 644 cells and 48.78 MHz. It still misses the 50 MHz target. Both failed verification runs are recorded separately from the main costs.

For an additional check of the registered logic behind these measurements, run `python -I scripts/check_mapped.py`. The [mapped-logic audit](mapped.md) describes independent SMT and decision-diagram verification.

## Regenerate training and discovery

Use the [study environment](../study/requirements.txt) only for the following steps. In a new environment install the compiler and the pinned CPU learning packages. From the project root run the following commands.

```sh
python -m pip install -r study/requirements.txt
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 MKL_NUM_THREADS=1
python -m scripts.check_feedback --training
python -m study.rebuild labels
python -m study.train --root .work/rebuild --arm witness --seed 11 --stop 96
python -m study.train --root .work/rebuild
python -m study.rebuild decoders
python -m study.rebuild trees
python -m study.rebuild search
```

`labels` reconstructs the generated datasets, the complete oracle log, the compact feedback masks and the train-only export. `study.train` trains against the verified frozen log. The example deliberately stops one fit at update 96, then restores the optimizer and weights and runs all 20 fits to 384 updates. The cursor records step, plan, losses, costs and state digest at updates 96, 192 and 288. Completed fits are verified before being reused. The `decoders` check compares the final tensors by file hash, the input plans and all 7,680 reported losses. The `trees` stage rebuilds ten data-only tree models.

`search` loads the published checkpoints so it can run by itself. The identical refit checks connect these weights to the fresh runs. Search recomputes all 36 policies' offered choices, refutations, selections, rule proofs and output libraries. It checks compressed log and library digests, with timing fields excluded from equality. Byte identity may depend on Python, numerical libraries, compression format and hardware. Report any difference before using a repeated result. The first pretraining step of AutoResearch-X is outside this study. [The starting tensors](../study/start/decoder.safetensors) are included.

### Study chronology

| Checkpoint | Evidence |
|---|---|
| [Protocol](https://github.com/nazeeh111/TraceForge/tree/6512d89079e1751df68f6208a328fe0b6f183d55) | Decision rule, original panel plan and three placement seeds |
| [Split and starter](https://github.com/nazeeh111/TraceForge/tree/23837a935acd4bc860b98e6de955b09e03e15a19) | Generated train and discovery families, screen, actions and model |
| [Matched study](https://github.com/nazeeh111/TraceForge/tree/a05501ae87319f087eb5465444be7b7c7d8448ea) | Loss, pairings, budgets and the known label counts before fits |
| [Library freeze](https://github.com/nazeeh111/TraceForge/tree/19ef0efe1bfcf6eee306b9f52f2550e163f4f4a6) | All policies before optimized test scoring and reserved-source access |
| [Measured evaluation](https://github.com/nazeeh111/TraceForge/tree/5530874528ccd858f325f7e8307dbaf9094e7956) | Optimized routes, decisions, rechecks, timing samples and native pilot |

### Costs and scoring

[Detailed records](../results/designs.csv.gz) include one row per method, design and routing seed. The 42 methods consist of 36 policies, the empty library and five expert-plus-structured combinations. There are 181 main placements per method and 48 extra placements on 24 named designs. [Summary rows](../results/summary.csv) include both CPU and wall seconds. [Discovery reports](../results/search) separate labeling and fitting, proposing and trying candidates, and certifying proposed source rules. Inference time is a component of the proposal interval. Adding it again would double-count it.

[Paired estimates](../results/analysis.json) average per-seed ratios over five matched runs. The main endpoint is the mean percentage cell saving with every non-win counted as zero. The recovery comparison divides total discovery CPU by the median positive CPU saved per profitable reuse, rounded up. It gives a warm decoder the discovery task directly. This generous baseline omits model startup. Both paths still pay verification and routing. The [timing samples](../results/recovery.json) include per-block variation. Repeated placements and shared proof jobs are charged in full to each consumer. Summing policy totals would overstate actual machine time.

The [exhaustive diagnostic](../diagnostics/README.md) verifies the measured limit of single-step selection. Its extra candidates, proofs and 22 route jobs are separate from the comparison budgets. The [second experiment](../followup/README.md) describes the randomized disagreement treatment, new freeze and 128 prospective cases. Its 9,152 decisions and costs are reported separately. The [primary replay records](../results/reproduction) also retain the pre-refit freeze hash and times. Read the [data transfer contract](trajectories.md) before using the train-only trajectories. The [paper](../paper/README.md) and [offline report](../viewer/README.md) have separate build instructions.
