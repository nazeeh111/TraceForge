"""Bounded tool invocations and data interchange. No generated shell commands."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path


class Refuse(ValueError):
    """The transaction cannot be certified under the requested contract."""


def require(condition, reason):
    if not condition:
        raise Refuse(reason)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def dump(obj):
    return json.dumps(obj, allow_nan=False, indent=2) + "\n"


def read(path):
    def unique(pairs):
        data = dict(pairs)
        require(len(data) == len(pairs), "duplicate JSON field")
        return data

    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def identifier(name):
    require(
        isinstance(name, str) and re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9$]*", name),
        "unsupported identifier",
    )
    return name


class Tools:
    def __init__(self, root: Path, timeout=600):
        self.root = root
        self.timeout = timeout
        self.costs = []

    def call(self, argv, *, stdin=None, limit=None, codes=(0,)):
        start = time.monotonic()
        tool = Path(argv[0]).name
        entry = dict(tool=tool, status="failed")
        try:
            with tempfile.TemporaryDirectory(prefix="tf-home-") as home:
                result = subprocess.run(
                    argv,
                    cwd=self.root,
                    text=True,
                    errors="replace",
                    input=stdin,
                    timeout=min(self.timeout, limit or self.timeout),
                    env={**os.environ, "LC_ALL": "C", "PYTHONHASHSEED": "0", "HOME": home},
                    capture_output=True,
                )
            if result.returncode not in codes:
                tail = (result.stderr or result.stdout).strip()[-650:]
                raise Refuse(f"{tool} returned {result.returncode}. {tail}")
            entry["status"] = "ok"
            return result.stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise Refuse(f"{tool} unavailable or timed out. {str(exc)[:220]}") from exc
        finally:
            entry["seconds"] = round(time.monotonic() - start, 4)
            self.costs.append(entry)

    def yosys(self, script):
        return self.call(["yosys", "-QT", "-p", script])
