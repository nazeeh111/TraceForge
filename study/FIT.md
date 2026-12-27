# Matched study plan

This supplements [the physical protocol](PROTOCOL.md). The data partition and initial tensors are at 23837a9. The shared verifier log was collected before these optimization settings were sealed. The log's overall class counts are known. No arm has been fit yet.

## Units and exclusions

Use the five-bit source programs as word-level circuits with two inputs and one output. Enumerate every legal pair from the 1,024 possible raw inputs. Retain the first lexicographic mismatch with the target output, proposed output and XOR mask. Replay failures through scalar arithmetic and check every exposed success with Z3. Counterexamples describe refutations, never additional preconditions.

Generate 2,048 random syntax trees with four to seven operations for fitting. Cross operators and operand forms separately to create discovery tasks. Before training, remove discovery roots matching any screened output and remove fitting roots matching either split. Identify families by recursively sorting commutative operands, minimizing over all renamings and erasing word width. Normalize complement and unary negation first. Repeated guard variants of one expression stay together. Local subexpressions and operations may recur across partitions. Freeze the same membership rules for the post-freeze confirmation, excluding overlaps with all earlier partitions. These are tests of portability within a small domain.

## Intervention

Use one AutoResearch-X two-block SiLU decoder from the public RTL experiment. Start every run from its 70,656 learned parameters, train them all, and read 32 action logits from output indices 64 through 95 at the final byte. Encode the domain identifier and prefix expression in 24 bytes. No test target values enter training. Draw the same 12 of 32 distinct candidate actions per fit expression for every arm. The 24,576 calls yielded 263 verified labels on 243 problems.

The positive term is mean negative log probability of the successful actions, zero if none. Add 0.35 times the negative log probability mass of actions outside the negative set. When all actions are eliminated the second term is zero. Only that set changes.

| Arm | Negative set |
|---|---|
| success | empty |
| binary | only failed queries |
| witness | every action contradicted by a returned counterexample |
| random | failed queries plus actions contradicted by one uniform legal input per failure |

Build all four masks together and charge the full preparation cost to each. Every arm processes the same tensor shapes, batches, start and update count, including rows carrying zero loss. Pair seeds 11, 23, 37, 53 and 71 by identical shuffles. Shuffle arm execution order within each seed. Use a single CPU thread, AdamW at 0.0015, weight decay 0.01, betas 0.9 and 0.99, global norm clipping at 1, 384 updates, batch 64. Checkpoint model and optimizer every 96 updates. Use final checkpoints with no validation-based selection. The comparison fixes operations, not elapsed seconds. Report realized CPU and wall times.

## Search and transfer

Give each policy three ordered proposals per discovery problem. Retain all attempts, including redundant and invalid ones. Require a change of syntax and a strictly smaller search cost (sum of the compiler's structural weights). Select the cheapest fully equivalent proposal in the three, breaking ties by action ID. Validate it at the source type and independently at widths 8, 16 and 32 in each signedness. Only a proved instance can enter the library. Log width-specific failures. Use the same checks for the learned and enumerated controls. Compare fixed expert rules, cost enumeration at three and all 32 actions, bounded simulation-guided search, the original unfitted decoder, and tree ensembles trained from logged outcomes. Give extra controls their actual costs and identify different budgets.

Freeze all learned parameters, rankings and rule lists before inspecting any optimized test result. Use one deterministic replacement per design, chosen by greatest structural saving among applicable matches with stable tie-breaking. Select no second candidate after physical rejection. Rebuild full-design proofs and evaluate fixed-timing savings. Share identical computation across methods only with full charges per consumer. The primary removal replaces the entire learned-only library with an empty list. Also compare expert plus learned against expert alone.

Use equal weight per design on the full panel. Show screen and new-source results separately. Report each seed and paired differences, including observed ranges. A superiority claim requires a positive gain over both learning controls in useful patterns per discovery CPU and nonnegative change in mean physical savings on each seed, with robust evidence after accounting for the small number of paired seeds. Treat small or unstable differences as inconclusive. No post hoc choice of the best seed. The example library defaults to witness seed 11 regardless of its rank. If a different seed or arm supplies a clearer illustration, label the choice explicitly.
