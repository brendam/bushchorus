"""Tests for the taxonomic class axis and species display names."""
from __future__ import annotations

import sqlite3

import pytest

from webapp import charts, db, settings
from webapp.tests._helpers import LOC_1

from .conftest import make_store

# --- Class settings ------------------------------------------------------------

def test_every_class_has_a_label_and_the_default_is_a_class():
    assert set(settings.CLASS_LABELS) == set(settings.CLASSES)
    assert settings.DEFAULT_CLASS in settings.CLASSES


def test_profile_for_class_is_primary_detector():
    assert settings.profile_for_class("bird") == "birds"
    assert settings.profile_for_class("frog") == "frogs"
    assert settings.profile_for_class("mammal") == "perch"
    assert settings.profile_for_class("other") == "perch"


def test_class_detectors_lists_existing_stores(birds_store):
    # the synthetic fixture points every profile's db_path at one file, so all exist
    assert settings.class_detectors("bird") == ["birds", "perch", "birdnet3"]
    assert settings.class_detectors("frog") == ["frogs", "perch", "birdnet3"]
    assert settings.class_detectors("mammal") == ["perch", "birdnet3"]


# --- species_class loader ------------------------------------------------------

@pytest.fixture
def class_csv(tmp_path, monkeypatch):
    p = tmp_path / "species_class.csv"
    p.write_text("scientific_name,class\n"
                 "Corvus mellori,bird\n"
                 "Crinia signifera,frog\n"
                 "Phascolarctos cinereus,mammal\n")
    monkeypatch.setattr(settings.config, "species_class_path", lambda: p)
    db._species_class.cache_clear()
    yield p
    db._species_class.cache_clear()


def test_class_of_maps_known_species(class_csv):
    assert db.class_of("Corvus mellori") == "bird"
    assert db.class_of("Crinia signifera") == "frog"
    assert db.class_of("Phascolarctos cinereus") == "mammal"


def test_class_of_unmapped_is_other(class_csv):
    assert db.class_of("Tiliqua scincoides") == "other"


def test_species_class_missing_file_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(settings.config, "species_class_path",
                        lambda: tmp_path / "nope.csv")
    db._species_class.cache_clear()
    assert db._species_class() == {}
    assert db.class_of("anything") == "other"
    db._species_class.cache_clear()


# --- Cross-store class queries -------------------------------------------------

def _build_store(path, rows):
    """make_store() from (deployment_id, file, start_s, end_s, scientific_name,
    common_name, confidence) tuples."""
    make_store(path, [
        {"deployment_id": dep, "file": f, "start_s": s, "end_s": e,
         "scientific_name": sci, "common_name": com, "confidence": c}
        for (dep, f, s, e, sci, com, c) in rows])


@pytest.fixture
def class_stores(tmp_path, monkeypatch, neutral_deployments):
    """Separate birds and perch stores and a species_class.csv. Every other profile's
    store is missing, so class_detectors() leaves it out."""
    D = LOC_1
    birds = tmp_path / "birds.sqlite"
    perch = tmp_path / "perch.sqlite"
    _build_store(birds, [
        (D, "f1.WAV", 10.0, 13.0, "Corvus mellori", "Little Raven", 0.90),
        (D, "f1.WAV", 20.0, 23.0, "Corvus mellori", "Little Raven", 0.70),
        (D, "f2.WAV", 5.0, 8.0, "Acanthiza reguloides", "Buff-rumped Thornbill", 0.6),
    ])
    _build_store(perch, [
        (D, "f1.WAV", 9.0, 14.0, "Corvus mellori", "Little Raven", 0.999),  # overlaps birds@10
        # perch-only bird
        (D, "f3.WAV", 1.0, 6.0, "Anas superciliosa", "Pacific Black Duck", 0.999),
        (D, "f4.WAV", 2.0, 7.0, "Phascolarctos cinereus", "Koala", 0.9995),  # mammal
        (D, "f5.WAV", 3.0, 8.0, "Crinia signifera", "Common Froglet", 0.999),  # frog
    ])
    paths = {"birds": birds, "perch": perch}
    monkeypatch.setattr(settings.config, "db_path",
                        lambda profile: paths.get(profile, tmp_path / f"{profile}.sqlite"))
    cc = tmp_path / "species_class.csv"
    cc.write_text("scientific_name,class\nCorvus mellori,bird\n"
                  "Acanthiza reguloides,bird\nAnas superciliosa,bird\n"
                  "Phascolarctos cinereus,mammal\nCrinia signifera,frog\n")
    monkeypatch.setattr(settings.config, "species_class_path", lambda: cc)
    db._species_class.cache_clear()
    yield paths
    db._species_class.cache_clear()


