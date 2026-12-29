"""Run the preregistered build from its Git objects even when the installed CLI is newer."""

from __future__ import annotations

import runpy
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from . import pin


def main():
    with TemporaryDirectory(prefix="tf-frozen-") as tmp:
        archive = Path(tmp)
        files = subprocess.check_output(
            ["git", "ls-tree", "-r", "--name-only", pin.ENGINE, "src/traceforge_rtl"]
        ).decode()
        for rel in files.splitlines():
            target = archive / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(subprocess.check_output(["git", "show", f"{pin.ENGINE}:{rel}"]))
        sys.path.insert(0, str(archive / "src"))
        runpy.run_module("rtl_study.run", run_name="__main__")


if __name__ == "__main__":
    main()
