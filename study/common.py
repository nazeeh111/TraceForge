"""Deterministic files, short durable checkpoints and inclusive CPU clocks."""

import hashlib
import json
import os
import resource
import time
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def stamp(paths):
    return {str(p): sha(p) for p in sorted(map(Path, paths))}


def read(p):
    return json.loads(Path(p).read_text())


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    with tmp.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def write(p, obj):
    atomic(p, (json.dumps(obj, indent=2, allow_nan=False) + "\n").encode())


def cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return time.process_time() + usage.ru_utime + usage.ru_stime


class Clock:
    def __init__(self):
        self.t = time.perf_counter()
        self.c = cpu()

    def elapsed(self):
        return {
            "cpu_s": round(cpu() - self.c, 7),
            "wall_s": round(time.perf_counter() - self.t, 7),
        }
