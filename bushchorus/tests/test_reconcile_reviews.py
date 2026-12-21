"""Tests for the review reconciliation in step11_reconcile_reviews."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

import step11_reconcile_reviews as rec
from webapp import settings as rec_settings
from webapp.tests._helpers import LOC_1


def _make_store(path: Path, rows: list[tuple]) -> Path:
    """A detections store at *path*. Each row gives deployment_id, file, start_s,
    scientific_name and confidence."""
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE detections (
        site TEXT, location TEXT, deployment_id TEXT, file TEXT,
        detection_datetime TEXT, date TEXT, hour INTEGER,
        start_s REAL, end_s REAL, scientific_name TEXT, common_name TEXT,
        confidence REAL, lat TEXT, lon TEXT)""")
    con.executemany(
        "INSERT INTO detections (deployment_id, file, start_s, end_s, "
        "scientific_name, confidence) VALUES (?,?,?,?,?,?)",
        [(d, f, s, s + 3, sci, c) for d, f, s, sci, c in rows])
    con.commit()
    con.close()
    return path


def _make_reviews(path: Path, rows: list[tuple]) -> Path:
    """A reviews store at *path*. Each row gives profile, deployment_id, file, start_ms,
    scientific_name, confidence and verdict."""
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE review (
        profile TEXT NOT NULL, deployment_id TEXT NOT NULL, file TEXT NOT NULL,
        start_ms INTEGER NOT NULL, scientific_name TEXT NOT NULL,
        common_name TEXT, confidence REAL,
        verdict TEXT NOT NULL DEFAULT 'not-reviewed',
        reviewer_id TEXT NOT NULL DEFAULT '',
        remarks TEXT,
        updated_at TEXT NOT NULL, clip_path TEXT,
        PRIMARY KEY (profile, deployment_id, file, start_ms, scientific_name,
                     reviewer_id))""")
    con.executemany(
        "INSERT INTO review (profile, deployment_id, file, start_ms, "
        "scientific_name, confidence, verdict, updated_at) "
        "VALUES (?,?,?,?,?,?,?,'2026-07-25T00:00:00')", rows)
    con.commit()
    con.close()
    return path


def test_matched_review_is_not_orphaned(tmp_path):
    store = _make_store(tmp_path / "birds.sqlite",
                        [(LOC_1, "a.WAV", 27.0, "Ninox boobook", 0.8)])
    rv = _make_reviews(tmp_path / "reviews.sqlite",
                       [("birds", LOC_1, "a.WAV", 27000, "Ninox boobook", 0.8, "reject")])
    out = rec.reconcile(rv, {"birds": store})
    assert out["totals"]["orphaned"] == 0
    assert out["totals"]["matched"] == 1


def test_excluded_detection_orphans_its_verdict(tmp_path):
    """A verdict whose detection is missing from the rebuilt store is orphaned."""
    store = _make_store(tmp_path / "birds.sqlite",
                        [(LOC_1, "a.WAV", 27.0, "Ninox boobook", 0.8)])
    rv = _make_reviews(tmp_path / "reviews.sqlite", [
        ("birds", LOC_1, "a.WAV", 27000, "Ninox boobook", 0.8, "reject"),
        ("birds", LOC_1, "a.WAV", 27000, "Ninox novaeseelandiae", 0.9, "reject"),
    ])
    out = rec.reconcile(rv, {"birds": store})
    assert out["totals"]["orphaned"] == 1
    orph = out["profiles"]["birds"]["orphaned"][0]
    assert orph["scientific_name"] == "Ninox novaeseelandiae"
    for k in ("deployment_id", "file", "start_ms", "verdict"):
        assert k in orph


def test_not_reviewed_rows_are_ignored(tmp_path):
    """Rows still at the not-reviewed verdict are neither counted nor checked."""
    store = _make_store(tmp_path / "birds.sqlite", [])
    rv = _make_reviews(tmp_path / "reviews.sqlite", [
        ("birds", LOC_1, "a.WAV", 27000, "Ninox boobook", 0.8, "not-reviewed")])
    out = rec.reconcile(rv, {"birds": store})
    assert out["totals"]["orphaned"] == 0
    assert out["totals"]["reviewed"] == 0


def test_confidence_drift_is_reported(tmp_path):
    store = _make_store(tmp_path / "birds.sqlite",
                        [(LOC_1, "a.WAV", 27.0, "Ninox boobook", 0.55)])
    rv = _make_reviews(tmp_path / "reviews.sqlite",
                       [("birds", LOC_1, "a.WAV", 27000, "Ninox boobook", 0.80, "accept")])
    out = rec.reconcile(rv, {"birds": store})
    assert out["totals"]["orphaned"] == 0
    assert out["totals"]["drifted"] == 1
    d = out["profiles"]["birds"]["drifted"][0]
    assert d["reviewed_confidence"] == 0.80 and d["store_confidence"] == 0.55


def test_negligible_confidence_difference_is_not_drift(tmp_path):
    """A confidence difference within CONF_TOLERANCE is not drift."""
    store = _make_store(tmp_path / "birds.sqlite",
                        [(LOC_1, "a.WAV", 27.0, "Ninox boobook", 0.8000001)])
    rv = _make_reviews(tmp_path / "reviews.sqlite",
                       [("birds", LOC_1, "a.WAV", 27000, "Ninox boobook", 0.8, "accept")])
    out = rec.reconcile(rv, {"birds": store})
    assert out["totals"]["drifted"] == 0


def test_missing_store_is_reported_not_treated_as_mass_orphaning(tmp_path):
    """A profile whose store file is missing counts its verdicts as unchecked."""
    rv = _make_reviews(tmp_path / "reviews.sqlite",
                       [("birds", LOC_1, "a.WAV", 27000, "Ninox boobook", 0.8, "reject")])
    out = rec.reconcile(rv, {"birds": tmp_path / "nope.sqlite"})
    assert out["totals"]["orphaned"] == 0
    assert out["profiles"]["birds"]["store_available"] is False
    assert out["totals"]["unchecked"] == 1


def test_profiles_are_independent(tmp_path):
    birds = _make_store(tmp_path / "birds.sqlite",
                        [(LOC_1, "a.WAV", 27.0, "Ninox boobook", 0.8)])
    frogs = _make_store(tmp_path / "frogs.sqlite", [])
    rv = _make_reviews(tmp_path / "reviews.sqlite", [
        ("birds", LOC_1, "a.WAV", 27000, "Ninox boobook", 0.8, "accept"),
        ("frogs", LOC_1, "a.WAV", 27000, "Crinia signifera", 0.7, "accept"),
    ])
    out = rec.reconcile(rv, {"birds": birds, "frogs": frogs})
    assert out["profiles"]["birds"]["orphaned"] == []
    assert len(out["profiles"]["frogs"]["orphaned"]) == 1
    assert out["totals"]["orphaned"] == 1


def test_orphans_are_grouped_for_reporting(tmp_path):
    """orphaned_by_species counts a profile's orphaned verdicts by scientific name."""
    store = _make_store(tmp_path / "birds.sqlite", [])
    rows = [("birds", LOC_1, f"{i}.WAV", 1000, "Ninox novaeseelandiae", 0.9, "reject")
            for i in range(5)]
    rows.append(("birds", LOC_1, "x.WAV", 1000, "Zapornia pusilla", 0.9, "reject"))
    rv = _make_reviews(tmp_path / "reviews.sqlite", rows)
    out = rec.reconcile(rv, {"birds": store})
    by_sp = out["profiles"]["birds"]["orphaned_by_species"]
    assert by_sp["Ninox novaeseelandiae"] == 5
    assert by_sp["Zapornia pusilla"] == 1


