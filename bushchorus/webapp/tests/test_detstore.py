"""Tests for detstore.build_detections_db(): its indexes and the atomic replace of the store."""
import sqlite3

import pytest

import detstore
from webapp import db
from webapp.tests._helpers import LOC_1

COLS = ["site", "location", "deployment_id", "file", "detection_datetime",
        "date", "hour", "start_s", "end_s", "scientific_name",
        "common_name", "confidence", "lat", "lon"]


def _row(common, conf):
    return {"site": "site-a", "location": "loc-1",
            "deployment_id": LOC_1, "file": "f1.WAV",
            "detection_datetime": "2024-09-12T10:00:00+10:00", "date": "2024-09-12",
            "hour": 10, "start_s": 39.0, "end_s": 42.0,
            "scientific_name": "Acanthiza reguloides", "common_name": common,
            "confidence": conf, "lat": "", "lon": ""}


def _count(db_path):
    con = sqlite3.connect(db_path)
    try:
        return con.execute("SELECT COUNT(*) FROM detections").fetchone()[0]
    finally:
        con.close()


def test_build_writes_store_and_indexes(tmp_path):
    db = tmp_path / "detections.sqlite"
    detstore.build_detections_db(db, [_row("Buff-rumped Thornbill", 0.9),
                                      _row("Australian Magpie", 0.6)], COLS)
    assert db.exists()
    assert _count(db) == 2
    con = sqlite3.connect(db)
    idx = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='index'")}
    con.close()
    assert {"idx_species", "idx_loc", "idx_dt"} <= idx


def test_build_ships_all_scaling_indexes(tmp_path):
    """A built store has every index in db.SCALING_INDEXES. The deployed store is read-only,
    so db.ensure_indexes() cannot add one at startup."""
    store = tmp_path / "detections.sqlite"
    detstore.build_detections_db(store, [_row("Buff-rumped Thornbill", 0.9)], COLS)
    con = sqlite3.connect(store)
    idx = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='index'")}
    con.close()
    assert set(db.SCALING_INDEXES) <= idx


def test_indexes_superset_of_webapp_scaling_set():
    assert set(db.SCALING_INDEXES) <= set(detstore._INDEXES)


def test_composite_window_index_shipped(tmp_path):
    """idx_dep_file_start is in both index sets, on (deployment_id, file, start_s) in order."""
    assert "idx_dep_file_start" in db.SCALING_INDEXES
    assert "idx_dep_file_start" in detstore._INDEXES
    store = tmp_path / "detections.sqlite"
    detstore.build_detections_db(store, [_row("Buff-rumped Thornbill", 0.9)], COLS)
    con = sqlite3.connect(store)
    cols = [r[2] for r in con.execute("PRAGMA index_info('idx_dep_file_start')")]
    con.close()
    assert cols == ["deployment_id", "file", "start_s"]


def test_successful_build_leaves_no_tmp(tmp_path):
    db = tmp_path / "detections.sqlite"
    detstore.build_detections_db(db, [_row("Superb Fairywren", 0.77)], COLS)
    assert not (tmp_path / "detections.sqlite.tmp").exists()


def test_failed_rebuild_preserves_existing_store(tmp_path):
    db = tmp_path / "detections.sqlite"
    detstore.build_detections_db(db, [_row("Buff-rumped Thornbill", 0.9)], COLS)
    assert _count(db) == 1

    bad = [{"site": "x"}]  # a row without the other columns raises KeyError
    with pytest.raises(KeyError):
        detstore.build_detections_db(db, bad, COLS)

    assert db.exists()
    assert _count(db) == 1


def test_rebuild_replaces_content(tmp_path):
    db = tmp_path / "detections.sqlite"
    detstore.build_detections_db(db, [_row("A", 0.1), _row("B", 0.2)], COLS)
    detstore.build_detections_db(db, [_row("C", 0.3)], COLS)
    assert _count(db) == 1
    con = sqlite3.connect(db)
    names = {r[0] for r in con.execute("SELECT common_name FROM detections")}
    con.close()
    assert names == {"C"}
