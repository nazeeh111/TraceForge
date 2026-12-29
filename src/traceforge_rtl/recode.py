"""Infer an exact narrow encoding of a variable multiplier operand.

Fit y = M * extend(y[offset +: bits]) + C modulo 2^W. A distinguishing
visible coefficient refines the fit. No encoding is used on sample evidence.
"""

from __future__ import annotations

from math import gcd

from .logic import all_of, bv, extract, neq, resize


def field(value, start, width, sign):
    n = (value >> start) & ((1 << width) - 1)
    return n - (1 << width) if sign and n >= 1 << (width - 1) else n


def regress(values, w, start, k, sign):
    """Intersect power-of-two residue classes for the slope, then fit the bias."""
    modulus = 1 << w
    x0 = field(values[0], start, k, sign)
    scale, period = 0, 1
    for n in values[1:]:
        dx, dy = field(n, start, k, sign) - x0, n - values[0]
        d = gcd(dx, modulus)
        if dy % d:
            return None
        step = modulus // d
        if step > period:
            candidate = ((dy // d) * pow(dx // d, -1, step)) % step
            if candidate % period != scale:
                return None
            scale, period = candidate, step
        elif (scale * dx - dy) % modulus:
            return None
    if scale >= period // 2:
        scale -= period
    bias = (values[0] - scale * x0) % modulus
    if bias >= modulus // 2:
        bias -= modulus
    return scale, bias


def predict(v, w, spec):
    start, k, sign, m, c = spec
    base = resize(extract(v, start + k - 1, start), k, w, sign)
    return f"(bvadd (bvmul {bv(m, w)} {base}) {bv(c, w)})"


def score(spec):
    start, k, sign, m, c = spec

    # Canonical signed-digit weight cheaply favors shifts and sparse adds.
    def terms(n):
        n = abs(n)
        return ((n * 3) ^ n).bit_count()

    return k + terms(m) + terms(c) + int(bool(c)), k, sign, start, abs(c), abs(m)


def infer(f, tools, visible, name, w, native_width, samples):
    if native_width < 4 or len(samples) < 3:
        return None
    values = sorted(samples)
    for _ in range(6):
        ideas = []
        # Both ends and the interior are eligible. Limit work on large operators.
        for k in range(1, native_width):
            if len(values) > 1 << k:
                continue
            offsets = range(native_width - k + 1) if native_width <= 20 else (0, native_width - k)
            for start in offsets:
                for sign in (False, True):
                    fit = regress(values, w, start, k, sign)
                    if fit is not None and fit[0] and not (fit == (1, 0) and start == 0):
                        ideas.append([start, k, sign, *fit])
        if not ideas:
            return None
        ideas.sort(key=score)
        # Batch a few alternative hypotheses. The first exact fit wins.
        queries = [all_of([visible, neq(name, predict(name, w, spec))]) for spec in ideas[:12]]
        results = f.check(tools, queries)
        if "unsat" in results:
            return ideas[results.index("unsat")]
        witness = f.model(tools, queries[0], {"coefficient": name})["coefficient"]
        if witness in values:
            return None
        values.append(witness)
        values.sort()
    return None
