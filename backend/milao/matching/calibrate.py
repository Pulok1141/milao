"""Fit the scoring model, then choose how sure is sure enough.

The threshold is not picked by hand. On labelled data the model never trained
on, we lower it step by step and stop at the first step where we can no longer
show, at 95% confidence, that wrong automatic matches stay under the target.
Testing in a fixed order and stopping at the first failure keeps the 95% valid
without a correction for testing many thresholds.

An average can hide bad guesses behind thousands of easy matches, so there is a
second rule: even the least certain accepted matches, taken alone, must be right
95% of the time. Whichever rule stops first decides.

The promise holds for data that resembles the calibration data. If customers
start behaving differently, recalibrate; `milao benchmark` shows what happens
when that is ignored.
"""

import math

import numpy as np
from scipy.stats import beta

from .matcher import FEATURES, Model, Pair

WEAKEST_COUNT = 300
WEAKEST_MAX_ERROR = 0.05

# From strictest to loosest, evenly spaced in log-odds.
THRESHOLDS = [1 / (1 + math.exp(-x)) for x in np.arange(9.0, -4.01, -0.1)]


def fit(pairs: list[Pair], labels: list[bool], l2: float = 1.0) -> Model:
    """Logistic regression by Newton's method."""
    x = np.array([p.features for p in pairs])
    x = np.hstack([x, np.ones((len(x), 1))])
    y = np.array(labels, dtype=float)
    penalty = np.diag([l2] * len(FEATURES) + [0.0])
    w = np.zeros(x.shape[1])
    for _ in range(50):
        p = 1 / (1 + np.exp(-np.clip(x @ w, -35, 35)))
        gradient = x.T @ (p - y) + penalty @ w
        hessian = (x * (p * (1 - p))[:, None]).T @ x + penalty + 1e-9 * np.eye(len(w))
        step = np.linalg.solve(hessian, gradient)
        w -= step
        if np.abs(step).max() < 1e-8:
            break
    return Model([round(float(v), 6) for v in w[:-1]], round(float(w[-1]), 6))


def upper_bound(errors: int, total: int, confidence: float = 0.95) -> float:
    """Clopper-Pearson: the true error rate is below this, at `confidence`."""
    if total == 0 or errors >= total:
        return 1.0
    return float(beta.ppf(confidence, errors + 1, total - errors))


def choose_threshold(
    outcomes: list[tuple[float, bool]], target: float, confidence: float = 0.95
) -> tuple[float, dict]:
    """`outcomes` holds (confidence, was it correct) for each proposed match."""
    best, meta = 1.01, {"accepted": 0, "errors": 0, "error_bound": None}
    ranked = sorted(outcomes, reverse=True)
    for threshold in THRESHOLDS:
        accepted = [ok for score, ok in ranked if score >= threshold]
        if upper_bound(0, len(accepted), confidence) > target:
            # Too few samples to prove the target even with no errors. Skipping
            # looks only at the count, never at the errors, so it costs nothing.
            continue
        errors = accepted.count(False)
        bound = upper_bound(errors, len(accepted), confidence)
        weakest = accepted[-WEAKEST_COUNT:]
        if bound > target or weakest.count(False) > WEAKEST_MAX_ERROR * len(weakest):
            break
        best = threshold
        meta = {"accepted": len(accepted), "errors": errors, "error_bound": round(bound, 6)}
    return best, {**meta, "target": target, "confidence": confidence, "proposed": len(outcomes)}