def test_applied_exclusions_are_read_from_the_toml_not_a_doc(tmp_path):
    """applied_exclusions() returns each site's [exclude] species from profiles/<site>.toml."""
    prof = tmp_path / "profiles"
    prof.mkdir()
    (prof / "site-a.toml").write_text(
        '[exclude]\nspecies = ["Ninox novaeseelandiae", "Numenius phaeopus"]\n')
    (prof / "site-b.toml").write_text('[exclude]\nspecies = []\n')

    applied = rec.applied_exclusions(["site-a", "site-b"], root=tmp_path)
    assert applied["site-a"] == ["Ninox novaeseelandiae", "Numenius phaeopus"]
    assert applied["site-b"] == []


def test_applied_exclusions_handles_a_missing_profile(tmp_path):
    """A site with no profiles/<site>.toml has no exclusions."""
    (tmp_path / "profiles").mkdir()
    assert rec.applied_exclusions(["nowhere"], root=tmp_path) == {"nowhere": []}


def test_nothing_is_written_to_the_reviews_db(tmp_path):
    """reconcile() leaves the reviews store byte-for-byte unchanged."""
    store = _make_store(tmp_path / "birds.sqlite", [])
    rv = _make_reviews(tmp_path / "reviews.sqlite",
                       [("birds", LOC_1, "a.WAV", 27000, "Ninox boobook", 0.8, "reject")])
    before = rv.read_bytes()
    rec.reconcile(rv, {"birds": store})
    assert rv.read_bytes() == before


