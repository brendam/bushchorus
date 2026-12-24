"""order.py: the window hash, the two-stage plan, the estimate and the class frame."""
from __future__ import annotations

import math
from datetime import date

import numpy as np
import pytest

from webapp import db, order, reviews, sampling, settings
from webapp.tests._helpers import LOC_1, LOC_2

from .conftest import make_store

config = settings.config

MAGPIE = "Gymnorhina tibicen"
WREN = "Malurus cyaneus"

A, L, U, R = 1, 2, 3, 4          # verdict codes


def codes(*vs: int) -> np.ndarray:
    return np.array(vs, dtype=np.int8)


# --- The window hash --------------------------------------------------------------

def test_window_u_is_deterministic_in_unit_interval_and_salted():
    u = order.window_u("s", LOC_1, "f.WAV", 39.0, 42.0)
    assert 0.0 <= u < 1.0
    assert u == order.window_u("s", LOC_1, "f.WAV", 39.0, 42.0)
    assert u != order.window_u("t", LOC_1, "f.WAV", 39.0, 42.0)
    assert u != order.window_u("s", LOC_1, "f.WAV", 42.0, 45.0)


def test_two_detections_of_one_cell_share_a_number():
    """A 3 s window and the 5 s window whose centre falls in it hash alike, so one listen
    sits at the same point of both detectors' orders."""
    three = order.window_u("s", LOC_1, "f.WAV", 39.0, 42.0)
    five = order.window_u("s", LOC_1, "f.WAV", 38.0, 43.0)
    assert three == five
    assert order.window_u("s", LOC_1, "f.WAV", 36.0, 39.0) != three


def test_window_numbers_look_uniform():
    us = [order.window_u("s", LOC_1, "f.WAV", 3.0 * i, 3.0 * i + 3) for i in range(4000)]
    assert abs(np.mean(us) - 0.5) < 0.02
    assert abs(np.std(us) - math.sqrt(1 / 12)) < 0.01


# --- Beta and beta-binomial maths (sampling.py) ---------------------------------

def test_betainc_known_values():
    assert sampling.betainc(1, 1, 0.3) == pytest.approx(0.3)
    assert sampling.betainc(2, 3, 0.5) == pytest.approx(0.6875)
    assert sampling.betainc(0.5, 0.5, 0.5) == pytest.approx(0.5)
    assert sampling.betainc(20.5, 0.5, 0.999) == pytest.approx(0.840461, abs=1e-6)
    assert sampling.betainc(3, 2, 0.0) == 0.0 and sampling.betainc(3, 2, 1.0) == 1.0


def test_beta_quantile_inverts_the_cdf():
    for a, b, q in ((2, 3, 0.6875), (0.5, 20.5, 0.975), (20.5, 0.5, 0.1), (5, 5, 0.5)):
        x = sampling.beta_quantile(a, b, q)
        assert sampling.betainc(a, b, x) == pytest.approx(q, abs=1e-9)
    assert sampling.beta_quantile(5, 5, 0.5) == pytest.approx(0.5)


def _bb_pmf(m, a, b, x):
    return math.exp(math.lgamma(m + 1) - math.lgamma(x + 1) - math.lgamma(m - x + 1)
                    + math.lgamma(x + a) + math.lgamma(m - x + b) - math.lgamma(m + a + b)
                    - (math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)))


@pytest.mark.parametrize("m,a,b", [(10, 0.5, 20.5), (37, 3.5, 2.5), (500, 20.5, 0.5)])
def test_beta_binomial_quantiles_match_the_direct_mass_function(m, a, b):
    cdf = np.cumsum([_bb_pmf(m, a, b, x) for x in range(m + 1)])
    want = tuple(int(np.searchsorted(cdf, q)) for q in (0.025, 0.5, 0.975))
    assert sampling.beta_binomial_quantiles(m, a, b, (0.025, 0.5, 0.975)) == want


def test_beta_binomial_quantiles_of_no_trials_are_zero():
    assert sampling.beta_binomial_quantiles(0, 0.5, 0.5, (0.025, 0.975)) == (0, 0)


