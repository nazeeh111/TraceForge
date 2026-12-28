"""Select files from directory metadata alone. Never read candidate source bodies here."""

import argparse
import json
import re
from pathlib import Path

from study.common import read, sha, write
from study.import_llvm import BASE, REV

PATH = Path("followup/reserved.json")
FILTER = re.compile(
    r"(add|and|sub|or|xor|mul|rem|neg|not|shift|shl|lshr|ashr|distribute|reassociate|"
    r"demorgan|andorxor|addsub|negate|bitwise|subnuw|addnegneg|orxor)(?:[0-9]+|[-_].*)?\.ll",
    flags=re.I,
)


def reserve(folder):
    folders = dict(line.split() for line in (folder / "trees.tsv").read_text().splitlines())
    previous = {BASE + "/" + s for s in read("data/screen.json")["source_sha256"]}
    previous |= set(read("data/confirmation.json")["files"])
    files = {}
    for scope in sorted(folders):
        text = (folder / (scope + "-full.tsv")).read_text()
        for line in text.splitlines():
            name, blob, length = line.split("\t")
            path = f"llvm/test/Transforms/{scope}/{name}"
            if FILTER.fullmatch(name) and path not in previous:
                files[path] = {"blob": blob, "bytes": int(length)}
    assert len(files) == 140
    lock = {
        "repo": "llvm/llvm-project",
        "revision": REV,
        "license": "Apache-2.0 WITH LLVM-exception",
        "trees": folders,
        "files": dict(sorted(files.items())),
        "primary": sha("results/frozen.json"),
        "confirmation": sha("data/confirmation.json"),
    }
    if PATH.exists():
        assert read(PATH) == lock
    else:
        write(PATH, lock)
    print(json.dumps({"sources": len(files), "digest": sha(PATH)}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("metadata", type=Path)
    reserve(ap.parse_args().metadata)
