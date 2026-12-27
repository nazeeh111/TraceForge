# Training-only handoff

[These 243 trajectories](../data/trajectories.jsonl.gz) are the fit problems with at least one of 12 successful verifier queries. They contain 263 proved choices and the refutations from those same problems. For the full distribution, including **1,805 problems with no sampled success**, use [all feedback](../data/feedback.jsonl.gz) joined by task name to [fit](../data/fit.json). Never train from discovery, screen, confirmation, rule libraries or routed outcomes if evaluating this split.

Check the export from the project root with standard Python.

    python3 scripts/check_feedback.py

In the study environment, use "python -m scripts.check_feedback --training" to compare directly with the training tensors. The checker uses a ripple carry equation on Python bit sets. It exhausts all 1,024 inputs for every training problem, checks the first lexicographic refutation of each failed query and proves that no smaller subset of the offered inputs restores the same mask. The release process separately checks every successful query with Z3.

## Contents

Each gzipped JSON line has partition "fit". The source gives two five-bit operands x and y, the operation tree for output o, a legal-input conjunction, unsigned order and modular overflow. The queries index the [32 replacements](../data/bank.json) from zero. A null refutation means equality on every legal input. Otherwise inputs, expected, actual and xor describe one checked mismatch. The proved field gives the rule with its original preconditions. These are equivalences and do not certify area. Multiple replacements may be equivalent under a guard.

For a Boolean circuit writer, keep all bits and derived states of one parent in the same split. Encode the ten address bits as x followed by y, most significant first. Row number is 32 times x plus y. Project output bits jointly using the parent's legal rows. Reject a candidate whose complete decoded output disagrees on any checked row. Propagate a word-level rejection to another candidate only if that candidate is also wrong on a concrete row. A bad completion alone does not establish that its first gate was wrong. The action IDs index word expressions and require translation for a gate decoder.

## Compact feedback

The [compact rows](../data/cover.jsonl.gz) retain positive and negative query bitmaps. Each point is a triple of x, y and expected output. Start with the negative bitmap. For each point, set the bit of every replacement with a different output. This exactly reconstructs the witness training mask from the full log. It cannot reconstruct all original witness values. The minimal subset is computed separately per parent by exhaustive subset search, with the known pass/fail labels fixed. The [receipt](../results/cover.json) compares identically encoded records before and after removal of redundant triples. This is a post-collection storage and replay experiment. It saves no queries during discovery.
