"""Bounded proposals on the unit cube. Only evaluate() can produce observations."""

import math

import numpy as np


def expected_improvement(points, scores, candidates):
    """Fixed length scale GP with Gaussian kernel and a numerical nugget."""
    x, y = np.asarray(points), np.asarray(scores)
    y = (y - y.mean()) / max(y.std(), 1e-12)

    def kernel(a, b):
        return np.exp(-np.sum((a[:, None] - b) ** 2, axis=2) / (2 * 0.30**2))

    chol = np.linalg.cholesky(kernel(x, x) + 1e-8 * np.eye(len(x)))
    v = np.linalg.solve(chol, kernel(x, candidates))
    mu = v.T @ np.linalg.solve(chol, y)
    sd = np.sqrt(np.maximum(1 - np.sum(v * v, axis=0), 1e-15))
    gain = y.min() - mu
    z = gain / sd
    cdf = np.array([0.5 * math.erfc(-a / math.sqrt(2)) for a in z])
    return gain * cdf + sd * np.exp(-z * z / 2) / math.sqrt(2 * math.pi)


def morris(evaluate, d, paths, rng):
    effects = [[] for _ in range(d)]
    for _ in range(paths):
        signs = rng.choice([-1, 1], size=d)
        x = rng.integers(0, 2, size=d) / 3 + (signs < 0) * 2 / 3
        previous = evaluate(x.copy())["residuals"]
        for i in rng.permutation(d):
            step = signs[i] * 2 / 3
            x[i] = np.clip(x[i] + step, 0, 1)
            current = evaluate(x.copy())["residuals"]
            effects[i].append((np.array(current) - previous) / step)
            previous = current
    return np.mean(np.abs(effects), axis=1).tolist()


def search(method, start, evaluate, history, remaining, notes):
    d = len(start)
    rng = np.random.default_rng(42)
    if method == "auto":
        method = (
            "scalar"
            if d == 1
            else ("morris" if d >= 4 and remaining() >= 2 * (d + 1) + 1 else "gp")
        )
    notes["method"] = method
    if method == "morris":
        paths = min(4, remaining() // (d + 1))
        if paths < 2:
            notes["screening"] = "insufficient trajectories"
            return
        effects = morris(evaluate, d, paths, rng)
        notes.update(mu_star=effects, trajectories=paths)
        active = np.argsort(np.max(effects, axis=1))[-min(3, d) :]
        notes["active"] = active.tolist()
        method = "gp"
    else:
        active = np.arange(d)
    if method == "gp":
        while remaining():
            trials = rng.random((1024, d))
            frozen = np.setdiff1d(np.arange(d), active)
            best = min(history, key=lambda h: h["J"])
            trials[:, frozen] = np.array(best["x"])[frozen]
            ei = expected_improvement([h["x"] for h in history], [h["J"] for h in history], trials)
            before = len(history)
            evaluate(trials[ei.argmax()])
            if len(history) == before:
                break
        return
    if method == "oat":
        for i in range(d):
            for end in (0.0, 1.0):
                x = list(start)
                x[i] = end
                evaluate(x)
        return
    if method == "grid":
        notes["grid"] = np.linspace(0, 1, remaining()).tolist()
        for x in notes["grid"]:
            evaluate([float(x)])
        return
    try:
        from scipy.optimize import brentq, least_squares, minimize_scalar
    except ImportError:
        notes["fallback"] = "SciPy unavailable"
        return search("gp", start, evaluate, history, remaining, notes)
    if method == "least_squares":
        least_squares(
            lambda x: evaluate(x)["residuals"],
            start,
            bounds=(0, 1),
            diff_step=0.01,
            max_nfev=remaining() + 1,
        )
        return
    notes["method"] = "endpoints"
    left, right = evaluate([0.0]), evaluate([1.0])
    if len(left["residuals"]) == 1 and left["residuals"][0] * right["residuals"][0] < 0:
        notes["method"] = "brent"
        brentq(lambda x: evaluate([x])["residuals"][0], 0, 1)
    else:
        notes["method"] = "bounded_scalar"
        minimize_scalar(lambda x: evaluate([x])["J"], bounds=(0, 1), method="bounded")


def posterior(grid, measurement_sd, discrepancy_sd):
    """Discrete uniform prior on a predeclared grid, independent Gaussian errors."""
    variance = measurement_sd**2 + discrepancy_sd**2
    log_weights = np.array([-sum(v * v for v in h["errors"]) / (2 * variance) for h in grid])
    weights = np.exp(log_weights - log_weights.max())
    return (weights / weights.sum()).tolist()
