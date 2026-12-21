"""The sampling maths behind the precision estimate (order.py): Cochran's sample size
and the Beta and beta-binomial quantiles, written out to keep scipy out of the container."""
from __future__ import annotations

from functools import lru_cache
from math import ceil, exp, lgamma, log
from statistics import NormalDist

import numpy as np


@lru_cache(maxsize=None)
def _z(confidence: float) -> float:
    """Two-sided normal critical value for *confidence*."""
    return NormalDist().inv_cdf(1 - (1 - confidence) / 2)


def review_target(n_total: int, confidence: float = 0.95,
                  margin: float = 0.10, p: float = 0.5) -> int:
    """Cochran's sample size for a proportion near *p* to within *margin* at *confidence*,
    from a pool of *n_total*."""
    if n_total <= 0:
        return 0
    z = _z(confidence)
    n0 = z * z * p * (1 - p) / (margin * margin)
    n = n0 / (1 + (n0 - 1) / n_total)            # finite-population correction
    return min(n_total, max(1, ceil(n)))


# --- Beta and beta-binomial distributions --------------------------------------

def _betacf(a: float, b: float, x: float) -> float:
    """Lentz's continued fraction for the regularised incomplete beta."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / (c if abs(c) > tiny else tiny)
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / (c if abs(c) > tiny else tiny)
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """The regularised incomplete beta function I_x(a, b), the Beta(a, b) CDF at *x*."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = lgamma(a + b) - lgamma(a) - lgamma(b)
    front = exp(lbeta + a * log(x) + b * log(1.0 - x))
    # The continued fraction converges fast only below the mean, so the upper tail is taken
    # by symmetry.
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def beta_quantile(a: float, b: float, q: float) -> float:
    """The *q* quantile of Beta(a, b), by bisection on betainc()."""
    lo, hi = 0.0, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if betainc(a, b, mid) < q:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def beta_binomial_quantiles(m: int, a: float, b: float,
                            probs: tuple[float, ...]) -> tuple[int, ...]:
    """The quantiles of BetaBinomial(m, a, b), the number of successes among *m* further
    trials when the rate is Beta(a, b): for each probability, the smallest count whose
    CDF reaches it. The mass function is built by its term ratio, so m can be large."""
    if m <= 0:
        return tuple(0 for _ in probs)
    x = np.arange(m, dtype=np.float64)
    log_ratio = (np.log(m - x) - np.log(x + 1.0)
                 + np.log(x + a) - np.log(m - 1.0 - x + b))
    log_pmf = np.concatenate(([0.0], np.cumsum(log_ratio)))
    pmf = np.exp(log_pmf - log_pmf.max())
    cdf = np.cumsum(pmf)
    cdf /= cdf[-1]
    return tuple(int(min(m, np.searchsorted(cdf, q, side="left"))) for q in probs)
