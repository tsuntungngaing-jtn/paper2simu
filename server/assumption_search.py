"""Deterministic bounded proposals from comparable, evaluated native checkpoints."""

import math
from decimal import Decimal
from itertools import pairwise

from .science_review import number


def loss(scores):
    residuals = {}
    for name, s in scores.items():
        if s["status"] not in ("PASS", "FAIL"):
            raise ValueError("missing metric cannot be fitted")
        scale = (
            number(s["abs_tol"])
            if s["mode"] == "absolute"
            else abs(number(s["reference"])) * Decimal("0.15")
        )
        residuals[name] = str((number(s["actual"]) - number(s["reference"])) / scale)
    if not residuals:
        raise ValueError("empty targets")
    return residuals


def retain(best, trial):
    from .numerical_verification import supported
    if not supported(trial):
        return False
    if best is None:
        return True
    old, new = best["residuals"], trial["residuals"]
    if old.keys() != new.keys():
        raise ValueError("different targets")
    if any(abs(Decimal(old[k])) < 1 <= abs(Decimal(new[k])) for k in old):
        return False

    def rank(r):
        a = [abs(Decimal(v)) for v in r.values()]
        return max(a), sum(a)

    return rank(new) < rank(old)


def propose(bounds, history, best):
    """Try a signed bracket, then OAT endpoints, then bisect around the incumbent."""
    center = best["point"]
    seen = [r["point"] for r in history]
    worst = max(best["residuals"], key=lambda k: abs(Decimal(best["residuals"][k])))
    options = []
    for name, (lo, hi) in sorted(bounds.items()):
        line = [
            r
            for r in history
            if "residuals" in r and all(r["point"][k] == v for k, v in center.items() if k != name)
        ]
        line.sort(key=lambda r: r["point"][name])

        def add(priority, value, method, name=name, lo=lo, hi=hi):
            point = {**center, name: value}
            if math.isfinite(value) and lo <= value <= hi and point not in seen:
                options.append((priority, name, value, point, method))

        for a, b in pairwise(line):
            left, right = a["point"][name], b["point"][name]
            ra, rb = Decimal(a["residuals"][worst]), Decimal(b["residuals"][worst])
            if ra * rb < 0:
                ratio = ra / (ra - rb)
                if Decimal("0.1") <= ratio <= Decimal("0.9"):
                    add(
                        0,
                        float(number(left) + (number(right) - number(left)) * ratio),
                        "bracket_secant",
                    )
                add(1, left / 2 + right / 2, "bracket_bisection")
        add(2, lo, "oat_lower")
        add(2, hi, "oat_upper")
        for a, b in pairwise(line):
            left, right = a["point"][name], b["point"][name]
            if center[name] in (left, right):
                add(
                    3 - 0.5 * (right - left) / (hi - lo),
                    left / 2 + right / 2,
                    "local_bisection",
                )
    if options:
        _, _, _, point, method = min(options, key=lambda o: o[:3])
        return point, method
    return None, "EXHAUSTED"


def choose_pool(pool, history, proposal, bounds):
    unused = [p for p in pool if not any(r["point"] == p for r in history)]
    if not unused:
        return None

    def distance(p):
        return sum(
            ((p[k] - proposal[k]) / (hi - lo)) ** 2 for k, (lo, hi) in bounds.items()
        )

    return min(unused, key=distance)