def test_review_target_takes_a_planning_rate():
    assert sampling.review_target(100_000, 0.95, 0.10) == 96
    assert sampling.review_target(100_000, 0.95, 0.10, p=0.1) < 40
    assert sampling.review_target(100_000, 0.95, 0.10, p=0.9) == \
        sampling.review_target(100_000, 0.95, 0.10, p=0.1)
    assert sampling.review_target(30, 0.95, 0.10, p=0.5) == 24


# --- The planning rate and total ------------------------------------------------

def test_planning_rate_is_one_half_when_the_pilot_cannot_rule_it_out():
    assert order.planning_rate(10, 20) == 0.5
    assert order.planning_rate(8, 20) == 0.5


def test_planning_rate_moves_an_extreme_pilot_towards_one_half():
    low = order.planning_rate(0, 20)
    assert 0.03 < low < 0.10
    high = order.planning_rate(20, 20)
    assert high == pytest.approx(1 - low)
    assert 0.1 < order.planning_rate(2, 20) < 0.3


def test_plan_total_is_never_under_the_pilot_and_caps_at_the_pool():
    assert order.plan_total(0, 20, 10_000, 0.10, 0.95) >= 20
    assert order.plan_total(10, 20, 10_000, 0.10, 0.95) == 96
    assert order.plan_total(10, 20, 1_000, 0.10, 0.95) == 88
    # Cochran's correction leaves a small pool short of a census: 21 of 25.
    assert order.plan_total(10, 20, 25, 0.10, 0.95) == 21
    assert order.plan_total(20, 20, 25, 0.10, 0.95) == 20


# --- The estimate ---------------------------------------------------------------

def test_run_length_stops_at_the_first_unverified_clip():
    assert order.run_length(np.array([True, True, False, True])) == 2
    assert order.run_length(np.array([False, True])) == 0
    assert order.run_length(np.array([True, True])) == 2
    assert order.run_length(np.zeros(0, dtype=bool)) == 0


def test_estimate_is_none_before_the_run_has_a_clip():
    assert order.estimate_pool(codes(0, A, A, 0), 0.95) is None
    assert order.estimate_pool(codes(), 0.95) is None


def test_estimate_counts_known_clips_at_their_value_and_the_run_for_the_rest():
    # Run of 4 with 3 correct; one verified clip beyond the run (correct); 5 unverified.
    c = codes(A, L, R, A, 0, 0, A, 0, 0, 0)
    e = order.estimate_pool(c, 0.95)
    assert e is not None
    assert (e.run, e.run_good, e.verified, e.verified_good, e.unverified) == (4, 3, 5, 4, 5)
    assert e.point == pytest.approx((4 + 5 * 3 / 4) / 10)
    assert e.lower == pytest.approx((3 + 5 * 2 / 4) / 10)       # accept only
    assert e.upper == e.point                                    # no uncertain
    assert 4 / 10 <= e.ci_low <= e.point <= e.ci_high <= 9 / 10


def test_a_census_is_exact():
    e = order.estimate_pool(codes(A, R, A, U), 0.95)
    assert e is not None
    assert e.ci_low == e.ci_high == e.point == 0.5
    assert e.upper == 0.75 and e.lower == 0.5


def test_interval_narrows_as_the_run_grows_and_widens_with_unverified_share():
    small = order.estimate_pool(codes(*([A] * 10), *([0] * 990)), 0.95)
    large = order.estimate_pool(codes(*([A] * 50), *([0] * 950)), 0.95)
    assert small and large
    assert large.half_width < small.half_width
    # A pool half verified has a far narrower interval than the same run over 1000 clips.
    half = order.estimate_pool(codes(*([A] * 10), *([0] * 10)), 0.95)
    assert half and half.half_width < small.half_width


