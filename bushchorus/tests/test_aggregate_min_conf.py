"""Tests for the store confidence floor in step03_aggregate."""
from __future__ import annotations

from zoneinfo import ZoneInfo

import step03_aggregate as agg

HEADER = "Start (s),End (s),Scientific name,Common name,Confidence,File\n"
ROWS = [
    "0.0,5.0,Turdus merula,Common Blackbird,0.8100,x.WAV\n",
    "0.0,5.0,Corvus mellori,Little Raven,0.9500,x.WAV\n",
    "5.0,10.0,Gymnorhina tibicen,Australian Magpie,0.9990,x.WAV\n",
    "5.0,10.0,Numenius phaeopus,Whimbrel,0.9910,x.WAV\n",
]


def _make_raw(tmp_path):
    """Write one raw result CSV under <raw>/site/location/ and return the raw root."""
    raw = tmp_path / "raw"
    d = raw / "site-a" / "loc-1"
    d.mkdir(parents=True)
    (d / "20240615_060000.Perch.results.csv").write_text(HEADER + "".join(ROWS))
    return raw


def _patch(monkeypatch, raw):
    # With config.DEPLOYMENTS empty, deployment_for_raw() returns a stub entry per raw folder.
    monkeypatch.setattr(agg.config, "raw_dir", lambda profile="perch": raw)
    monkeypatch.setattr(agg.config, "DEPLOYMENTS", [])
    monkeypatch.setattr(agg.config, "get_source",
                        lambda dep: {"filename_tz": "from-comment"})
    monkeypatch.setattr(agg.location, "resolve_location", lambda dep, adir: None)
    monkeypatch.setattr(agg.config, "deployment_tz",
                        lambda dep: ZoneInfo("Australia/Melbourne"))
    # No site exclusions, so a real profile's [exclude] list cannot drop a fixture row.
    monkeypatch.setattr(agg.config, "site_exclusions", lambda site: set(), raising=False)


def _confidences(rows):
    return sorted(r["confidence"] for r in rows)


def test_no_min_conf_yields_all_rows(monkeypatch, tmp_path):
    raw = _make_raw(tmp_path)
    _patch(monkeypatch, raw)
    rows = list(agg.iter_detections("perch"))
    assert _confidences(rows) == [0.81, 0.95, 0.991, 0.999]


def test_min_conf_filters_below_threshold(monkeypatch, tmp_path):
    raw = _make_raw(tmp_path)
    _patch(monkeypatch, raw)
    rows = list(agg.iter_detections("perch", min_conf=0.99))
    assert _confidences(rows) == [0.991, 0.999]
    # the 0.81 and 0.95 rows must be gone
    assert all(r["confidence"] >= 0.99 for r in rows)


def test_min_conf_is_inclusive(monkeypatch, tmp_path):
    raw = _make_raw(tmp_path)
    _patch(monkeypatch, raw)
    rows = list(agg.iter_detections("perch", min_conf=0.95))
    # exactly-0.95 row is kept (>=, not >)
    assert 0.95 in _confidences(rows)
    assert 0.81 not in _confidences(rows)


# ===================== profile default store floor =============================
# The store confidence floor (resolve_min_conf).

import config  # noqa: E402


def _declare(monkeypatch, floor):
    """Register a profile `p`, with *floor* as its store_min_conf unless it is None."""
    prof = {} if floor is None else {"store_min_conf": floor}
    monkeypatch.setitem(config.PROFILES, "p", prof)


def test_resolve_min_conf_falls_back_to_profile_default(monkeypatch):
    _declare(monkeypatch, 0.7)
    assert agg.resolve_min_conf("p", None) == 0.7


def test_resolve_min_conf_cli_overrides_profile_default(monkeypatch):
    _declare(monkeypatch, 0.7)
    assert agg.resolve_min_conf("p", 0.95) == 0.95


def test_resolve_min_conf_none_when_profile_has_no_floor(monkeypatch):
    _declare(monkeypatch, None)
    assert agg.resolve_min_conf("p", None) is None
