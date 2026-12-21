"""sun.py: sun times, day-part bands and the species-page badge."""
from __future__ import annotations

from datetime import date, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from webapp import sun
from webapp.tests._helpers import LOC_1

MELB_LAT, MELB_LON = -37.8136, 144.9631
# A placeholder mid-latitude point. The tests that use it check sun.py against its
# own event times, so any such point works.
POINT_LAT, POINT_LON = -36.76, 144.28
AEST = timezone(timedelta(hours=10))
AEDT = timezone(timedelta(hours=11))


# --- solar event times ---------------------------------------------------------

def _times(d, lat, lon, tz):
    """sun.sun_times(d, lat, lon, tz), failing the test when it returns None."""
    t = sun.sun_times(d, lat, lon, tz)
    assert t is not None, (d, lat, lon)
    return t


def _part(dt, lat, lon):
    p = sun.day_part(dt, lat, lon)
    assert p is not None, (dt, lat, lon)
    return p


def _day_len(d, tz):
    t = _times(d, MELB_LAT, MELB_LON, tz)
    return t["sunset"] - t["sunrise"]


def test_december_solstice_day_length_melbourne():
    # Melbourne's longest day is ~14 h 47 m (sunrise ~05:54, sunset ~20:42 AEDT).
    assert abs(_day_len(date(2024, 12, 21), AEDT) - timedelta(hours=14, minutes=47)) \
        <= timedelta(minutes=6)


def test_june_solstice_day_length_melbourne():
    # Melbourne's shortest day is ~9 h 32 m (sunrise ~07:36, sunset ~17:08 AEST).
    assert abs(_day_len(date(2024, 6, 21), AEST) - timedelta(hours=9, minutes=32)) \
        <= timedelta(minutes=6)


def test_equinox_day_length_melbourne():
    assert abs(_day_len(date(2024, 9, 22), AEST) - timedelta(hours=12)) \
        <= timedelta(minutes=12)


def test_event_order_and_civil_twilight_width():
    t = _times(date(2024, 9, 12), POINT_LAT, POINT_LON, AEST)
    assert t["dawn"] < t["sunrise"] < t["sunset"] < t["dusk"]
    # Civil twilight at latitude ~37°S runs roughly 25-35 minutes.
    for a, b in (("dawn", "sunrise"), ("sunset", "dusk")):
        assert timedelta(minutes=18) <= t[b] - t[a] <= timedelta(minutes=45)


def test_times_carry_the_requested_tz():
    t = _times(date(2024, 9, 12), POINT_LAT, POINT_LON, AEST)
    assert all(v.tzinfo is AEST for v in (t["dawn"], t["sunrise"], t["sunset"], t["dusk"]))
    # In UTC the sunrise falls on the previous day at this longitude.
    assert t["sunrise"].date() == date(2024, 9, 12)
    assert t["sunset"].date() == date(2024, 9, 12)


# --- day-part banding ----------------------------------------------------------

@pytest.mark.parametrize("anchor,offset_min,part", [
    ("dawn", -10, "night"),
    ("dawn", +5, "dawn"),
    ("sunrise", -5, "dawn"),
    ("sunrise", +10, "day"),
    ("sunset", -10, "day"),
    ("sunset", +5, "dusk"),
    ("dusk", -5, "dusk"),
    ("dusk", +10, "night"),
])
def test_day_part_bands(anchor, offset_min, part):
    t = _times(date(2024, 9, 12), POINT_LAT, POINT_LON, AEST)
    dt = t[anchor] + timedelta(minutes=offset_min)
    assert _part(dt, POINT_LAT, POINT_LON)["part"] == part


def test_night_rel_is_before_sunrise_and_after_sunset():
    t = _times(date(2024, 9, 12), POINT_LAT, POINT_LON, AEST)
    small_hours = t["sunrise"].replace(hour=2, minute=0)
    assert "before sunrise" in _part(small_hours, POINT_LAT, POINT_LON)["rel"]
    late = t["dusk"] + timedelta(hours=2)
    assert "after sunset" in _part(late, POINT_LAT, POINT_LON)["rel"]


# --- clip_sun() ---------------------------------------------------------------

def test_clip_sun_uses_row_coords():
    t = _times(date(2024, 9, 12), POINT_LAT, POINT_LON, AEST)
    midday = t["sunrise"] + (t["sunset"] - t["sunrise"]) / 2
    info = sun.clip_sun({
        "deployment_id": LOC_1,
        "detection_datetime": midday.isoformat(),
        "lat": str(POINT_LAT), "lon": str(POINT_LON)})
    assert info is not None and info["part"] == "day"
    assert "sunrise" in info["tooltip"] and "sunset" in info["tooltip"]


def test_clip_sun_falls_back_to_deployment_coords(neutral_deployments):
    # With no row coordinates, clip_sun() uses the deployment's (config.DEPLOYMENTS).
    info = sun.clip_sun({
        "deployment_id": LOC_1,
        "detection_datetime": "2024-09-12T03:00:00+10:00",
        "lat": "", "lon": ""})
    assert info is not None and info["part"] == "night"


@pytest.mark.unknown_deployment
def test_clip_sun_handles_missing_datetime_and_unknown_deployment(neutral_deployments):
    assert sun.clip_sun({"deployment_id": LOC_1,
                         "detection_datetime": None, "lat": "", "lon": ""}) is None
    assert sun.clip_sun({"deployment_id": "no/such-deployment",
                         "detection_datetime": "2024-09-12T13:08:29+10:00",
                         "lat": "", "lon": ""}) is None


def test_clip_sun_handles_naive_datetime():
    assert sun.clip_sun({"deployment_id": LOC_1,
                         "detection_datetime": "2024-09-12T13:08:29",
                         "lat": str(POINT_LAT), "lon": str(POINT_LON)}) is None


# --- species page renders the badge --------------------------------------------

def test_species_page_shows_daypart_badge(birds_store, review_dir):
    from webapp.app import app
    with TestClient(app) as client:
        r = client.get("/species/Buff-rumped%20Thornbill?cls=bird&scope=all")
    assert r.status_code == 200
    # Synthetic clips are 08:00-14:00 local in September -> all daytime.
    assert 'class="daypart dp-day"' in r.text
    assert "sunrise" in r.text
