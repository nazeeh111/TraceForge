#!/usr/bin/env python3
"""Build the independent TeX source bundle and compile only its extracted bytes."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(out, bundle, archive=None):
    out.mkdir(parents=True, exist_ok=True)
    inputs = Path("paper/main.tex").read_bytes()
    if archive is None:
        archive = out / "datapath-rewrites-source.zip"
        with ZipFile(archive, "w") as z:
            entry = ZipInfo("main.tex", (2026, 12, 28, 0, 0, 0))
            entry.external_attr = 0o100644 << 16
            z.writestr(entry, inputs, compress_type=ZIP_DEFLATED)
    with TemporaryDirectory() as temp:
        sandbox = Path(temp)
        with ZipFile(archive) as z:
            require(z.namelist() == ["main.tex"] and z.testzip() is None, "bad source archive")
            require(z.read("main.tex") == inputs, "source mismatch")
            z.extract("main.tex", sandbox)
        if shutil.which("tectonic"):
            command = ["tectonic", "--untrusted", "--keep-logs"]
            if bundle:
                command += ["--only-cached", "-b", str(Path(bundle).resolve())]
            steps = [command + ["main.tex"]]
        else:
            steps = [
                [
                    "pdflatex",
                    "-halt-on-error",
                    "-interaction=nonstopmode",
                    "-no-shell-escape",
                    "main.tex",
                ]
            ] * 3
        env = {**os.environ, "TZ": "UTC", "SOURCE_DATE_EPOCH": "1798416000"}
        for step in steps:
            subprocess.run(step, cwd=sandbox, env=env, check=True, timeout=180)
        log = (sandbox / "main.log").read_text(errors="replace")
        require(
            not re.search(
                r"Overfull \\[hv]box|undefined references|undefined citations|Missing character|LaTeX Warning:",
                log,
                re.I,
            ),
            "TeX warnings in final pass",
        )
        pdf = out / "datapath-rewrites.pdf"
        shutil.copyfile(sandbox / "main.pdf", pdf)
        receipt = {
            "source_sha256": sha(archive),
            "tex_sha256": sha(sandbox / "main.tex"),
            "pdf_sha256": sha(pdf),
            "engine": steps[0][0],
            "compiled_from": ["main.tex"],
        }
        if shutil.which("pdfinfo"):
            info = subprocess.check_output(["pdfinfo", str(pdf)], text=True)
            receipt["pages"] = int(re.search(r"Pages:\s+(\d+)", info)[1])
            require(receipt["pages"] == 13, "unexpected pagination")
        (out / "paper.json").write_text(json.dumps(receipt, indent=2) + "\n")
        print(receipt)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=Path("output/pdf"))
    ap.add_argument("--bundle", default=os.environ.get("TECTONIC_LOCAL_BUNDLE"))
    ap.add_argument(
        "--archive", type=Path, help="compile an existing source ZIP after checking its contents"
    )
    args = ap.parse_args()
    build(args.out, args.bundle, args.archive)
