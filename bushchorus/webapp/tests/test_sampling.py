"""Review sample-size targets and precision statistics."""
from __future__ import annotations

import pytest

from webapp import sampling


def test_large_pool_caps_near_96_at_95pct_10margin():
    # n0 = 1.96^2 * 0.25 / 0.1^2 = 96.04 at 95% and +/-10%.
    assert sampling.review_target(47_000) == 96
    assert sampling.review_target(2_000) == 92
    assert sampling.review_target(1_000) == 88


def test_finite_population_correction_shrinks_small_pools():
    assert sampling.review_target(500) == 81
    assert sampling.review_target(250) == 70


def test_small_pool_still_gets_fpc_reduction():
    # 96.04 / (1 + 95.04 / 33) = 24.75, rounded up to 25.
    assert sampling.review_target(33) == 25


def test_tiny_pool_is_review_all():
    # 96.04 / (1 + 95.04 / 10) = 9.14, rounded up to 10, the whole pool.
    assert sampling.review_target(10) == 10
    assert sampling.review_target(1) == 1


def test_empty_pool_is_zero():
    assert sampling.review_target(0) == 0
    assert sampling.review_target(-5) == 0


def test_tighter_margin_needs_more():
    # n0 = 384.15 at +/-5%, four times the +/-10% figure.
    assert sampling.review_target(47_000, margin=0.05) == 382
    assert sampling.review_target(47_000, margin=0.05) > sampling.review_target(47_000)


def test_lower_confidence_needs_fewer():
    # z = 1.645 at 90%, so n0 = 67.64.
    assert sampling.review_target(47_000, confidence=0.90) == 68
    assert (sampling.review_target(2_000, confidence=0.90)
            < sampling.review_target(2_000, confidence=0.95))


@pytest.mark.parametrize("n", [10, 100, 1_000, 50_000])
def test_target_never_exceeds_pool(n):
    assert sampling.review_target(n) <= n