def test_bird_class_unions_both_stores_with_per_detector_counts(class_stores):
    rows = {r["scientific_name"]: r for r in db.species_rows_for_class("bird", None)}
    # The class slice drops Perch's Koala and Common Froglet.
    assert set(rows) == {"Corvus mellori", "Acanthiza reguloides", "Anas superciliosa"}
    assert rows["Corvus mellori"]["counts"] == {"birds": 2, "perch": 1}
    assert rows["Corvus mellori"]["total"] == 2          # max, not summed (would be 3)
    assert rows["Anas superciliosa"]["counts"] == {"perch": 1}   # Perch-only bird surfaces


def test_bird_list_sorted_by_total_desc(class_stores):
    rows = db.species_rows_for_class("bird", None)
    assert rows[0]["scientific_name"] == "Corvus mellori"   # total 2 leads


def test_mammal_class_slices_perch_store(class_stores):
    rows = db.species_rows_for_class("mammal", None)
    assert [r["scientific_name"] for r in rows] == ["Phascolarctos cinereus"]
    assert rows[0]["counts"] == {"perch": 1}


def test_class_detail_merges_counts_and_resolves_perch_only(class_stores):
    d = db.species_detail_for_class("bird", "Pacific Black Duck", None)
    assert d is not None
    assert d["scientific_name"] == "Anas superciliosa" and d["counts"] == {"perch": 1}
    shared = db.species_detail_for_class("bird", "Little Raven", None)
    assert shared is not None
    assert shared["counts"] == {"birds": 2, "perch": 1} and shared["total"] == 2


# --- Cross-store charts --------------------------------------------------------
# Every class_stores row is at hour 10 (DETECTION_DEFAULTS).

def test_index_charts_pool_bird_class(class_stores):
    c = charts.index_charts("bird", None)
    # pooled detections: birds 3 (Corvus x2 + Acanthiza) + perch-bird 2 (Corvus + Anas)
    assert c["total_detections"] == 5
    assert c["species_count"] == 3
    top = dict(zip(c["top_species"]["labels"], c["top_species"]["values"], strict=True))
    assert top["Little Raven"] == 2          # max(birds 2, perch 1), not 3
    assert "Pacific Black Duck" in top       # perch-only bird
    assert c["activity_by_hour"]["values"][10] == 5


def test_index_charts_location_pools_both_stores(class_stores):
    c = charts.index_charts("bird", None)
    loc = dict(zip(c["location_comparison"]["labels"],
                   c["location_comparison"]["values"], strict=True))
    # labels are db.humanise_location() names
    assert loc["Loc 1"] == 5   # 3 birds + 2 perch-bird, all at LOC_1


def test_index_charts_mammal_reads_perch_sliced(class_stores):
    c = charts.index_charts("mammal", None)
    assert c["total_detections"] == 1                       # koala only
    assert c["top_species"]["labels"] == ["Koala"]
    assert c["activity_by_hour"]["values"][10] == 1


def test_species_charts_pool_shared_species(class_stores):
    # Little Raven: birds 2 + perch 1, all at hour 10
    c = charts.species_charts("bird", "Little Raven", None)
    assert c["activity_by_hour"]["values"][10] == 3


def test_species_charts_perch_only_bird_not_empty(class_stores):
    c = charts.species_charts("bird", "Pacific Black Duck", None)
    assert c["activity_by_hour"]["values"][10] == 1


# --- Common-name display lookup ------------------------------------------------
# Perch's non-bird rows carry the scientific name as common_name. species_common.csv
# gives the display name, and the scientific name stays the query key.

@pytest.fixture
def common_csv(tmp_path, monkeypatch):
    p = tmp_path / "species_common.csv"
    p.write_text("scientific_name,common_name\n"
                 "# a comment line\n"
                 "Phascolarctos cinereus,Koala\n"
                 "Vulpes vulpes,Red Fox\n")
    monkeypatch.setattr(settings.config, "species_common_path", lambda: p)
    monkeypatch.setattr(settings.config, "species_common_overrides_path",
                        lambda: tmp_path / "no_overrides.csv")
    db._species_common.cache_clear()
    db._species_common_overrides.cache_clear()
    yield p
    db._species_common.cache_clear()
    db._species_common_overrides.cache_clear()


