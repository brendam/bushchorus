"""Tests for the detection-store reads and clip selection in db.py.

Tests marked realdata read the real detection stores and skip when a store is absent.
"""
from __future__ import annotations

import os
import sqlite3

import pytest

from webapp import db, settings
from webapp.tests._helpers import LOC_1

config = settings.config

def _needs(profile: str):
    """Compose the realdata marker with the store-present skip into one decorator."""
    def deco(fn):
        fn = pytest.mark.skipif(
            not config.db_path(profile).exists(),
            reason=f"no {profile} detection store")(fn)
        return pytest.mark.realdata(fn)
    return deco


needs_birds = _needs("birds")
needs_frogs = _needs("frogs")


# --- ensure_indexes on a read-only store ---------------------------------------
@pytest.mark.skipif(os.geteuid() == 0, reason="root writes to a read-only file")
def test_ensure_indexes_tolerant_of_readonly_store(tmp_path, monkeypatch):
    """ensure_indexes() logs and continues on a read-only store that lacks the indexes."""
    path = tmp_path / "detections.sqlite"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE detections (common_name TEXT, confidence REAL)")
    con.commit()
    con.close()
    os.chmod(path, 0o444)                      # read-only, so CREATE INDEX fails
    monkeypatch.setattr(config, "db_path", lambda profile: path)
    try:
        assert db.ensure_indexes("birds") == []
    finally:
        os.chmod(path, 0o644)


# --- space_candidates ----------------------------------------------------------
def _row(dep, dt, conf=1.0, start_s=0.0):
    return {"deployment_id": dep, "detection_datetime": dt,
            "confidence": conf, "start_s": start_s}


def test_space_drops_same_bout_keeps_spread():
    # 10:05 is within gap_s of 10:00. Spacing counts only picked rows, so 10:11 is
    # still picked.
    rows = [_row("A", "2024-09-22T10:00:00+10:00"),
            _row("A", "2024-09-22T10:05:00+10:00"),
            _row("A", "2024-09-22T10:11:00+10:00"),
            _row("A", "2024-09-22T10:30:00+10:00")]
    out = db.space_candidates(rows, n=5, gap_s=600)
    times = [r["detection_datetime"] for r in out]
    assert len(out) == 4                      # all four returned (backfill to <=n)
    spaced = times[:3]                        # the spaced picks come first
    assert "2024-09-22T10:05:00+10:00" not in spaced
    assert times[3] == "2024-09-22T10:05:00+10:00"   # the close one is backfilled last


def test_space_keeps_simultaneous_at_different_deployments():
    rows = [_row("A", "2024-09-22T10:00:00+10:00"),
            _row("B", "2024-09-22T10:00:00+10:00")]   # same instant, other deployment
    out = db.space_candidates(rows, n=5, gap_s=600)
    assert {r["deployment_id"] for r in out} == {"A", "B"}   # both kept


def test_space_respects_n_and_priority_order():
    rows = [_row("A", f"2024-09-22T{10+i}:00:00+10:00") for i in range(6)]  # 1h apart
    out = db.space_candidates(rows, n=3, gap_s=600)
    assert len(out) == 3
    assert out == rows[:3]                    # none deferred, so the first n in input order


def test_status_badge_prefers_the_region_and_grades_severity():
    from webapp.app import _status_badge
    b = _status_badge("Vulnerable", "Vulnerable", "VIC")   # both present, identical
    assert b["listed"] and b["region"] == "VIC" and b["label"] == "Vulnerable (VIC)"
    assert b["severity"] == 2
    # region-only and EPBC-only
    assert _status_badge("", "Endangered", "NSW")["label"] == "Endangered (NSW)"
    assert _status_badge("", "Endangered", "NSW")["severity"] == 3
    assert _status_badge("Vulnerable", "", "VIC")["label"] == "Vulnerable (EPBC)"  # fallback


def test_status_badge_not_listed():
    from webapp.app import _status_badge
    b = _status_badge("", "", "")
    assert not b["listed"] and b["label"] == "Not listed" and b["severity"] == 0


def test_space_undated_rows_used_only_for_backfill():
    rows = [_row("A", "2024-09-22T10:00:00+10:00"),
            _row("A", "2024-09-22T10:02:00+10:00"),   # within gap_s of 10:00, so deferred
            _row("A", "")]
    out = db.space_candidates(rows, n=5, gap_s=600)
    assert out[0]["detection_datetime"] == "2024-09-22T10:00:00+10:00"
    assert out[-1]["detection_datetime"] == ""        # undated never spaced, lands last


