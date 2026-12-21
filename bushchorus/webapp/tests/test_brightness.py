"""Tests for sky brightness and the by-hour chart's brightness histogram."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from webapp import charts, sun
from webapp.tests._helpers import LOC_1

POINT_LAT, POINT_LON = -36.76, 144.28   # an illustrative point
AEST = timezone(timedelta(hours=10))


# --- sun.brightness ------------------------------------------------------------

def _times(d=date(2024, 9, 12)):
    """sun_times() for the test day. A None fails the test, since this point always has
    a sunrise."""
    t = sun.sun_times(d, POINT_LAT, POINT_LON, AEST)
    assert t is not None, d
    return t


def _bright(dt):
    """sun.brightness() at POINT_LAT, POINT_LON for an aware datetime, failing the test on None."""
    b = sun.brightness(dt, POINT_LAT, POINT_LON)
    assert b is not None, dt
    return b


def test_brightness_anchors():
    t = _times()
    assert _bright(t["dawn"] - timedelta(hours=2)) == 0.0
    assert _bright(t["dusk"] + timedelta(hours=2)) == 0.0
    midday = t["sunrise"] + (t["sunset"] - t["sunrise"]) / 2
    assert _bright(midday) == 1.0


def test_brightness_ramps_across_civil_twilight():
    t = _times()
    half_dawn = t["dawn"] + (t["sunrise"] - t["dawn"]) / 2
    half_dusk = t["sunset"] + (t["dusk"] - t["sunset"]) / 2
    assert _bright(half_dawn) == pytest.approx(0.5, abs=0.05)
    assert _bright(half_dusk) == pytest.approx(0.5, abs=0.05)
    # Monotonic through the morning ramp.
    steps = [_bright(t["dawn"] + i * (t["sunrise"] - t["dawn"]) / 4)
             for i in range(5)]
    assert steps == sorted(steps) and steps[0] == 0.0 and steps[-1] == 1.0


def test_brightness_naive_datetime_is_none():
    assert sun.brightness(datetime(2024, 9, 12, 13, 0), POINT_LAT, POINT_LON) is None


# --- per-hour shade histogram in the chart payload ------------------------------

def _df(rows):
    """Rows as a chart frame with with_time_columns() applied."""
    df = pd.DataFrame(rows, columns=["detection_datetime", "deployment_id",
                                     "lat", "lon"])
    return charts.with_time_columns(df)


def test_by_hour_brightness_bins_night_and_day():
    df = _df([
        ("2024-09-12T03:00:00+10:00", LOC_1, str(POINT_LAT), str(POINT_LON)),
        ("2024-09-12T13:00:00+10:00", LOC_1, str(POINT_LAT), str(POINT_LON)),
        ("2024-09-12T13:10:00+10:00", LOC_1, str(POINT_LAT), str(POINT_LON)),
    ])
    r = charts.activity_by_hour(df)
    b = r["brightness"]
    assert len(b["hist"]) == 24 and all(len(h) == b["bins"] for h in b["hist"])
    # 03:00 is in the darkest bin and 13:00 in the brightest.
    assert b["hist"][3][0] == 1
    assert b["hist"][13][-1] == 2
    # Histogram + unknown accounts for every counted detection, hour by hour.
    for h in range(24):
        assert sum(b["hist"][h]) + b["unknown"][h] == r["values"][h]


def test_by_hour_brightness_falls_back_to_deployment_coords(neutral_deployments):
    # Blank lat and lon fall back to the deployment's coordinates in config.
    df = _df([("2024-09-12T03:00:00+10:00", LOC_1, "", "")])
    b = charts.activity_by_hour(df)["brightness"]
    assert b["hist"][3][0] == 1 and b["unknown"][3] == 0


@pytest.mark.unknown_deployment
def test_by_hour_brightness_unknown_when_unplaceable():
    df = _df([("2024-09-12T03:00:00+10:00", "no/such-deployment", "", "")])
    b = charts.activity_by_hour(df)["brightness"]
    assert b["unknown"][3] == 1 and sum(sum(h) for h in b["hist"]) == 0


def test_by_hour_empty_df_still_carries_brightness_shape():
    b = charts.activity_by_hour(pd.DataFrame())["brightness"]
    assert len(b["hist"]) == 24 and b["unknown"] == [0] * 24


def test_species_charts_payload_includes_brightness(birds_store):
    r = charts.species_charts("bird", "Buff-rumped Thornbill", None)
    b = r["activity_by_hour"]["brightness"]
    # The four Thornbill rows are 09:00-11:00 local, placed by their deployment's coordinates.
    assert sum(b["unknown"]) == 0
    assert sum(h[-1] for h in b["hist"]) == 4
