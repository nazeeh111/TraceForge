"""Optimize an ordinary Verilog file or install the native Yosys pass."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

from .common import Tools, dump, require
from .pipeline import FAILURES, optimize, replay


def build(target):
    require(not target.exists() and not target.is_symlink(), "plugin output already exists")
    compiler = os.environ.get("CXX") or shutil.which("clang++") or "c++"
    with tempfile.TemporaryDirectory(prefix="tf-build-") as directory:
        root = Path(directory)
        tools = Tools(root)
        shutil.copyfile(Path(__file__).with_name("traceforge.cc"), root / "traceforge.cc")
        tools.call(
            [
                "yosys-config",
                "--exec",
                compiler,
                "--cxxflags",
                "--ldflags",
                "-shared",
                "traceforge.cc",
                "-o",
                "traceforge.so",
                "--libs",
            ]
        )
        log = tools.call(
            ["yosys", "-QT", "-m", str(root / "traceforge.so"), "-p", "help traceforge"]
        )
        require("traceforge.changed" in log, "Yosys did not register the pass")
        with target.open("xb") as f:
            f.write((root / "traceforge.so").read_bytes())
    print(f"Loaded and verified {target.resolve()}")


def parser(internal=False):
    ap = argparse.ArgumentParser(
        prog="traceforge",
        description=__doc__,
        epilog="The word compiler also supports prove, optimize, check and forge. Use COMMAND --help.",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    cli = sub.add_parser("rtl", help="optimize a self-contained .v or .sv module")
    cli.add_argument("source", type=Path)
    cli.add_argument(
        "--result-only",
        action="store_true",
        help="with -o, discard the proof directory after verifying the output",
    )
    cli.add_argument(
        "-o", "--output", type=Path, help="also write a new standalone file, or - for stdout"
    )
    cli.add_argument("--json", action="store_true", help="print the full report")
    plugin = sub.add_parser("plugin", help="build and load-check a Yosys plugin for this system")
    plugin.add_argument("-o", "--output", type=Path, default=Path("traceforge.so"))
    parsers = [cli]
    if internal:
        native = sub.add_parser("_pass")
        native.add_argument("source", type=Path)
        native.add_argument("winner", type=Path)
        parsers.append(native)
    for p in parsers:
        p.add_argument("--top", help="select the top module when the source has more than one root")
        p.add_argument(
            "--out", type=Path, help="new job directory for proofs, result and placement reports"
        )
        p.add_argument(
            "--mhz",
            type=int,
            default=50,
            help="required clock for both implementations (default 50)",
        )
        p.add_argument(
            "--seeds", default="19", help="comma-separated placement seeds, e.g. 19,7,43"
        )
        p.add_argument(
            "--tries",
            type=int,
            default=3,
            help="stop after this many proposals or the first verified gain",
        )
        p.add_argument(
            "--timeout", type=int, default=600, help="maximum seconds per tool invocation"
        )
        p.add_argument(
            "--inspect", action="store_true", help="prove proposals only, leave design unchanged"
        )
        p.add_argument(
            "--readback",
            action="store_true",
            help="also verify every routed candidate configuration",
        )
        p.add_argument(
            "--no-learned", action="store_true", help="disable the frozen disjoint-add rule"
        )
        p.add_argument("--reuse", type=Path, help="apply only rules from a portable file or job")
        p.add_argument(
            "--distill",
            action="store_true",
            help="require a win over an unedited round trip, then export rules.json",
        )
        p.add_argument("--quiet", action="store_true")
    rb = sub.add_parser("replay", help="rebuild and verify a saved RTL job from source")
    rb.add_argument("job", type=Path)
    rb.add_argument("--source", type=Path, help="also match these original bytes")
    rb.add_argument(
        "--proof-only",
        action="store_true",
        help="repeat rule, site and whole proofs without routing",
    )
    return ap


def describe(report, out):
    lines = []
    if report["decision"] == "replace":
        a, b = report["before"][0], report["after"][0]
        lines.append(
            f"{report['top']}   {a['cells']} → {b['cells']} logic cells   "
            f"{report['gain_pct']:.1f}% saved   {report['mhz']} MHz   "
            f"{len(report['seeds'])} placement(s)"
        )
        for site in report["attempts"][report["accepted"]]["sites"]:
            lines.append(f"  {site['rule']} at {site['location']}   {site['guard']}")
            if site["keep_low"]:
                lines.append(f"  Kept the low {site['keep_low']} bits on every input")
        if "control" in report:
            row = report["attempts"][report["accepted"]]
            lines.append(f"  {row['gain_over_control_pct']:.1f}% smaller than unedited lowering")
        if report.get("distill"):
            lines.append("  Exported rules.json")
        if report["readback"]:
            lines.append("  Verified extracted FPGA logic on every placement.")
    else:
        lines.append("Original kept. " + report["reason"])
    if report.get("counterexamples"):
        ex = report["counterexamples"][0]
        inputs = ", ".join(f"{name}={n}" for name, n in ex["inputs"].items())
        name, delta = next(iter(ex["mismatches"].items()))
        lines.append(
            f"  Full-word shortcut fails for {inputs}. {name} would change from "
            f"{delta['original']} to {delta['shortcut']}."
        )
    if out:
        lines.append(f"Saved {out / ('result.' + report['kind'])} and {out / 'report.html'}")
    return "\n".join(lines)


def run(args):
    native = args.cmd == "_pass"
    require(native or args.source.suffix.lower() in {".v", ".sv"}, "expected a .v or .sv file")
    output = None if native else args.output
    if output is not None and output != Path("-"):
        require(
            not output.is_symlink() and not output.exists(),
            "refusing to overwrite an output or source",
        )
    require(
        native or output != Path("-") or not args.json, "choose either Verilog or JSON on stdout"
    )
    transient = native or args.result_only
    if not native and transient:
        require(
            output is not None and args.out is None and not args.distill and not args.inspect,
            "--result-only needs -o and cannot export a job, rules or inspection",
        )
    raw = args.source.read_bytes()
    with tempfile.TemporaryDirectory(prefix="tf-pass-") as tmp:
        out = args.out
        if out is None:
            if transient:
                out = Path(tmp) / "job"
            else:
                base = Path(args.source.stem + ".traceforge")
                out = base
                index = 1
                while out.exists() or out.is_symlink():
                    index += 1
                    out = Path(f"{base}-{index}")
        notify = None if args.quiet else lambda s: print("  " + s, file=sys.stderr, flush=True)
        report = optimize(
            raw,
            out,
            kind="il" if native else "v",
            top=args.top,
            mhz=args.mhz,
            seeds=[int(s) for s in args.seeds.split(",")],
            tries=args.tries,
            timeout=args.timeout,
            verify_bitmap=args.readback,
            inspect=args.inspect,
            learned=not args.no_learned,
            distill=args.distill,
            library=args.reuse,
            notify=notify,
        )
        if native:
            if report["decision"] == "replace":
                with args.winner.open("xb") as f:
                    f.write((out / "result.il").read_bytes())
        elif output is not None:
            if output == Path("-"):
                sys.stdout.buffer.write((out / "result.v").read_bytes())
            elif output.resolve() != (out / "result.v").resolve():
                with output.open("xb") as f:
                    f.write((out / "result.v").read_bytes())
        if not native and args.json:
            print(dump(report), end="")
        elif not args.quiet:
            print(describe(report, out if args.out or not transient else None), file=sys.stderr)
        if report["decision"] != "replace" and (native or not args.inspect):
            return 2
        return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in {"optimize", "check", "prove", "forge"}:
        from traceforge.cli import main as legacy

        return legacy(argv)
    if argv and argv[0].lower().endswith((".v", ".sv")):
        argv.insert(0, "rtl")
    ap = parser(argv[:1] == ["_pass"])
    args = ap.parse_args(argv)
    try:
        if args.cmd == "plugin":
            build(args.output)
        elif args.cmd == "replay":
            print(
                dump(
                    replay(
                        args.job,
                        source=args.source,
                        route_again=not args.proof_only,
                        notify=lambda s: print(s, file=sys.stderr, flush=True),
                    )
                ),
                end="",
            )
        else:
            return run(args)
    except FAILURES as exc:
        print(f"traceforge: {exc}", file=sys.stderr)
        return 1
    return 0