# ---------------------------------------------------------------------------
# Reference-clip folders (reconcile_assets)
# ---------------------------------------------------------------------------

def _make_species_folder(clips_root: Path, slug: str, n_clips: int,
                         photo: bool = False) -> Path:
    folder = clips_root / slug
    folder.mkdir(parents=True)
    for i in range(n_clips):
        (folder / f"_REFERENCE_{slug}_XC{1000 + i}_{i}.mp3").write_bytes(b"ID3")
    (folder / "_REFERENCE_source.txt").write_text("source: xeno-canto\n")
    if photo:
        (folder / f"_PHOTO_{slug}_Wikimedia.jpg").write_bytes(b"\xff\xd8")
    return folder


def test_detected_species_assets_are_not_orphans(tmp_path):
    store = _make_store(tmp_path / "perch.sqlite",
                        [(LOC_1, "a.WAV", 27.0, "Ninox boobook", 0.999)])
    clips = tmp_path / "clips"
    _make_species_folder(clips, "Ninox_boobook", 3)
    out = rec.reconcile_assets({"perch": (store, clips)})
    assert out["totals"]["orphan_species"] == 0
    assert out["totals"]["orphan_clips"] == 0


def test_excluded_species_reference_clips_are_reported_as_orphans(tmp_path):
    """Reference audio for a species the store does not hold is an orphan, labelled excluded
    when *exclusions* names it."""
    store = _make_store(tmp_path / "perch.sqlite",
                        [(LOC_1, "a.WAV", 27.0, "Ninox boobook", 0.999)])
    clips = tmp_path / "clips"
    _make_species_folder(clips, "Ninox_boobook", 1)
    _make_species_folder(clips, "Larus_dominicanus", 3)
    out = rec.reconcile_assets({"perch": (store, clips)},
                               exclusions={"Larus dominicanus"})
    assert out["totals"]["orphan_species"] == 1
    assert out["totals"]["orphan_clips"] == 3
    orph = out["profiles"]["perch"]["orphans"][0]
    assert orph["slug"] == "Larus_dominicanus"
    assert orph["n_clips"] == 3
    assert orph["excluded"] is True


def test_orphan_that_is_not_excluded_is_flagged_as_such(tmp_path):
    """An orphan whose species is not in *exclusions* has excluded False."""
    store = _make_store(tmp_path / "perch.sqlite", [])
    clips = tmp_path / "clips"
    _make_species_folder(clips, "Larus_dominicanus", 2)
    out = rec.reconcile_assets({"perch": (store, clips)}, exclusions=set())
    assert out["totals"]["orphan_species"] == 1
    assert out["profiles"]["perch"]["orphans"][0]["excluded"] is False


