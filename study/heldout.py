"""Open the reserved sources only after the model and rule freeze."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

from traceforge.ir import require

from .common import read, write
from .freeze import check
from .grammar import families, validate
from .import_llvm import BASE, REV, family, parse_llvm

RESERVED = ("shl", "lshr", "ashr", "rem")
ROOT = Path(".work/confirmation")


def get(path):
    # Pinned upstream input only. Prefer a previously fetched, verified response.
    local = ROOT / Path(path).name
    info = local.with_suffix(".origin.json")
    url = f"repos/llvm/llvm-project/contents/{path}?ref={REV}"
    if local.exists() and info.exists():
        src = local.read_bytes()
        require(
            read(info) == {"url": url, "sha256": hashlib.sha256(src).hexdigest()}, "source drift"
        )
        return src
    p = subprocess.run(
        ["gh", "api", url, "-H", "Accept: application/vnd.github.raw+json"],
        capture_output=True,
        timeout=180,
    )
    if p.returncode and b"HTTP 404" in p.stderr:
        return None
    require(p.returncode == 0 and b"define " in p.stdout, "source fetch failed " + path)
    local.parent.mkdir(exist_ok=True, parents=True)
    local.write_bytes(p.stdout)
    write(info, {"url": url, "sha256": hashlib.sha256(p.stdout).hexdigest()})
    return p.stdout


def open_panel():
    locked = check()
    prior = read("data/screen.json")["rows"]
    training = read("data/fit.json")["rows"]
    search = read("data/discovery.json")["rows"]
    seen = families(prior + training + search)
    report = {}
    confirm = []
    for kind in RESERVED:
        path = f"{BASE}/{kind}.ll"
        src = get(path)
        if src is None:
            report[path] = {"status": "missing"}
            continue
        text = src.decode()
        defs = len(re.findall(r"^define ", text, re.M))
        parsed = 0
        overlaps = []
        for m in re.finditer(
            r"^define i(8|16|32) @([\w.]+)\(([^)]*)\) \{(.*?)^\}", text, re.M | re.S
        ):
            try:
                row = parse_llvm(kind, m)
            except KeyError:
                continue
            if row is None:
                continue
            parsed += 1
            if seen & families([row]):
                overlaps.append(row["function"])
                continue
            row["family"] = "llvm/" + family(row["design"]["outputs"]["out"])
            row["line"] = text.count("\n", 0, m.start()) + 1
            confirm.append(row)
        report[path] = {
            "status": "ok",
            "sha256": hashlib.sha256(src).hexdigest(),
            "definitions": defs,
            "parsed": parsed,
            "excluded": overlaps,
            "retained": parsed - len(overlaps),
        }
    validate({"fit": training, "discovery": search, "test": prior + confirm})
    obj = {"frozen": locked, "revision": REV, "files": report, "rows": confirm}
    dest = Path("data/confirmation.json")
    if dest.exists():
        require(read(dest) == json.loads(json.dumps(obj)), "changed confirmation data")
    else:
        write(dest, obj)
    print(
        {
            k: (v["status"], v.get("definitions"), v.get("parsed"), v.get("retained"))
            for k, v in report.items()
        }
    )


if __name__ == "__main__":
    open_panel()