@needs_birds
def test_species_rows_ordered_by_frequency():
    rows = db.species_rows_for_class("bird", None)
    assert rows, "expected some species"
    totals = [r["total"] for r in rows]
    assert totals == sorted(totals, reverse=True)


@needs_birds
def test_scope_filter_narrows_results():
    allrows = {r["scientific_name"]: r["total"] for r in db.species_rows_for_class("bird", None)}
    one_dep = db.deployments_in_store("birds")[0]
    scoped = {r["scientific_name"]: r["total"] for r in
              db.species_rows_for_class("bird", [one_dep])}
    # Scoped totals never exceed the all-data totals.
    for name, n in scoped.items():
        assert n <= allrows[name]
    # An empty scope list matches nothing. None is all data.
    assert db.species_rows_for_class("bird", []) == []


@needs_birds
def test_clip_candidates_top_high_bottom_low_and_capped():
    # top and bottom are spaced in time, so neither is a plain confidence sort. Each
    # draws from its own pool, so every top clip is at least as confident as every bottom one.
    name = db.species_rows_for_class("bird", None)[0]["scientific_name"]   # most abundant
    top = db.clip_candidates("birds", name, None, "top", 5)
    bottom = db.clip_candidates("birds", name, None, "bottom", 5)
    assert 0 < len(top) <= 5 and 0 < len(bottom) <= 5
    assert min(c["confidence"] for c in top) >= max(c["confidence"] for c in bottom)


@needs_frogs
def test_clip_candidates_top_is_time_spaced_within_deployment():
    # A species with many high-confidence detections, so spacing fills n=5 without backfill.
    rows = db.species_rows_for_class("frog", None)
    name = max(rows, key=lambda r: r["counts"].get("frogs", 0))["scientific_name"]
    gap_s = settings.CLIP_MIN_GAP_MIN * 60
    top = db.clip_candidates("frogs", name, None, "top", 5)
    assert len(top) == 5
    from datetime import datetime
    by_dep: dict = {}
    for c in top:
        by_dep.setdefault(c["deployment_id"], []).append(
            datetime.fromisoformat(c["detection_datetime"]))
    for dep, times in by_dep.items():
        times.sort()
        # pairwise over consecutive times, so times[1:] is one shorter by design
        gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:], strict=False)]
        assert all(g >= gap_s for g in gaps), f"{dep} has clips closer than the gap"


@needs_birds
def test_species_detail_locations_sum_to_total():
    name = db.species_rows_for_class("bird", None)[0]["common_name"]
    d = db.species_detail_for_class("bird", name, None)
    assert d is not None
    assert sum(loc["n"] for loc in d["locations"]) == d["total"]


@needs_birds
def test_species_detail_unknown_species_is_none():
    assert db.species_detail_for_class("bird", "Nonexistent Bird", None) is None


# --- Grid-aware multi-species review ------------------------------------------
# These use the multigrid_store fixture.

def test_grid_group_helpers(multigrid_store):
    assert set(settings.grid_group_for("birds")) == {"birds", "frogs"}
    assert set(settings.grid_group_for("frogs")) == {"birds", "frogs"}
    assert settings.grid_group_for("perch") == ["perch"]
    assert set(settings.cross_grid_profiles("birds")) == {"perch"}
    assert set(settings.cross_grid_profiles("perch")) == {"birds", "frogs"}


def test_same_window_co_species_spans_grid_stores(multigrid_store):
    rows = db.same_window_co_species(
        "birds", LOC_1, "f1.WAV", 39.0, 42.0,
        exclude_scientific="Acanthiza reguloides")
    tagged = {(r["source_profile"], r["scientific_name"]) for r in rows}
    # Magpie from the birds store, and the frog from the frogs store in the same 3 s window
    assert ("birds", "Gymnorhina tibicen") in tagged
    assert ("frogs", "Crinia signifera") in tagged
    # the focal species and the 5 s Perch fox are left out
    assert all(r["scientific_name"] != "Acanthiza reguloides" for r in rows)
    assert all(r["scientific_name"] != "Vulpes vulpes" for r in rows)
    # each row carries display fields + its source detector's class
    frog = next(r for r in rows if r["scientific_name"] == "Crinia signifera")
    assert frog["cls"] == "frog"
    assert frog["common_name"] == "Common Eastern Froglet"
    assert frog["confidence"] == 0.90
    assert frog["start_s"] == 39.0 and frog["end_s"] == 42.0


