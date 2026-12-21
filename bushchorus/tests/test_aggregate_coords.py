"""Tests for the coordinates on step03_aggregate's detection rows."""
from __future__ import annotations

from zoneinfo import ZoneInfo

import location as location_mod  # the real Location dataclass
import step03_aggregate as agg
from webapp.tests._helpers import NEUTRAL_TOWN_COORDS

# A resolved sidecar coordinate at full precision (illustrative).
REAL_LAT, REAL_LON = -37.234500, 144.345600
# The coarse town placeholder config.DEPLOYMENTS falls back to.
TOWN_LAT, TOWN_LON = NEUTRAL_TOWN_COORDS["site-a"]

PLAIN_HEADER = "Start (s),End (s),Scientific name,Common name,Confidence,File\n"
PLAIN_ROWS = "0.0,5.0,Corvus mellori,Little Raven,0.9500,x.WAV\n"

# Raw CSV rows with the lat, lon and week columns BirdNET adds (--additional_columns),
# carrying the town placeholder.
EMBEDDED_HEADER = ("Start (s),End (s),Scientific name,Common name,Confidence,File,"
                   "lat,lon,week\n")
EMBEDDED_ROWS = f"0.0,5.0,Corvus mellori,Little Raven,0.9500,x.WAV,{TOWN_LAT},{TOWN_LON},24\n"


def _make_raw(tmp_path, header=PLAIN_HEADER, rows=PLAIN_ROWS):
    raw = tmp_path / "raw"
    d = raw / "site-a" / "loc-1"
    d.mkdir(parents=True)
    (d / "20240615_060000.Perch.results.csv").write_text(header + rows)
    return raw


def _dep():
    """A registry entry as config._deployment() builds it, with the town placeholder lat/lon."""
    return {"id": "site-a/loc-1", "site": "site-a", "location": "loc-1",
            "lat": TOWN_LAT, "lon": TOWN_LON, "coords_placeholder": True,
            "source": "audiomoth", "tz": None, "skip": False, "notes": ""}


def _patch(monkeypatch, raw, *, loc):
    monkeypatch.setattr(agg.config, "raw_dir", lambda profile="perch": raw)
    monkeypatch.setattr(agg.config, "DEPLOYMENTS", [_dep()])
    monkeypatch.setattr(agg.config, "get_source",
                        lambda dep: {"filename_tz": "from-comment"})
    monkeypatch.setattr(agg.location, "resolve_location", lambda dep, adir: loc)
    monkeypatch.setattr(agg.config, "deployment_tz",
                        lambda dep: ZoneInfo("Australia/Melbourne"))
    monkeypatch.setattr(agg.config, "site_exclusions", lambda site: set(), raising=False)


def _resolved():
    return location_mod.Location(REAL_LAT, REAL_LON, None, "sidecar")


# ===================== the resolved location is the authority ==================

def test_resolved_coords_win_over_registry_placeholder(monkeypatch, tmp_path):
    """A resolved location replaces the registry's placeholder lat/lon on every row."""
    raw = _make_raw(tmp_path)
    _patch(monkeypatch, raw, loc=_resolved())
    rows = list(agg.iter_detections("perch"))
    assert rows, "fixture produced no detections"
    for r in rows:
        assert (r["lat"], r["lon"]) == (REAL_LAT, REAL_LON)


def test_resolved_coords_win_over_stale_embedded_csv_value(monkeypatch, tmp_path):
    """A resolved location replaces the lat/lon columns in the raw CSV."""
    raw = _make_raw(tmp_path, header=EMBEDDED_HEADER, rows=EMBEDDED_ROWS)
    _patch(monkeypatch, raw, loc=_resolved())
    rows = list(agg.iter_detections("perch"))
    assert rows, "fixture produced no detections"
    for r in rows:
        assert (r["lat"], r["lon"]) == (REAL_LAT, REAL_LON)
        assert r["lat"] != TOWN_LAT


def test_embedded_week_column_still_ignored_cleanly(monkeypatch, tmp_path):
    """Extra lat, lon and week columns in the raw CSV add no keys to the detection row."""
    raw = _make_raw(tmp_path, header=EMBEDDED_HEADER, rows=EMBEDDED_ROWS)
    _patch(monkeypatch, raw, loc=_resolved())
    rows = list(agg.iter_detections("perch"))
    assert set(rows[0]) == {
        "site", "location", "deployment_id", "file", "detection_datetime", "date",
        "hour", "start_s", "end_s", "scientific_name", "common_name", "confidence",
        "lat", "lon"}
    assert rows[0]["scientific_name"] == "Corvus mellori"
    assert rows[0]["confidence"] == 0.95


# ===================== no location resolves =====================================

def test_unresolved_location_writes_empty_not_the_placeholder(monkeypatch, tmp_path):
    """With no resolved location, lat and lon are empty on every row."""
    raw = _make_raw(tmp_path)
    _patch(monkeypatch, raw, loc=None)
    rows = list(agg.iter_detections("perch"))
    assert rows, "fixture produced no detections"
    for r in rows:
        assert r["lat"] == "" and r["lon"] == ""


def test_unresolved_location_ignores_stale_embedded_csv_value(monkeypatch, tmp_path):
    """An embedded placeholder in the raw CSV is not a location either."""
    raw = _make_raw(tmp_path, header=EMBEDDED_HEADER, rows=EMBEDDED_ROWS)
    _patch(monkeypatch, raw, loc=None)
    rows = list(agg.iter_detections("perch"))
    for r in rows:
        assert r["lat"] == "" and r["lon"] == ""


# ===================== a results folder the registry does not list ==================

def test_unregistered_folder_aggregates_in_the_local_zone(monkeypatch, tmp_path, capsys):
    """A raw folder with no registry entry goes through the real deployment_tz: its stub
    carries no coordinates, so no lookup runs and LOCAL_TZ applies."""
    raw = _make_raw(tmp_path, rows=PLAIN_ROWS.replace("x.WAV", "20240615_060000.WAV"))
    monkeypatch.setattr(agg.config, "raw_dir", lambda profile="perch": raw)
    monkeypatch.setattr(agg.config, "DEPLOYMENTS", [])
    monkeypatch.setattr(agg.config, "site_exclusions", lambda site: set(), raising=False)

    def numeric_only(lat, lon):
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            raise TypeError("Coordinates must be numeric")
        return "Australia/Melbourne"
    monkeypatch.setattr(agg.config, "_tz_for_coords", numeric_only)
    monkeypatch.setattr(agg.config, "LOCAL_TZ", "Australia/Perth")
    rows = list(agg.iter_detections("perch"))
    assert rows, "fixture produced no detections"
    assert rows[0]["deployment_id"] == "site-a/loc-1"
    assert rows[0]["lat"] == "" and rows[0]["lon"] == ""
    assert rows[0]["detection_datetime"].endswith("+08:00")
    assert ("[site-a/loc-1] no tz or coordinates; times in Australia/Perth"
            in capsys.readouterr().out)


def test_missing_audio_dir_of_a_from_comment_deployment_is_warned(monkeypatch, tmp_path, capsys):
    """Without the audio directory the WAV-comment offset cannot be read; the run says so."""
    raw = _make_raw(tmp_path)
    _patch(monkeypatch, raw, loc=None)
    monkeypatch.setattr(agg.config, "deployment_audio_dir", lambda dep: tmp_path / "absent")
    list(agg.iter_detections("perch"))
    out = capsys.readouterr().out
    assert "[site-a/loc-1] audio directory not found" in out and "offset 0" in out
