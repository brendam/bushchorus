"""db.all_species() and db.classes_with_data() refresh when a detection store changes on disk."""
from __future__ import annotations

import os
import sqlite3

from webapp import db, settings
from webapp.tests._helpers import LOC_1

from .conftest import build_detections_store


def _bump_mtime(path) -> None:
    """Advance the file's mtime past the filesystem's timestamp resolution."""
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))


def _add_row(path, sci: str, common: str) -> None:
    """Add one detection of *sci* to the store at *path* and advance its mtime."""
    con = sqlite3.connect(path)
    con.execute(
        "INSERT INTO detections (site, location, deployment_id, file, "
        "detection_datetime, date, hour, start_s, end_s, scientific_name, "
        "common_name, confidence, lat, lon) "
        "VALUES ('site-a','loc-1',?,'f9.WAV','2024-09-15T07:00:00+10:00',"
        "'2024-09-15',7,0.0,3.0,?,?,0.91,'','')", (LOC_1, sci, common))
    con.commit()
    con.close()
    _bump_mtime(path)


# --- all_species ---------------------------------------------------------------
def test_all_species_picks_up_a_reshipped_store(birds_store):
    before = {s["scientific_name"] for s in db.all_species()}
    assert "Ninox strenua" not in before

    _add_row(birds_store, "Ninox strenua", "Powerful Owl")

    after = {s["scientific_name"] for s in db.all_species()}
    assert "Ninox strenua" in after


def test_all_species_serves_the_cache_when_the_store_is_unchanged(birds_store):
    first = db.all_species()
    hits = db._all_species_cached.cache_info().hits
    second = db.all_species()
    assert second == first
    assert db._all_species_cached.cache_info().hits == hits + 1


def test_all_species_still_tolerates_a_missing_store(birds_store, monkeypatch, tmp_path):
    """A store that appears after the first call is picked up."""
    missing = tmp_path / "not-shipped-yet.sqlite"
    real = settings.config.db_path

    def one_missing(profile):
        return missing if profile == "perch" else real(profile)

    monkeypatch.setattr(settings.config, "db_path", one_missing)
    names = {s["scientific_name"] for s in db.all_species()}
    assert "Acanthiza reguloides" in names  # the existing stores still answer

    build_detections_store(missing)  # the missing store is built
    _add_row(missing, "Ninox strenua", "Powerful Owl")
    assert "Ninox strenua" in {s["scientific_name"] for s in db.all_species()}


# --- classes_with_data ---------------------------------------------------------
def test_classes_with_data_picks_up_a_reshipped_store(birds_store, tmp_path, monkeypatch):
    # a species_class map in which the fox, added below, is the one mammal
    cls_csv = tmp_path / "species_class.csv"
    cls_csv.write_text("scientific_name,class\n"
                       "Acanthiza reguloides,bird\n"
                       "Gymnorhina tibicen,bird\n"
                       "Malurus cyaneus,bird\n"
                       "Vulpes vulpes,mammal\n")
    monkeypatch.setattr(settings.config, "species_class_path", lambda: cls_csv)
    db._species_class.cache_clear()
    try:
        assert "mammal" not in db.classes_with_data()

        _add_row(birds_store, "Vulpes vulpes", "Red Fox")

        assert "mammal" in db.classes_with_data()
    finally:
        db._species_class.cache_clear()


def test_classes_with_data_serves_the_cache_when_the_store_is_unchanged(birds_store):
    first = db.classes_with_data()
    hits = db._classes_with_data_cached.cache_info().hits
    second = db.classes_with_data()
    assert second == first
    assert db._classes_with_data_cached.cache_info().hits == hits + 1
