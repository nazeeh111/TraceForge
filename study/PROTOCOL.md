# Frozen questions and decision rule

## Objective

Can the *values* in formal failures help a small pretrained model propose more useful reusable integer rewrites per unit of CPU? Pair runs by model seed. Primary comparison is the structured arm against **both** successful examples and binary feedback. The unit of reuse is a proved pattern with at least one strict, independently reverified saving at the target clock. Count one per pattern, regardless of the number of instantiations. Also report distinct designs improved, all-design mean percentage saving, and total cells saved. Count failures, uncertainty, unsupported matches, ties and regressions as zero. Never drop a design for lack of a clock path.

## Separation

* The byte decoder starts from the same AutoResearch-X final-00-baseline LUT checkpoint. Only generated training expressions and training queries supply gradients. Group renamed, commuted and re-width variants. Keep circuit source repositories and their derivatives on one side of the fitting boundary. Generate and seal the split before fitting.
* Discovery uses a different grammar of two-operand cones. It may share operations with training and local motifs with test consumers. Freeze all checkpoints and rule lists before scoring. No test feedback, online candidate generation or model inference in the consumer compiler.
* The screen comprises every accepted source in the six named LLVM InstCombine files at the revision in data/screen.json and 12 hand-authored applications. The author inspected source expressions. It is held out of fitting but exposed to the author. Count whole designs including commuted variants, also aggregate families. Do not infer sample independence.
* Additional source confirmation uses the same importer on the previously unopened LLVM InstCombine files shl.ll, lshr.ll, ashr.ll, and rem.ll at the same revision. Fetch only after model and rule freeze. Report missing files and the complete inclusion funnel. Remove any confirmatory family already in the screen or fitting corpus before measurement and report the exclusions. All LLVM files belong to the test split. No claim of transfer from one hardware repository to an unseen population of RTL projects.

## Physical endpoint

Use Yosys synth_ice40 and nextpnr-ice40 HX8K CT256. Register all inputs and outputs, one thread, 50 MHz, automatic I/O placement, routing seed 19. Use occupied ICESTORM_LC including wrapper logic after optimization. Require a measured register clock path and both designs meeting 50 MHz. Compare each transformed design against its own original using the same tool versions and settings. For original area A and accepted area B, report 100(A-B)/A. Reject a nonpositive difference. No re-ranking on test. Re-run the 24 names in study/measure.py CONFIRM with placement seeds 7 and 43. Report whether the main winners survive both checks. No substitution of routes or seeds after observing outcomes.

## Comparisons and cost

Use equal starting tensors, training queries, training step counts, tensor sizes, optimizer schedule, action bank, bounded proposal slots, verifier and deployment policy for all feedback arms. Report actual CPU including failed attempts, separately from elapsed time. Compare against unchanged Yosys, fixed expert rules, cost-ordered enumeration, simulation-guided enumeration, and learned alternatives. Remove learned rules while keeping the same physical compiler. Report CPU to learn and discover per successful pattern, inclusive of misses. Contrast a new search with a library hit using the same verification gate. Divide total up-front CPU by positive per-hit CPU avoided, rounding up. Report no finite recovery if repeated search costs no more. Do not convert FPGA area to CPU money. Retain original inputs on any uncertainty.

The detailed fitting plan and split hashes are fixed in the next checkpoint before training. Physical baseline measurements may begin first. Route caches contain only the same deterministic implementation task and are charged at full cost when reused. No paid compute.
