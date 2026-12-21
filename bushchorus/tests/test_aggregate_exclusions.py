"""Tests for the per-site species exclusions in step03_aggregate."""
from __future__ import annotations

from zoneinfo import ZoneInfo

import step03_aggregate as agg

HEADER = "Start (s),End (s),Scientific name,Common name,Confidence,File\n"
ROWS = [
    "0.0,5.0,Turdus merula,Common Blackbird,0.8100,x.WAV\n",
    "0.0,5.0,Corvus mellori,Little Raven,0.9500,x.WAV\n",
    "5.0,10.0,Numenius phaeopus,Whimbrel,0.9910,x.WAV\n",   # out-of-range FP to exclude
]


def _make_raw(tmp_path, site="site-a"):
    """Write one raw result CSV under <raw>/<site>/loc-1/ and return the raw root."""
    raw = tmp_path / "raw"
    d = raw / site / "loc-1"
    d.mkdir(parents=True)
    (d / "20240615_060000.Perch.results.csv").write_text(HEADER + "".join(ROWS))
    return raw


def _patch(monkeypatch, raw):
    monkeypatch.setattr(agg.config, "raw_dir", lambda profile="perch": raw)
    monkeypatch.setattr(agg.config, "DEPLOYMENTS", [])
    monkeypatch.setattr(agg.config, "get_source",
                        lambda dep: {"filename_tz": "from-comment"})
    monkeypatch.setattr(agg.location, "resolve_location", lambda dep, adir: None)
    monkeypatch.setattr(agg.config, "deployment_tz",
                        lambda dep: ZoneInfo("Australia/Melbourne"))


def _names(rows):
    return sorted(r["scientific_name"] for r in rows)


def test_excluded_species_dropped_for_its_site(monkeypatch, tmp_path):
    raw = _make_raw(tmp_path, site="site-a")
    _patch(monkeypatch, raw)
    monkeypatch.setattr(agg.config, "site_exclusions",
                        lambda site: {"Numenius phaeopus"} if site == "site-a" else set(),
                        raising=False)
    rows = list(agg.iter_detections("perch"))
    assert "Numenius phaeopus" not in _names(rows)          # the FP is gone
    assert _names(rows) == ["Corvus mellori", "Turdus merula"]  # the rest survive


def test_no_exclusions_yields_all_rows(monkeypatch, tmp_path):
    raw = _make_raw(tmp_path)
    _patch(monkeypatch, raw)
    monkeypatch.setattr(agg.config, "site_exclusions", lambda site: set(), raising=False)
    rows = list(agg.iter_detections("perch"))
    assert "Numenius phaeopus" in _names(rows)              # no-op when nothing excluded


def test_exclusion_is_per_site_not_cross_site(monkeypatch, tmp_path):
    # The excluded species is listed for a different site from the one the raw CSV is under.
    raw = _make_raw(tmp_path, site="site-a")
    _patch(monkeypatch, raw)
    monkeypatch.setattr(agg.config, "site_exclusions",
                        lambda site: {"Numenius phaeopus"} if site == "site-b" else set(),
                        raising=False)
    rows = list(agg.iter_detections("perch"))
    assert "Numenius phaeopus" in _names(rows)              # other site's list doesn't apply


# ===================== the loader: profiles/<site>.toml [exclude] ==============

def test_site_exclusions_reads_toml(monkeypatch, tmp_path):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    (profiles / "site-a.toml").write_text(
        '[location]\nlat = -36.76\nlon = 144.28\n'
        '[exclude]\nspecies = ["Eudyptula minor", "Larus dominicanus"]\n')
    monkeypatch.setattr(agg.config, "PROFILES_DIR", profiles)
    assert agg.config.site_exclusions("site-a") == {"Eudyptula minor", "Larus dominicanus"}


def test_site_exclusions_empty_when_no_exclude_key(monkeypatch, tmp_path):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    (profiles / "site-b.toml").write_text('[location]\nlat = -37.56\nlon = 143.85\n')
    monkeypatch.setattr(agg.config, "PROFILES_DIR", profiles)
    assert agg.config.site_exclusions("site-b") == set()


def test_site_exclusions_empty_when_no_profile(monkeypatch, tmp_path):
    monkeypatch.setattr(agg.config, "PROFILES_DIR", tmp_path / "profiles")   # no dir at all
    assert agg.config.site_exclusions("nonexistent-site") == set()
