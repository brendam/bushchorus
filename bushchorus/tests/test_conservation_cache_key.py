"""Tests for the conservation-status cache."""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import pytest

import config
import step10_conservation_status as c


def _write(p: Path, rows: str) -> Path:
    p.write_text("common_name,scientific_name,epbc,vic,source_url\n" + rows)
    return p


# ============================ read_status_cache ================================

def test_cache_is_keyed_on_scientific_name(tmp_path):
    p = _write(tmp_path / "conservation_status.csv",
               "Growling Grass Frog,Litoria raniformis,vulnerable,endangered,http://x\n")
    cache = c.read_status_cache(p)
    assert "Litoria raniformis" in cache
    # A cache written with the vic column reads as region VIC.
    assert cache["Litoria raniformis"]["region_status"] == "endangered"
    assert cache["Litoria raniformis"]["region"] == "VIC"
    assert "vic" not in cache["Litoria raniformis"]


def test_cache_missing_file_is_empty(tmp_path):
    assert c.read_status_cache(tmp_path / "nope.csv") == {}


def test_cache_ignores_rows_with_no_scientific_name(tmp_path):
    p = _write(tmp_path / "conservation_status.csv",
               "Mystery Bird,,,,\nLittle Raven,Corvus mellori,,,http://y\n")
    assert list(c.read_status_cache(p)) == ["Corvus mellori"]


# ============================ needs_status_fetch ===============================

def test_hit_when_common_name_changed_but_binomial_unchanged(tmp_path):
    # The cached row has the vernacular name. The Perch store labels the same species with
    # its binomial, and the cached row serves it without a re-fetch.
    cache = c.read_status_cache(_write(
        tmp_path / "c.csv", "Koala,Phascolarctos cinereus,,vulnerable,http://x\n"))
    assert c.needs_status_fetch("Phascolarctos cinereus", cache,
                                refresh=False, force="") is False


def test_miss_for_a_species_not_in_the_cache(tmp_path):
    cache = c.read_status_cache(_write(
        tmp_path / "c.csv", "Koala,Phascolarctos cinereus,,vulnerable,http://x\n"))
    assert c.needs_status_fetch("Vulpes vulpes", cache,
                                refresh=False, force="") is True


def test_refresh_and_force_always_fetch(tmp_path):
    cache = c.read_status_cache(_write(
        tmp_path / "c.csv", "Koala,Phascolarctos cinereus,,vulnerable,http://x\n"))
    assert c.needs_status_fetch("Phascolarctos cinereus", cache,
                                refresh=True, force="") is True
    assert c.needs_status_fetch("Phascolarctos cinereus", cache,
                                refresh=False, force="phascolarctos cinereus") is True


# ============================ the site's own caches =============================

@pytest.mark.realdata
@pytest.mark.parametrize("profile", ["birds", "frogs", "perch"])
def test_every_row_of_a_site_cache_carries_a_scientific_name(profile):
    """read_status_cache() drops a row with no scientific_name, and that species is
    re-fetched."""
    p = config.reports_dir(profile) / "conservation_status.csv"
    if not p.exists():
        pytest.skip(f"no {profile} conservation cache")
    rows = list(csv.DictReader(p.open(newline="")))
    assert rows, p
    assert all((r.get("scientific_name") or "").strip() for r in rows), p
    assert len(c.read_status_cache(p)) == len(rows), p



# --- a failed fetch is not a status --------------------------------------------------

def test_a_failed_fetch_writes_no_row_when_nothing_is_cached():
    assert c.status_row("Vulpes vulpes", "Red Fox", None, {}, refetch=True) is None


def test_a_failed_fetch_keeps_the_cached_row():
    cached = {"Vulpes vulpes": {"common_name": "Fox", "scientific_name": "Vulpes vulpes",
                                "epbc": "", "region": "VIC", "region_status": "Listed",
                                "source_url": "u"}}
    row = c.status_row("Vulpes vulpes", "Red Fox", None, cached, refetch=True)
    assert row is not None
    assert row["region_status"] == "Listed" and row["common_name"] == "Red Fox"


def test_a_fetched_status_replaces_the_cached_row(monkeypatch):
    monkeypatch.setattr(c.config, "ALA_REGION", "VIC")
    cached = {"Vulpes vulpes": {"scientific_name": "Vulpes vulpes", "region": "VIC",
                                "region_status": "Listed"}}
    st = {"epbc": "EN", "region_status": "", "common": "", "source_url": "u2"}
    row = c.status_row("Vulpes vulpes", "Red Fox", st, cached, refetch=True)
    assert row == {"common_name": "Red Fox", "scientific_name": "Vulpes vulpes",
                   "epbc": "EN", "region": "VIC", "region_status": "", "source_url": "u2"}


# --- outside Australia the step does nothing -----------------------------------------

def test_main_skips_without_an_australian_setting(monkeypatch, capsys, tmp_path):
    """Step 10 skips the ALA lookup when neither COUNTRY_CODE nor ALA_REGION is set."""
    monkeypatch.setattr(c.config, "COUNTRY_CODE", "")
    monkeypatch.setattr(c.config, "ALA_REGION", "")
    monkeypatch.setattr(c.config, "db_path", lambda profile: tmp_path / "missing.sqlite")
    monkeypatch.setattr(sys, "argv", ["step10_conservation_status.py"])
    c.main()
    assert "ALA covers Australia only" in capsys.readouterr().out
