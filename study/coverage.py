"""Frozen reader coverage on the 40 RTL-OPT originals. No upstream code is executed."""

from __future__ import annotations

import argparse
import hashlib
import re
import tarfile
from pathlib import Path

from traceforge.frontend import load_input
from traceforge.ir import require

from .common import write
from .freeze import check

REV = "25e4bbe052f02fde7f34eb8c3e37a7656e7dce20"
REPO = "hkust-zhiyao/RTL-OPT"


def audit(archive):
    locked = check()
    rows = []
    with tarfile.open(archive, "r:gz") as tf:
        for entry in tf:
            if not entry.isfile():
                continue
            path = entry.name.split("/", 1)[-1]
            m = re.fullmatch(r"benchmark/([^/]+)/\1\.(?:v|sv)", path)
            if not m or m[1].endswith("_ref"):
                continue
            require(
                entry.name.startswith("hkust-zhiyao-RTL-OPT-" + REV[:7] + "/"), "wrong revision"
            )
            raw = tf.extractfile(entry).read()
            rec = dict(path=path, sha256=hashlib.sha256(raw).hexdigest())
            try:
                d, _ = load_input(raw, "v")
                rec.update(status="parsed", name=d.name, width=d.width)
            except (ValueError, KeyError, TypeError, RecursionError) as e:
                reason = str(e)
                if isinstance(e, UnicodeError):
                    reason = "non-ASCII text"
                if reason.startswith("invalid literal for int"):
                    reason = "nonliteral range"
                if reason.startswith("unsupported token"):
                    reason = "unsupported token"
                rec.update(status="keep", reason=reason)
            rows.append(rec)
    require(len(rows) == len({r["path"] for r in rows}) == 40, "unexpected archive inventory")
    return {
        "repo": REPO,
        "revision": REV,
        "license": "MIT",
        "frozen": locked,
        "parsed": sum(r["status"] == "parsed" for r in rows),
        "total": len(rows),
        "rows": sorted(rows, key=lambda r: r["path"]),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("tar", type=Path)
    result = audit(ap.parse_args().tar)
    write("results/coverage.json", result)
    print(result["parsed"], "/", result["total"])
