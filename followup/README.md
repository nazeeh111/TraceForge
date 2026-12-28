# A prospective test of witness selection

After the first study, we asked whether the first counterexample systematically left incorrect choices unchallenged. We [locked the question and file list](https://github.com/nazeeh111/TraceForge/tree/26c146a32713e9155d4d2e3b3f8ba6cf55b4977e/followup) before rerunning training. We [froze all five treatments](https://github.com/nazeeh111/TraceForge/tree/75be1210f67c0fef2b180a2522024581f51de0e1/followup) before opening any of the 140 reserved LLVM bodies. These are new families in the same upstream repository. This comparison has its own costs and denominator.

## What changed

* **First witness** chooses the smallest legal input pair that refutes the proposed action. **Random witness** draws one input uniformly from the set of legal disagreements with that action. Both use the same failed query IDs, target values at the returned inputs, elimination rule, network, budget and final-step policy. In the files these conditions are called `witness` and `uniform`.
* **Random input**, called `random`, samples any legal input per failed query, even if the failed action happens to be correct there. The original binary failures remain negative. The two other controls use only successes or pass/fail feedback.
* The matched follow-up charged every arm for preparing the common masks. Over 25 decoder fits we drew the same inputs to each minibatch within a seed. The 20 repeated control checkpoints, recorded losses, discovery choices and libraries matched the originals exactly. Independent checks reconstructed all 24,313 new draws. The search logs retain all 1,188 proposals per decoder.

## What transferred?

Across 25 matched decoder runs there were 76 proved attempts on the main placements. Sixty-six failed the strict area test, and ten had no usable clock measurement. All five feedback conditions tied at zero on both useful patterns per CPU second and all-design area. No profitable decoder match was available for a recovery timing estimate. The 15 original designs with no clock path remain in the denominator. Full enumeration and both tree-based methods also yielded zero.

Only a fixed expert rule improved [and_sub](https://github.com/llvm/llvm-project/blob/b2a99071d764f2f65aa5b4e0bac0e7fae0b8ba47/llvm/test/Transforms/InstCombine/and-sub-combine.ll#L4). Its operands are `a & 15` and `a & 3`. The latter's set bits form a subset of the former's, so no borrow occurs. Replacing subtraction with XOR saved 8 of 14 cells on seeds 19, 7 and 43, worth 0.446% averaged across 128 designs. Adding each first-witness or random-witness library to the expert library gave the same gain. The original split excluded plain subtraction roots from discovery because three authored applications have such status outputs. The fixed expert library had no discovery-source restriction. This difference matters when interpreting the gap.

## How much do witnesses tell the learner?

The [retrospective diagnostic](../results/feedback-diagnostic.json) independently evaluated all 32 actions at every legal row of every training circuit. These extra labels were excluded from training. A wrong survivor is an incorrect action that the feedback never ruled out. There were 64,834 wrong circuit–action pairs. First witnesses left 1,286 of them, random legal examples left three and the [random witness treatment](results/mask-audit.json) left one. A policy still has to discover rules that match consumers and save physical resources.

The full training action bank lacks a correct answer on 1,470 of 2,048 parents. The first witness mask left 547 such parents with a penalty that favors only wrong actions. Random legal examples left three such parents, random disagreements left one. The penalty vanishes when feedback rules out every action, or when it rules out none. A parent with no correct answer can still receive a nonzero penalty if the mask is incomplete. The paper derives the expected survivor count from overlaps of the disagreement sets. The mean under repeated sampling is conditional on the existing queries and circuit bank.

## Source and evidence boundary

The [selection ledger](data/panel.json) identifies every source by path, revision, size in the manifest and hashes. Of 5,402 functions, 340 passed the importer. Fifty overlapped prior output families and 87 repeated an earlier family within the new slice. Of 203 survivors, the fixed hash order selected 128. The first 24 also received placement seeds 7 and 43. These cases do not increase the denominator. The [summary](results/summary.csv), [per-design records](results/designs.csv.gz), [paired analysis](results/analysis.json) and [cost recovery samples](results/recovery.json) report the new experiment separately.

## Recheck

Use the [installation guide](../docs/reproduce.md) from the repository root. These audit commands use the included data. The first command needs the installed compiler. The site checker requires cvc5. None requires PyTorch.

```sh
python -m followup.lock
python -m scripts.analyze_feedback
python -m scripts.check_uniform
python -m scripts.check_steps
python -m scripts.check_followup
python -m scripts.check_costs
```

To check all upstream bytes again, run `python -m followup.sources` with GitHub CLI access. This uses content-addressed blobs from [the manifest](reserved.json), verifies them, then recomputes selection. To avoid network requests use `--local PATH` with the root of a matching LLVM checkout. When the blob cache exists, `python -m scripts.check_followup --originals .work/reserved-llvm` separately reconstructs each selected function. All LLVM inputs remain in the test partition. [Terms](../notices/LLVM.txt) apply to the derivatives.

To redo measured stages, use a fresh work directory. The first two commands require the [study packages](../study/requirements.txt). The third reads the released frozen policies, regardless of the contents of the new fit directory. This prevents an accidental new evaluation with changed weights. The final timing command uses the frozen study logs and checkpoints.

```sh
python -m followup.refit --root .work/other-fits
python -m followup.search --root .work/other-fits
python -m followup.evaluate --root .work/other-routes --workers 1
python -m followup.recovery --out .work/other-recovery.json
```

A repeated command checks and reuses completed jobs in the chosen directory. Hash equality is meaningful in the recorded environment. Timing values vary with other work on a shared host.