def test_zero_of_twenty_bounds_a_pool_near_twelve_percent():
    e = order.estimate_pool(codes(*([R] * 20), *([0] * 980)), 0.95)
    assert e is not None
    assert e.point == 0.0
    assert 0.09 < e.ci_high < 0.13


# --- The two-stage rule ---------------------------------------------------------

def _plan(c, pilot=20):
    return order.plan_pool(c, pilot, 0.10, 0.95)


def test_a_pool_no_bigger_than_the_pilot_is_a_census():
    p = _plan(codes(*([0] * 15)))
    assert p.stage == "census" and p.census and p.total == 15 and p.more_needed == 15
    p = _plan(codes(*([A] * 15)))
    assert p.stage == "finished" and p.census and p.more_needed == 0


def test_the_pilot_stage_counts_the_unverified_in_the_first_twenty():
    c = codes(*([A] * 7), 0, A, *([0] * 991))
    p = _plan(c)
    assert p.stage == "pilot" and p.total == 20 and p.run == 7
    assert p.more_needed == 20 - 8          # the known clip at position 8 needs no listen
    assert p.verified == 8


def test_a_mixed_pilot_plans_the_cochran_total_and_the_sample_stage_follows():
    c = codes(*([A] * 10), *([R] * 10), *([0] * 980))
    p = _plan(c)
    assert p.stage == "sample" and p.total == 88 and p.more_needed == 68
    # Known clips anywhere in the prefix cut the count without advancing the run.
    c[80] = A
    p2 = _plan(c)
    assert p2.run == 20 and p2.more_needed == 67
    c[95] = A                                # beyond the prefix: known, not needed
    assert _plan(c).more_needed == 67


def test_a_junk_pilot_finishes_quickly_with_its_bound_shown():
    """Twenty rejects plan a short total; verifying it reaches finished, whatever the
    interval then is, after one top-up at most."""
    c = codes(*([R] * 20), *([0] * 980))
    p = _plan(c)
    assert p.stage in ("sample", "top-up") and 20 < p.total < 40
    c[: p.total] = R
    p = _plan(c)
    if p.stage == "top-up":
        assert p.total > 20
        c[: p.total] = R
        p = _plan(c)
    assert p.stage == "finished"
    e = order.estimate_pool(c, 0.95)
    assert e is not None and e.ci_high < 0.12


def test_a_mixed_pool_at_its_total_finishes_when_the_interval_is_inside_the_margin():
    c = codes(*([A, R] * 48), *([0] * 904))        # 96 verified at 50%
    p = _plan(c)
    e = order.estimate_pool(c, 0.95)
    assert e is not None
    assert p.stage == ("finished" if e.half_width <= 0.10 else "top-up")
    assert p.run == 96


def test_a_cleared_verdict_reopens_the_run():
    c = codes(*([A] * 30), *([0] * 70))
    assert _plan(c).run == 30
    c[3] = 0
    p = _plan(c)
    assert p.run == 3 and p.stage == "pilot" and p.more_needed == 1


def test_a_small_pool_above_the_pilot_is_sampled_not_censused():
    c = codes(*([A] * 10), *([R] * 10), *([0] * 20))      # N = 40, mixed pilot
    p = _plan(c)
    assert p.stage == "sample" and p.total == 29 and not p.census and p.more_needed == 9
    c[:29] = [A, R] * 14 + [A]
    p = _plan(c)
    assert p.stage in ("finished", "top-up") and p.run == 29


# --- Periods -----------------------------------------------------------------------

def test_split_periods_starts_a_new_run_after_the_gap():
    days = [date(2024, 6, 3), date(2024, 6, 10), date(2024, 7, 11),
            date(2024, 9, 12), date(2024, 9, 22), date(2024, 10, 15)]
    assert order.split_periods(days, 14) == [
        (date(2024, 6, 3), date(2024, 6, 10)), (date(2024, 7, 11), date(2024, 7, 11)),
        (date(2024, 9, 12), date(2024, 9, 22)), (date(2024, 10, 15), date(2024, 10, 15))]
    assert order.split_periods(days, 40) == [
        (date(2024, 6, 3), date(2024, 7, 11)), (date(2024, 9, 12), date(2024, 10, 15))]
    assert order.split_periods([], 14) == []


