# Conditional arithmetic in 58 files

[Protocol](PROTOCOL.md) · [Pinned compiler](https://github.com/nazeeh111/TraceForge/commit/1a9408450fd9450493de9950da07442d2979c6ac) · [Every file](results.csv) · [Summary](summary.json) · [Full ledger](decisions.json.gz) · [Proof bundles](../proofs/rtl)

Each design had one trial. The original and candidate had to meet 50 MHz at fixed pins on an iCE40 HX8K CT256 for placement seeds 19, 7 and 43. A successful edit must use strictly fewer occupied logic cells on every pair, without increasing another reported resource. The mean includes all files. Unsupported inputs, failures, ties and missed targets receive zero. A blank area or frequency means the measurement was never made.

| Group | Files | Whole-module proofs | Smaller | Also beat unedited lowering | Mean area saved |
|---|---:|---:|---:|---:|---:|
| Development, including LLVM | 8 | 7 | 5 | 5 | 24.64% |
| RTL-OPT | 40 | 5 | 3 | 2 | 1.54% |
| Yosys fixtures | 10 | 2 | 2 | 2 | 5.50% |
| All | 58 | 14 | 10 | 9 | 5.41% |

The prospective test consisted of **all ten** opt_share fixtures in the selected Yosys revision. Their filenames were known. The implementation was pinned before fetching their contents. The 40-file inventory had been screened by a prior frontend. The development examples target specific mechanisms. Similar add/subtract patterns occur across repositories, so the combined mean describes this panel, with no claim of statistical independence or representativeness.

The seven constructed modules and the existing LLVM lowering are in [examples](../examples). The [RTL-OPT archive](rtlopt.json.gz) and [Yosys archive](yosys.json.gz) preserve unchanged text, Git blob IDs and SHA-256. See the [license notices](../notices/README.md). The ledger contains all attempts, including failures, wall times, controls and independent results. The proof jobs contain the accepted HDL, SAT and SMT obligations, registered wrapper, device netlist, pin constraints, configuration and placement reports. The two designated configuration checks additionally include extracted Verilog and sequential SAT proofs for every seed.

## What the control changed

For each winner, we also lowered the unedited graph through the same emit, map, verify and route steps. The four-bit divider went from 50 cells to 44. Without the edit it used 43. This is the one frozen acceptance that lost to the control. The newer rule export and reuse modes require a win against both. They are described in the [portable rule demonstration](../proofs/portable/README.md).

Only the LLVM winner used the model-origin disjoint-add template. Removing it left no proposal for that circuit. A correct use in packet_merge cost an extra cell. Other template results belong to the arithmetic search. See the [original training study](../docs/reproduce.md) for the separate controlled feedback experiment.

Fourteen candidates passed the whole-module checks. The eight-bit divider missed the original clock, two candidates grew and another tied. The 58 compiler jobs took 5,438.9 seconds summed over files, including 2,482.3 seconds on retained inputs. Control runs added 1,002.4 seconds and the ablation added 5.4 seconds. Jobs overlapped on a shared host. These are elapsed times, excluding the independent audit. The two largest unrolled dividers incurred solver timeouts. Read the per-file costs before extrapolating.

## Independent checks

Install the package from a full Git checkout as described in the [guide](../docs/rtl.md). Run from the repository root.

```sh
python -m rtl_study.publish
python -I scripts/check_rtl_job.py proofs/rtl/rtlopt-add_sub examples/rtl/rtl-opt/add_sub.v
python -I scripts/check_rtl_job.py proofs/rtl/example-interleaved examples/rtl/interleaved.sv
traceforge replay proofs/rtl/rtlopt-add_sub --source examples/rtl/rtl-opt/add_sub.v
```

The first command recomputes both summary files and validates all positive bundles. The independent script uses the supplied source, exposed producer wires and fresh Yosys and Yices checks. It checks the saved timing reports and configuration digests. Full replay repeats search, proofs, synthesis and routing with the matching toolchain. The compiler invocation does not run saved scripts. Run only trusted HDL with trusted tools.

To reproduce the original panel, the following command reads the pinned Python package directly from Git objects in a temporary directory. The working tree and active branch stay in place. Use the full history or fetch the pinned commit before starting.

```sh
python -m rtl_study.frozen .work/reproduction
```

Use `--section examples`, `--section rtlopt` or `--section yosys` to run a group or `--only rtlopt-add_sub` to run a single job. Rerunning with the same directory checks existing rows and skips completed ones. Preserve incomplete jobs and restart those in a new directory. The [runner](run.py) uses the fixed tools on PATH. The fixture archives are local.

## Post-evaluation changes

The [additional reports](post) have no effect on the table. The current frontend checks unreachable unknown defaults in exhaustive parallel multiplexers. It proved one additional exhaustive case safe to evaluate. The edit still failed the area test. Seven other files have reachable unknown defaults, with input witnesses. The revised search on the 16-bit divider stopped after a failed proof in 125.1 seconds, down from 660.7 seconds of mostly failed search. It kept the input both times. Three additional disjoint additions tied at 33, 45 and 26 cells for mailbox, lane_mix and coalesce respectively. The [affine follow-up](../proofs/portable/affine) avoided a redundant product for a tap that is already exact modulo four. That simpler RTL produced the same 106 routed cells on every seed.