def test_per_clip_readers_accept_a_caller_connection(multigrid_store):
    """Each per-clip reader returns the same rows on a caller's connection as on its own."""
    dep, file = LOC_1, "f1.WAV"
    sci = "Acanthiza reguloides"
    with db.connect("birds") as con:
        assert db.same_window_co_species(
            "birds", dep, file, 39.0, 42.0, exclude_scientific=sci,
            cons={"birds": con}) == db.same_window_co_species(
            "birds", dep, file, 39.0, 42.0, exclude_scientific=sci)
        # the readers leave the caller's connection open
        assert con.execute("SELECT 1").fetchone()[0] == 1
    # With an empty cons, each reader opens every store it reads.
    assert db.same_window_co_species(
        "birds", dep, file, 39.0, 42.0, exclude_scientific=sci,
        cons={}) == db.same_window_co_species(
        "birds", dep, file, 39.0, 42.0, exclude_scientific=sci)
    assert db.cross_grid_overlaps("birds", dep, file, 39.0, 42.0, cons={}) == \
           db.cross_grid_overlaps("birds", dep, file, 39.0, 42.0)


def test_cross_grid_containment_uses_played_audio_span(multigrid_store):
    # The birds clip plays 39-42 s plus CLIP_PAD_S (1.0) each side, 38-43 s. Containment
    # is judged against that played span, which holds the 38-43 s Perch fox.
    rows = db.cross_grid_overlaps(
        "birds", LOC_1, "f1.WAV", 39.0, 42.0)
    fox = next(r for r in rows if r["scientific_name"] == "Vulpes vulpes")
    assert fox["source_profile"] == "perch"
    assert fox["cls"] == "mammal"
    assert fox["fully_contained"] is True


def test_assign_cross_grid_windows_left_right_and_ordering():
    # B and C share the 20-25 s window, so the rows hold two distinct windows.
    rows = [
        {"start_s": 20.0, "end_s": 25.0, "confidence": 0.90, "scientific_name": "B"},
        {"start_s": 15.0, "end_s": 20.0, "confidence": 0.80, "scientific_name": "A"},
        {"start_s": 20.0, "end_s": 25.0, "confidence": 0.95, "scientific_name": "C"},
    ]
    out = db.assign_cross_grid_windows(rows)
    a = next(r for r in out if r["scientific_name"] == "A")
    b = next(r for r in out if r["scientific_name"] == "B")
    assert (a["window_slot"], a["window_label"]) == ("L", "Left")
    assert (b["window_slot"], b["window_label"]) == ("R", "Right")
    assert [r["window_slot"] for r in out] == ["L", "R", "R"]           # grouped, time order
    assert [r["scientific_name"] for r in out] == ["A", "C", "B"]       # conf-desc within Right


def test_assign_cross_grid_windows_single_has_no_key():
    # Both rows share one window, so neither gets an L/R key.
    rows = [{"start_s": 10.0, "end_s": 15.0, "confidence": 0.9, "scientific_name": "A"},
            {"start_s": 10.0, "end_s": 15.0, "confidence": 0.7, "scientific_name": "B"}]
    out = db.assign_cross_grid_windows(rows)
    assert all(r["window_slot"] == "" and r["window_label"] == "" for r in out)


def test_assign_cross_grid_windows_three_uses_mid():
    rows = [{"start_s": s, "end_s": s + 3, "confidence": 0.9, "scientific_name": f"{s}"}
            for s in (0.0, 3.0, 6.0)]
    out = db.assign_cross_grid_windows(rows)
    by = {r["scientific_name"]: r["window_slot"] for r in out}
    assert (by["0.0"], by["3.0"], by["6.0"]) == ("L", "M", "R")


