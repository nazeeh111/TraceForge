"""Reconstruct the sampled counterexample treatment with independent truth circuits.

Run as python -m scripts.check_uniform in the checkout. This uses no model imports.
"""

import hashlib
import json
import random
from pathlib import Path

from scripts.analyze_feedback import ALL, LOGIC, eliminated, truths
from scripts.check_feedback import N, W, check, read, rows, value


def audit(root=Path("followup")):
    stream = random.Random(271828)
    panel = read("data/fit.json")["rows"]
    log = rows("data/feedback.jsonl.gz")
    transcript = root / "data/uniform.jsonl.gz"
    preparation = read(root / "results/prepare.json")["labels"]
    check(
        hashlib.sha256(transcript.read_bytes()).hexdigest() == preparation["log"], "sample digest"
    )
    sample = rows(transcript)
    counts = 0
    wrong = 0
    impossible = 0
    partial = 0
    full = 0
    masks = []
    for task, history, events in zip(panel, log, sample, strict=True):
        d = task["design"]
        check(d["name"] == events["id"] == history["task"], "source mismatch")
        _, goal, bad = truths(d)
        failures = [q["action"] for q in history["queries"] if q["refutation"] is not None]
        negatives = 0
        for a, event in zip(failures, events["failures"], strict=True):
            choices = [i for i in range(N) if (bad[a] >> i) & 1]
            index = stream.choice(choices)
            want, got = value(goal, index), value(LOGIC[a], index)
            check(
                event
                == dict(
                    action=a,
                    inputs=dict(x=index >> W, y=index % 32),
                    expected=want,
                    actual=got,
                    xor=want ^ got,
                )
                and want != got,
                "counterexample sample disagrees",
            )
            negatives |= eliminated(bad, index)
            counts += 1
        wrong += sum(bool(v) and not ((negatives >> a) & 1) for a, v in enumerate(bad))
        impossible += int(all(bad))
        partial += int(all(bad) and 0 < negatives < ALL)
        full += int(negatives == ALL)
        masks.append([bool((negatives >> i) & 1) for i in range(32)])
    digest = hashlib.sha256(json.dumps(masks, separators=(",", ":")).encode()).hexdigest()
    check(digest == preparation["mask_digest"]["uniform"], "mask mismatch")
    check(
        counts == 24313 and full == preparation["all_eliminated"]["uniform"], "changed population"
    )
    return dict(
        draws=counts,
        wrong_remaining=wrong,
        mask_sha256=digest,
        without_correct_action=impossible,
        wrong_only_penalty=partial,
        all_eliminated=full,
    )


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))
