"""Deployment time zones (config.deployment_tz) and recorder filename times (am_meta)."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

import am_meta
import config
from webapp.tests._helpers import LOC_1

# --- config.deployment_tz ------------------------------------------------------

def test_deployment_tz_derived_from_latlon(monkeypatch, neutral_deployments):
    pytest.importorskip("timezonefinder")
    monkeypatch.setattr(config, "LOCAL_TZ", "UTC")
    dep = config.get_deployment(LOC_1)
    assert str(config.deployment_tz(dep)) == "Australia/Melbourne"


def test_deployment_tz_explicit_override_wins(neutral_deployments):
    dep = dict(config.get_deployment(LOC_1))
    dep["tz"] = "Pacific/Port_Moresby"            # a zone the coordinates do not give
    assert str(config.deployment_tz(dep)) == "Pacific/Port_Moresby"


def test_deployment_tz_falls_back_to_local_tz_without_coords():
    assert str(config.deployment_tz({"lat": None, "lon": None})) == config.LOCAL_TZ


# --- am_meta converters -------------------------------------------------------

def test_filename_to_local_respects_target_zone():
    naive = datetime(2024, 9, 12, 10, 0, 0)       # device wall-clock, offset +10
    mel = am_meta.filename_to_local(naive, 10, ZoneInfo("Australia/Melbourne"))
    assert mel.hour == 10                          # Sep => AEST(+10): unchanged
    utc = am_meta.filename_to_local(naive, 10, ZoneInfo("UTC"))
    assert utc.hour == 0                           # 10:00 +10 == 00:00 UTC


def test_filename_to_local_accepts_str_zone():
    naive = datetime(2024, 9, 12, 10, 0, 0)
    assert am_meta.filename_to_local(naive, 10, "UTC").hour == 0


def test_attach_local_tz_is_dst_aware():
    aware = am_meta.attach_local_tz(datetime(2024, 11, 1, 8, 30, 0), "Australia/Melbourne")
    offset = aware.utcoffset()
    assert offset is not None
    assert offset.total_seconds() == 11 * 3600              # Nov => AEDT(+11)
    assert (aware.hour, aware.minute) == (8, 30)


# --- offset warning ------------------------------------------------------------

def test_offset_hours_warns_when_comment_missing(tmp_path, capsys):
    (tmp_path / "x.WAV").write_bytes(b"RIFF____ no audiomoth comment here ____")
    am_meta._offset_cache.clear()
    assert am_meta.deployment_offset_hours(tmp_path) == 0
    assert "WARNING" in capsys.readouterr().err


def test_tz_is_fallback_only_without_tz_and_zone(monkeypatch):
    monkeypatch.setattr(config, "_tz_for_coords", lambda lat, lon: "Australia/Melbourne")
    assert config.tz_is_fallback({"lat": None, "lon": None})
    assert not config.tz_is_fallback({"lat": -36.0, "lon": 144.0})
    assert not config.tz_is_fallback({"lat": None, "lon": None, "tz": "UTC"})
    monkeypatch.setattr(config, "_tz_for_coords", lambda lat, lon: None)
    assert config.tz_is_fallback({"lat": 0.0, "lon": 0.0})
