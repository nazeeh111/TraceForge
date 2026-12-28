"""Open the reserved test slice only with a checked, complete policy lock."""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
from collections import Counter
from pathlib import Path

from study.common import atomic, read, write
from study.grammar import families, validate
from study.import_llvm import parse_llvm
from traceforge.ir import digest, require

from .lock import ROOT, check

PANEL = ROOT / "data/panel.json"
LIMIT = 128
CACHE = Path(".work/reserved-llvm")
FUNC = re.compile(r"^define i(8|16|32) @([\w.]+)\(([^)]*)\) \{(.*?)^\}", re.M | re.S)


def fetch(manifest, name, checkout=None):
    meta = manifest["files"][name]
    require(
        re.fullmatch(r"llvm/test/Transforms/(?:InstSimplify|InstCombine)/[\w.-]+\.ll", name),
        "unexpected reserved path",
    )
    blob = meta["blob"]
    require(re.fullmatch("[0-9a-f]{40}", blob), "invalid blob identifier")
    local = CACHE / (blob + ".ll")
    if checkout:
        content = (checkout / name).read_bytes()
    elif local.exists():
        content = local.read_bytes()
    else:
        cmd = [
            "gh",
            "api",
            f"repos/llvm/llvm-project/git/blobs/{blob}",
            "-H",
            "Accept: application/vnd.github.raw+json",
        ]
        content = subprocess.run(cmd, timeout=180, capture_output=True, check=True).stdout
    actual = hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest()
    require(actual == blob and len(content) == meta["bytes"], "unverified bytes at " + name)
    if not checkout and not local.exists():
        atomic(local, content)
    return content


def extract(manifest, previous, get):
    protected = families([r for group in previous.values() for r in group])
    selected = {}
    funnel = {}
    for i, (name, meta) in enumerate(sorted(manifest["files"].items())):
        raw = get(name)
        text = raw.decode()
        info = {
            "blob": meta["blob"],
            "sha256": hashlib.sha256(raw).hexdigest(),
            "definitions": len(re.findall("^define ", text, re.M)),
            "parsed": 0,
            "earlier_family": [],
            "duplicate": [],
            "over_limit": [],
            "kept": [],
        }
        funnel[name] = info
        for m in FUNC.finditer(text):
            try:
                row = parse_llvm(f"f{i:03d}", m)
            except KeyError:
                continue
            if row is None:
                continue
            info["parsed"] += 1
            (key,) = families([row])
            if key in protected:
                info["earlier_family"].append(row["function"])
            elif key in selected:
                info["duplicate"].append(row["function"])
            else:
                row.update(
                    path=name,
                    line=text.count("\n", 0, m.start()) + 1,
                    family=key,
                    rank=hashlib.sha256(key.encode()).hexdigest(),
                )
                selected[key] = row
    ranked = sorted(selected.values(), key=lambda r: (r["rank"], r["design"]["name"]))
    totals = Counter()
    for i, row in enumerate(ranked):
        funnel[row["path"]]["kept" if i < LIMIT else "over_limit"].append(row["function"])
    for info in funnel.values():
        for k, v in info.items():
            if k in ("definitions", "parsed"):
                totals[k] += v
            elif isinstance(v, list):
                totals[k] += len(v)
    rows = ranked[:LIMIT]
    require(
        totals["parsed"]
        == sum(totals[k] for k in ("earlier_family", "duplicate", "kept", "over_limit")),
        "selection counts",
    )
    require(len(rows) == len(families(rows)) and not families(rows) & protected, "selection drift")
    validate(
        {
            "fit": previous["fit"],
            "discovery": previous["discovery"],
            "test": previous["screen"] + previous["confirmation"] + rows,
        }
    )
    return dict(
        files=funnel,
        counts=dict(totals),
        rows=rows,
        repeats=[r["design"]["name"] for r in rows[:24]],
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--local", type=Path, help="root of a checkout of the pinned llvm-project")
    opt = ap.parse_args()
    frozen = check()
    manifest = read(ROOT / "reserved.json")
    previous = {
        k: read("data/" + k + ".json")["rows"]
        for k in ("fit", "discovery", "screen", "confirmation")
    }
    data = extract(manifest, previous, lambda path: fetch(manifest, path, opt.local))
    output = dict(frozen=frozen, revision=manifest["revision"], **data)
    require(check() == frozen, "libraries changed while reading test sources")
    if PANEL.exists():
        require(digest(output) == digest(read(PANEL)), "changed panel")
    else:
        write(PANEL, output)
    print(len(data["files"]), "files", data["counts"], "repeats", len(data["repeats"]))


if __name__ == "__main__":
    main()