def test_period_label_forms():
    assert order.period_label(date(2024, 6, 3), date(2024, 7, 11)) == "3 Jun–11 Jul 2024"
    assert order.period_label(date(2024, 12, 20), date(2025, 1, 4)) == "20 Dec 2024–4 Jan 2025"
    assert order.period_label(date(2024, 9, 12), date(2024, 9, 12)) == "12 Sep 2024"


def test_period_label_uses_no_platform_only_date_codes():
    class PortableDate(date):
        def strftime(self, fmt):
            assert "%-" not in fmt and "%#" not in fmt
            return super().strftime(fmt)
    a, b, c = PortableDate(2024, 6, 3), PortableDate(2024, 7, 11), PortableDate(2025, 1, 4)
    assert order.period_label(a, a) == "3 Jun 2024"
    assert order.period_label(a, b) == "3 Jun–11 Jul 2024"
    assert order.period_label(b, c) == "11 Jul 2024–4 Jan 2025"


# --- The class frame and a reviewer's state ------------------------------------

# Magpie rows per detector. Perch f1@10 overlaps birds f1@11 (co); perch f1@20 is alone;
# birds f1@11 and f1@23 pair up with perch; f2 and f3 rows are alone.
_ROWS = {
    "perch": [(LOC_1, "f1.WAV", 10.0, 15.0), (LOC_1, "f1.WAV", 20.0, 25.0),
              (LOC_2, "f2.WAV", 30.0, 35.0), (LOC_2, "f2.WAV", 40.0, 45.0),
              (LOC_2, "f4.WAV", 60.0, 65.0)],
    "birds": [(LOC_1, "f1.WAV", 11.0, 14.0), (LOC_1, "f1.WAV", 23.0, 26.0),
              (LOC_2, "f3.WAV", 50.0, 53.0), (LOC_2, "f3.WAV", 80.0, 83.0)],
    "frogs": [],
}


@pytest.fixture
def stores(tmp_path, monkeypatch, review_dir, neutral_deployments):
    paths = {}
    for prof, rows in _ROWS.items():
        p = tmp_path / f"{prof}.sqlite"
        store_rows = [{"location": dep.split("/")[1], "deployment_id": dep, "file": f,
                       "start_s": s, "end_s": e, "scientific_name": MAGPIE,
                       "common_name": "Australian Magpie",
                       "detection_datetime": "2024-09-12T10:00:00+10:00",
                       "date": "2024-09-12"}
                      for (dep, f, s, e) in rows]
        if prof == "birds":
            store_rows.append({"deployment_id": LOC_2, "file": "f9.WAV", "start_s": 5.0,
                               "end_s": 8.0, "scientific_name": WREN,
                               "common_name": "Superb Fairywren",
                               "detection_datetime": "2024-10-20T10:00:00+10:00",
                               "date": "2024-10-20"})
        make_store(p, store_rows)
        paths[prof] = p
    monkeypatch.setattr(config, "db_path",
                        lambda profile: paths.get(profile, tmp_path / f"no-{profile}.sqlite"))
    cls_csv = tmp_path / "species_class.csv"
    cls_csv.write_text(f"scientific_name,class\n{MAGPIE},bird\n{WREN},bird\n")
    monkeypatch.setattr(config, "species_class_path", lambda: cls_csv)
    db._species_class.cache_clear()
    order._class_frame_cached.cache_clear()
    reviews.init_db()
    yield paths
    db._species_class.cache_clear()
    order._class_frame_cached.cache_clear()


def _save(profile, dep, file, start_s, verdict, sci=MAGPIE):
    reviews.set_verdict(profile=profile, deployment_id=dep, file=file, start_s=start_s,
                        scientific_name=sci, common_name="x", confidence=0.9,
                        verdict=verdict)