def test_cross_grid_containment_from_5s_perch_clip(multigrid_store):
    with sqlite3.connect(multigrid_store["frogs"]) as con:
        con.execute("INSERT INTO detections (deployment_id, file, start_s, end_s, "
                    "scientific_name, common_name, confidence) VALUES "
                    "('site-a/loc-1', 'f6.WAV', 41.5, 44.5, 'Crinia signifera', "
                    "'Common Eastern Froglet', 0.9)")
    rows = db.cross_grid_overlaps(
        "perch", LOC_1, "f6.WAV", 39.0, 44.0)
    by = {r["scientific_name"]: r for r in rows}
    # With CLIP_PAD_S 1.0 the perch clip plays 38-45 s, which holds 40-43.
    assert by["Malurus cyaneus"]["source_profile"] == "birds"
    assert by["Malurus cyaneus"]["fully_contained"] is True
    # 43-46 runs past the played span's 45 s end
    assert by["Colluricincla harmonica"]["fully_contained"] is False
    # 41.5-44.5 ends past the scored 44 s and inside the played 45 s
    assert by["Crinia signifera"]["fully_contained"] is True


def test_co_species_display_name_resolves_synonyms_and_raw_labels(
        multigrid_store, tmp_path, monkeypatch):
    """A row the synonym table remaps takes its display name from the canonical name.
    Other rows keep the store's common_name."""
    from webapp import settings as _settings
    syn = tmp_path / "synonyms.csv"
    syn.write_text("scientific_name,canonical_name\nGymnorhina tibicen,Cracticus tibicen\n")
    ovr = tmp_path / "common_overrides.csv"
    ovr.write_text("scientific_name,common_name\nCracticus tibicen,Australian Magpie\n")
    monkeypatch.setattr(_settings.config, "synonyms_path", lambda: syn)
    monkeypatch.setattr(_settings.config, "species_common_overrides_path", lambda: ovr)
    for cache in (db._synonyms, db._synonyms_reverse,
                  db._species_common_overrides, db._species_common):
        cache.cache_clear()
    try:
        rows = db.same_window_co_species(
            "birds", LOC_1, "f1.WAV", 39.0, 42.0,
            exclude_scientific="Acanthiza reguloides")
        magpie = next(r for r in rows if r["scientific_name"] == "Cracticus tibicen")
        assert magpie["display_name"] == "Australian Magpie"
        frog = next(r for r in rows if r["scientific_name"] == "Crinia signifera")
        assert frog["display_name"] == "Common Eastern Froglet"   # unmapped: store name kept
        cg = db.cross_grid_overlaps("birds", LOC_1, "f1.WAV", 39.0, 42.0)
        fox = next(r for r in cg if r["scientific_name"] == "Vulpes vulpes")
        assert fox["display_name"] == "Red Fox"                   # cross-grid rows too
    finally:
        for cache in (db._synonyms, db._synonyms_reverse,
                      db._species_common_overrides, db._species_common):
            cache.cache_clear()


def test_conservation_status_reads_the_region_columns(tmp_path, monkeypatch):
    from webapp import app
    monkeypatch.setattr(app.config, "reports_dir", lambda profile: tmp_path)
    (tmp_path / "conservation_status.csv").write_text(
        "common_name,scientific_name,epbc,region,region_status,source_url\n"
        "Koala,Phascolarctos cinereus,Endangered,NSW,Vulnerable,u\n")
    b = app._conservation_status("birds", "Phascolarctos cinereus")
    assert b["available"] and b["label"] == "Vulnerable (NSW)" and b["url"] == "u"
    assert b["title"].startswith("Conservation status (NSW; EPBC where NSW is absent)")


def test_conservation_status_reads_a_pre_region_row(tmp_path, monkeypatch):
    from webapp import app
    monkeypatch.setattr(app.config, "reports_dir", lambda profile: tmp_path)
    (tmp_path / "conservation_status.csv").write_text(
        "common_name,scientific_name,epbc,vic,source_url\n"
        "Koala,Phascolarctos cinereus,,Vulnerable,u\n")
    b = app._conservation_status("birds", "Phascolarctos cinereus")
    assert b["available"] and b["label"] == "Vulnerable (VIC)"


def test_conservation_status_is_unavailable_without_a_row(tmp_path, monkeypatch):
    from webapp import app
    monkeypatch.setattr(app.config, "reports_dir", lambda profile: tmp_path)
    assert app._conservation_status("birds", "Genus species")["available"] is False
    (tmp_path / "conservation_status.csv").write_text(
        "common_name,scientific_name,epbc,region,region_status,source_url\n")
    b = app._conservation_status("birds", "Genus species")
    assert b["available"] is False and b["title"] == ""