def test_a_folder_with_no_reference_audio_is_not_an_orphan(tmp_path):
    """A species folder holding only a photo is not an orphan."""
    store = _make_store(tmp_path / "perch.sqlite", [])
    clips = tmp_path / "clips"
    folder = clips / "Larus_dominicanus"
    folder.mkdir(parents=True)
    (folder / "_PHOTO_Larus_dominicanus_Wikimedia.jpg").write_bytes(b"\xff\xd8")
    out = rec.reconcile_assets({"perch": (store, clips)})
    assert out["totals"]["orphan_species"] == 0


def test_a_part_download_is_not_counted_as_a_clip(tmp_path):
    """A `.part` file from an interrupted download is not reference audio (AUDIO_EXTS)."""
    store = _make_store(tmp_path / "perch.sqlite", [])
    clips = tmp_path / "clips"
    folder = clips / "Larus_dominicanus"
    folder.mkdir(parents=True)
    (folder / "_REFERENCE_Larus_dominicanus_XC1_0.mp3.part").write_bytes(b"")
    out = rec.reconcile_assets({"perch": (store, clips)})
    assert out["totals"]["orphan_species"] == 0


def test_missing_store_is_not_read_as_every_asset_orphaned(tmp_path):
    """A profile with no store file reports no orphans."""
    clips = tmp_path / "clips"
    _make_species_folder(clips, "Larus_dominicanus", 3)
    out = rec.reconcile_assets({"perch": (tmp_path / "nope.sqlite", clips)})
    assert out["totals"]["orphan_species"] == 0
    assert out["profiles"]["perch"]["store_available"] is False


def test_missing_clips_tree_is_not_an_error(tmp_path):
    store = _make_store(tmp_path / "perch.sqlite", [])
    out = rec.reconcile_assets({"perch": (store, tmp_path / "no-clips")})
    assert out["totals"]["orphan_species"] == 0


def test_asset_reconciliation_never_deletes(tmp_path):
    """reconcile_assets() leaves an orphan's folder unchanged."""
    store = _make_store(tmp_path / "perch.sqlite", [])
    clips = tmp_path / "clips"
    folder = _make_species_folder(clips, "Larus_dominicanus", 3, photo=True)
    before = sorted(p.name for p in folder.iterdir())
    rec.reconcile_assets({"perch": (store, clips)},
                         exclusions={"Larus dominicanus"})
    assert sorted(p.name for p in folder.iterdir()) == before


def test_orphan_carries_the_scientific_name_not_just_the_slug(tmp_path):
    """An orphan's scientific_name is its folder name with underscores read as spaces."""
    store = _make_store(tmp_path / "perch.sqlite", [])
    clips = tmp_path / "clips"
    _make_species_folder(clips, "Larus_dominicanus", 1)
    out = rec.reconcile_assets({"perch": (store, clips)},
                               exclusions={"Larus dominicanus"})
    assert out["profiles"]["perch"]["orphans"][0]["scientific_name"] == "Larus dominicanus"


# ===================== which review store the report reads ==================

def test_explicit_reviews_path_wins(tmp_path):
    db = tmp_path / "r.sqlite"
    db.write_bytes(b"")
    assert rec.resolve_reviews_db(db, tmp_path) == db


def test_missing_explicit_reviews_path_exits(tmp_path):
    with pytest.raises(SystemExit):
        rec.resolve_reviews_db(tmp_path / "absent.sqlite", None)


def test_snapshot_dir_without_a_snapshot_exits_rather_than_falling_back(tmp_path, monkeypatch):
    """A configured snapshot directory is the store; a dev store is never read in its place."""
    local = tmp_path / "local.sqlite"
    local.write_bytes(b"")
    monkeypatch.setattr(rec_settings, "REVIEWS_DB", local)
    with pytest.raises(SystemExit):
        rec.resolve_reviews_db(None, tmp_path / "backups")