def test_class_frame_holds_each_pool_in_u_order_with_co_flags(stores):
    cf = order.class_frame("bird")
    assert set(cf.pools) == {("perch", MAGPIE), ("birds", MAGPIE), ("birds", WREN)}
    perch = cf.pools[("perch", MAGPIE)]
    assert len(perch) == 5
    assert list(cf.u[perch]) == sorted(cf.u[perch])
    frame = cf.frame
    co = {(k[2], k[3], k[4]): bool(c) for k, c in zip(frame.index[perch], cf.co[perch],
                                                     strict=True)}
    assert co[(LOC_1, "f1.WAV", 10000)] is True and co[(LOC_1, "f1.WAV", 20000)] is True
    assert co[(LOC_2, "f2.WAV", 30000)] is False
    birds = cf.pools[("birds", MAGPIE)]
    bco = {k[4]: bool(c) for k, c in zip(frame.index[birds], cf.co[birds], strict=True)}
    assert bco == {11000: True, 23000: True, 50000: False, 80000: False}


def test_class_frame_shares_a_number_across_detectors_in_one_cell(stores):
    cf = order.class_frame("bird")
    u = {(k[0], k[4]): v for k, v in zip(cf.frame.index, cf.u, strict=True)
         if k[1] == MAGPIE}
    # perch 10–15 (centre 12.5, cell 4) and birds 11–14 (centre 12.5, cell 4)
    assert u[("perch", 10000)] == u[("birds", 11000)]
    assert u[("perch", 20000)] != u[("birds", 23000)]   # cells 7 and 8


def test_class_frame_is_cached_on_the_salt(stores, monkeypatch):
    a = order.class_frame("bird")
    assert order.class_frame("bird") is a
    monkeypatch.setattr(reviews, "order_salt", lambda: "another")
    b = order.class_frame("bird")
    assert b is not a and not np.array_equal(a.u, b.u)


def test_state_joins_verdicts_and_serves_the_order(stores):
    st = order.ClassState("bird", None)
    perch = st.pool("perch", MAGPIE)
    assert perch is not None and perch.size == 5 and perch.plan.stage == "census"
    first = st.next_clips(MAGPIE, ["perch"], 2)
    assert len(first) == 2 and first[0][0] == "perch"
    det, dep, file, start_ms = first[0]
    _save(det, dep, file, start_ms / 1000, "accept")
    st2 = order.ClassState("bird", None)
    p2 = st2.pool("perch", MAGPIE)
    assert p2 is not None and p2.plan.run == 1 and p2.plan.verified == 1
    assert st2.next_clips(MAGPIE, ["perch"], 1)[0] == first[1]
    assert p2.counts()["accept"] == 1


def test_a_verdict_beyond_the_run_counts_as_known_but_does_not_advance_it(stores):
    st = order.ClassState("bird", None)
    det, dep, file, start_ms = st.next_clips(MAGPIE, ["perch"], 3)[2]
    _save(det, dep, file, start_ms / 1000, "reject")
    p = order.ClassState("bird", None).pool("perch", MAGPIE)
    assert p is not None
    assert p.plan.run == 0 and p.plan.verified == 1 and p.plan.more_needed == 4
    assert p.estimate is None


def test_pooled_next_clips_interleave_detectors_by_number_longer_window_first(stores):
    st = order.ClassState("bird", None)
    served = st.next_clips(MAGPIE, ["birds", "perch"], 9)
    assert len(served) == 9
    us = []
    for det, dep, file, start_ms in served:
        pos = st.cf.positions([(det, MAGPIE, dep, file, start_ms)])[0]
        us.append(st.cf.u[pos])
    assert us == sorted(us)
    # the shared cell: perch (5 s) is served before birds (3 s)
    i_p = next(i for i, c in enumerate(served) if c[0] == "perch" and c[3] == 10000)
    i_b = next(i for i, c in enumerate(served) if c[0] == "birds" and c[3] == 11000)
    assert i_p + 1 == i_b


