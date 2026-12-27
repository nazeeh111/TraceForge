"""Form the test panel in source order, retaining duplicates, ties and failures."""

from pathlib import Path

from traceforge.ir import Design

from .common import write
from .import_llvm import REV, extract, family


# Distinct consumers with multi-output and contextual opportunities. No training from these.
def applications():
    x, y, z = "abc"
    cases = [
        ("layer_mix", ("add", ("sub", ("add", x, y), ("or", x, y)), z), ("xor", x, z)),
        ("capacity", ("sub", x, ("and", x, y)), ("add", ("and", x, y), z)),
        (
            "tile_cost",
            ("add", ("or", x, ("xor", y, z)), ("and", x, ("xor", y, z))),
            ("or", y, z),
        ),
        ("auction", ("iflt", x, y, ("sub", ("or", x, y), x), z), ("iflt", x, y, y, x)),
        ("pixel_merge", ("xor", ("add", ("and", ("not", x), y), x), z), ("and", y, z)),
        ("counter_step", ("add", ("mul", x, 7), x), ("sub", y, z)),
        ("distance", ("iflt", x, y, ("sub", y, x), ("sub", x, y)), ("and", x, z)),
        ("window", ("add", x, ("shr", ("sub", y, x), 1)), ("xor", x, z)),
        ("pulse", ("add", ("xor", x, y), ("shl", ("and", x, y), 1)), ("sub", z, x)),
        ("threshold", ("iflt", x, y, z, x), ("iflt", y, z, x, y)),
        ("priority", ("or", ("and", x, y), ("and", ("not", x), z)), ("sub", x, y)),
        (
            "backlog",
            ("sub", ("add", x, ("xor", y, z)), ("and", x, ("xor", y, z))),
            ("xor", x, z),
        ),
    ]
    for i, (key, a, b) in enumerate(cases):
        d = Design(
            "app_" + key,
            8 if i % 2 == 0 else 16,
            i in (2, 3, 6, 9),
            tuple("abc"),
            (("result", a), ("status", b)),
            (),
        )
        yield {
            "origin": "authored-applications",
            "license": "MIT",
            "family": "app/" + key,
            "design": d.data(),
        }


def build(root, tranche="screen"):
    hashes, rows = extract(root)
    for row in rows:
        row["family"] = "llvm/" + family(row["design"]["outputs"]["out"])
    if tranche == "screen":
        rows.extend(applications())
    assert len(set(r["design"]["name"] for r in rows)) == len(rows)
    for r in rows:
        Design.read(r["design"])
    write(
        "data/" + tranche + ".json",
        {"revision": REV, "source_sha256": hashes, "rows": rows},
    )
    print(tranche, len(rows), len(set(r["family"] for r in rows)))


if __name__ == "__main__":
    import sys

    build(Path(sys.argv[1]))