def test_no_snapshot_dir_reads_the_apps_own_store(tmp_path, monkeypatch):
    local = tmp_path / "reviews.sqlite"
    local.write_bytes(b"")
    monkeypatch.setattr(rec_settings, "REVIEWS_DB", local)
    assert rec.resolve_reviews_db(None, None) == local


def test_no_store_anywhere_is_a_clean_exit_with_a_message(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(rec_settings, "REVIEWS_DB", tmp_path / "none.sqlite")
    with pytest.raises(SystemExit) as e:
        rec.resolve_reviews_db(None, None)
    assert e.value.code == 0
    assert "no verdicts to reconcile" in capsys.readouterr().out


# ===================== --profile, unchecked assets, slugs, snapshot choice ==================

def test_only_limits_the_report_to_the_named_profiles(tmp_path):
    reviews = _make_reviews(tmp_path / "r.sqlite", [
        ("perch", LOC_1, "a.WAV", 0, "Corvus mellori", 0.9, "accept"),
        ("birds", LOC_1, "a.WAV", 0, "Corvus mellori", 0.9, "accept")])
    store = _make_store(tmp_path / "perch.sqlite", [(LOC_1, "a.WAV", 0.0, "Corvus mellori", 0.9)])
    out = rec.reconcile(reviews, {"perch": store}, only={"perch"})
    assert list(out["profiles"]) == ["perch"]
    assert out["totals"]["reviewed"] == 1 and out["totals"]["unchecked"] == 0


def test_without_only_a_profile_outside_stores_is_still_reported_unchecked(tmp_path):
    reviews = _make_reviews(tmp_path / "r.sqlite", [
        ("human", LOC_1, "a.WAV", 0, "Corvus mellori", None, "accept")])
    out = rec.reconcile(reviews, {"perch": tmp_path / "perch.sqlite"})
    assert out["profiles"]["human"]["unchecked"] == 1


def test_asset_report_names_unchecked_profiles_instead_of_claiming_clean(tmp_path, capsys):
    clips = tmp_path / "clips"
    _make_species_folder(clips, "Corvus_mellori", 1)
    out = rec.reconcile_assets({"perch": (tmp_path / "absent.sqlite", clips)})
    rec._report_assets(out)
    text = capsys.readouterr().out
    assert "no orphaned reference clips" not in text
    assert "unchecked" in text and "perch" in text


def test_orphan_slug_is_matched_to_its_excluded_name_through_safe(tmp_path):
    """A name with a hyphen or apostrophe round-trips through references.safe(), so the
    slug is matched to the exclusion rather than rebuilt from underscores."""
    store = _make_store(tmp_path / "perch.sqlite", [])
    clips = tmp_path / "clips"
    _make_species_folder(clips, "Genus_sub_species", 1)
    out = rec.reconcile_assets({"perch": (store, clips)},
                               exclusions={"Genus sub-species"})
    o = out["profiles"]["perch"]["orphans"][0]
    assert o["excluded"] is True and o["scientific_name"] == "Genus sub-species"


def test_newest_snapshot_is_the_latest_date_in_the_name_not_the_newest_file(tmp_path):
    old = tmp_path / "reviews-2026-06-17.sqlite"
    new = tmp_path / "reviews-2026-09-06.sqlite"
    for p in (old, new):
        p.write_bytes(b"")
    os.utime(new, (1, 1))                       # the older snapshot was copied in later
    assert rec.newest_snapshot(tmp_path) == new


def test_newest_snapshot_falls_back_to_mtime_without_a_dated_name(tmp_path):
    a = tmp_path / "reviews-premerge.sqlite"
    b = tmp_path / "reviews-postmerge.sqlite"
    a.write_bytes(b"")
    b.write_bytes(b"")
    os.utime(a, (1, 1))
    assert rec.newest_snapshot(tmp_path) == b