def test_next_clips_go_on_past_the_planned_total(stores, monkeypatch):
    """Once a pool's planned total is verified, next_clips serves the rest of the order."""
    import dataclasses
    real = order.plan_pool

    def total_of_one(codes, pilot, margin, confidence):
        p = real(codes, pilot, margin, confidence)
        return dataclasses.replace(p, total=1, more_needed=int((codes[:1] == 0).sum()))

    monkeypatch.setattr(order, "plan_pool", total_of_one)
    st = order.ClassState("bird", None)
    served = st.next_clips(MAGPIE, ["perch"], 10)
    assert len(served) == 5
    det, dep, file, start_ms = served[0]
    _save(det, dep, file, start_ms / 1000, "accept")
    st2 = order.ClassState("bird", None)
    pool = st2.pool("perch", MAGPIE)
    assert pool is not None and pool.plan.more_needed == 0
    assert st2.next_clips(MAGPIE, ["perch"], 10) == served[1:]
    p = st2.pool("perch", MAGPIE)
    assert p is not None and p.plan.verified == 1


def test_scope_restricts_the_pool_and_the_order_is_the_same_numbers(stores):
    full = order.ClassState("bird", None).pool("perch", MAGPIE)
    scoped = order.ClassState("bird", [LOC_2]).pool("perch", MAGPIE)
    assert full is not None and scoped is not None
    assert scoped.size == 3
    assert set(scoped.u) <= set(full.u)
    assert order.ClassState("bird", [LOC_1]).pool("birds", WREN) is None


def test_in_sample_reads_the_plan_prefix(stores):
    st = order.ClassState("bird", None)
    # A census pool: every clip is in the sample.
    assert st.in_sample("perch", MAGPIE, LOC_1, "f1.WAV", 10000) is True
    assert st.in_sample("perch", MAGPIE, LOC_1, "f1.WAV", 99000) is None
    assert st.in_sample("frogs", MAGPIE, LOC_1, "f1.WAV", 10000) is None
    assert order.ClassState("bird", [LOC_1]).in_sample(
        "perch", MAGPIE, LOC_2, "f2.WAV", 30000) is None


def test_strata_rates_split_verified_clips_by_co_detection(stores):
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept")      # co
    _save("perch", LOC_1, "f1.WAV", 20.0, "reject")      # co
    _save("perch", LOC_2, "f2.WAV", 30.0, "likely")      # alone
    p = order.ClassState("bird", None).pool("perch", MAGPIE)
    assert p is not None
    assert p.strata_rates() == {"co": (1, 2), "alone": (1, 1)}


def test_domain_estimates_by_deployment_and_period(stores):
    st = order.ClassState("bird", None)
    p = st.pool("perch", MAGPIE)
    assert p is not None
    for det, dep, file, start_ms in st.next_clips(MAGPIE, ["perch"], 5):
        _save(det, dep, file, start_ms / 1000, "accept" if dep == LOC_1 else "reject")
    p = order.ClassState("bird", None).pool("perch", MAGPIE)
    assert p is not None and p.plan.finished
    by_dep = {d["label"]: d for d in p.domain_estimates(p.deployment_labels())}
    assert by_dep[LOC_1]["point"] == 1.0 and by_dep[LOC_2]["point"] == 0.0
    assert by_dep[LOC_2]["size"] == 3 and by_dep[LOC_2]["run"] == 3
    labels = p.period_labels()
    assert len(set(labels)) == 2 and all("12 Sep 2024" in s for s in labels)


def test_domain_point_is_none_until_the_run_reaches_the_domain(stores):
    st = order.ClassState("bird", None)
    p = st.pool("perch", MAGPIE)
    assert p is not None
    assert all(d["point"] is None for d in p.domain_estimates(p.deployment_labels()))


def test_recording_dates_come_from_every_store(stores):
    dates = db.recording_dates()
    assert dates[LOC_1] == ["2024-09-12"]
    assert dates[LOC_2] == ["2024-09-12", "2024-10-20"]
    periods = order.deployment_periods(14)
    assert len(periods[LOC_2]) == 2