def test_display_name_uses_lookup_when_common_is_scientific(common_csv):
    # a common_name equal to the scientific name, or None, uses species_common.csv
    assert db.display_name_for("Phascolarctos cinereus", "Phascolarctos cinereus") == "Koala"
    assert db.display_name_for("Vulpes vulpes", None) == "Red Fox"


def test_display_name_keeps_real_common_name(common_csv):
    assert db.display_name_for("Corvus mellori", "Little Raven") == "Little Raven"


def test_display_name_falls_back_to_scientific_when_unmapped(common_csv):
    assert db.display_name_for("Tiliqua scincoides", "Tiliqua scincoides") == "Tiliqua scincoides"


def test_species_common_missing_file_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(settings.config, "species_common_path",
                        lambda: tmp_path / "nope.csv")
    monkeypatch.setattr(settings.config, "species_common_overrides_path",
                        lambda: tmp_path / "nope2.csv")
    db._species_common.cache_clear()
    db._species_common_overrides.cache_clear()
    assert db._species_common() == {}
    db._species_common.cache_clear()
    db._species_common_overrides.cache_clear()


def test_curated_overrides_win_over_auto(tmp_path, monkeypatch):
    auto = tmp_path / "species_common.csv"
    auto.write_text("scientific_name,common_name\n"
                    "Tachyspiza fasciata,Malachra\n"        # ALA's wrong auto value
                    "Phascolarctos cinereus,Koala\n")
    ov = tmp_path / "common_overrides.csv"
    ov.write_text("scientific_name,common_name\n# curated\n"
                  "Tachyspiza fasciata,Brown Goshawk\n")
    monkeypatch.setattr(settings.config, "species_common_path", lambda: auto)
    monkeypatch.setattr(settings.config, "species_common_overrides_path", lambda: ov)
    db._species_common.cache_clear()
    db._species_common_overrides.cache_clear()
    assert db.display_name_for("Tachyspiza fasciata", "Tachyspiza fasciata") == "Brown Goshawk"
    assert db.display_name_for("Phascolarctos cinereus", "Phascolarctos cinereus") == "Koala"
    db._species_common.cache_clear()
    db._species_common_overrides.cache_clear()


def test_curated_override_wins_over_real_but_wrong_store_name(tmp_path, monkeypatch):
    ov = tmp_path / "common_overrides.csv"
    ov.write_text("scientific_name,common_name\n# curated\n"
                  "Canis familiaris,Dingo/Dog\n")
    monkeypatch.setattr(settings.config, "species_common_path",
                        lambda: tmp_path / "none.csv")
    monkeypatch.setattr(settings.config, "species_common_overrides_path", lambda: ov)
    db._species_common.cache_clear()
    db._species_common_overrides.cache_clear()
    assert db.display_name_for("Canis familiaris", "Dog") == "Dingo/Dog"
    # A species with no override keeps the store's common_name.
    assert db.display_name_for("Corvus mellori", "Little Raven") == "Little Raven"
    db._species_common.cache_clear()
    db._species_common_overrides.cache_clear()


def test_class_rows_carry_display_name(class_stores, tmp_path, monkeypatch):
    with sqlite3.connect(class_stores["perch"]) as con:
        con.execute("UPDATE detections SET common_name = scientific_name "
                    "WHERE scientific_name = 'Phascolarctos cinereus'")
    p = tmp_path / "species_common.csv"
    p.write_text("scientific_name,common_name\nPhascolarctos cinereus,Koala\n")
    monkeypatch.setattr(settings.config, "species_common_path", lambda: p)
    monkeypatch.setattr(settings.config, "species_common_overrides_path",
                        lambda: tmp_path / "no_overrides.csv")
    db._species_common.cache_clear()
    db._species_common_overrides.cache_clear()
    rows = {r["scientific_name"]: r for r in db.species_rows_for_class("mammal", None)}
    assert rows["Phascolarctos cinereus"]["display_name"] == "Koala"
    # bird with a real common name keeps it as display_name
    brows = {r["scientific_name"]: r for r in db.species_rows_for_class("bird", None)}
    assert brows["Corvus mellori"]["display_name"] == "Little Raven"
    db._species_common.cache_clear()
    db._species_common_overrides.cache_clear()
