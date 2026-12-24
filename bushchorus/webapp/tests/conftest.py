"""Shared fixtures for the webapp tests. Run from the bushchorus directory:

    python -m pytest webapp/tests -q
"""
from __future__ import annotations

import sqlite3

import pytest

from webapp import settings
from webapp.tests._helpers import LOC_1, LOC_2


@pytest.fixture(autouse=True)
def _no_prewarm(monkeypatch):
    """Turn off the lifespan's cache pre-warm. Its background thread reads the
    config.db_path stores, which a test's monkeypatch can remove under it."""
    monkeypatch.setenv("BUSHCHORUS_PREWARM", "0")


@pytest.fixture(autouse=True)
def _isolate_nas_dir(tmp_path_factory, monkeypatch):
    """Point NAS_AUDIO_DIR at a missing directory, so no test reads a mounted audio mirror."""
    d = tmp_path_factory.mktemp("no-nas")
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", d / "absent")


@pytest.fixture
def review_dir(tmp_path, monkeypatch):
    """A tmp_path REVIEW_DIR holding the review store and the clip cache."""
    d = tmp_path / "review"
    monkeypatch.setattr(settings, "REVIEW_DIR", d)
    monkeypatch.setattr(settings, "REVIEWS_DB", d / "reviews.sqlite")
    monkeypatch.setattr(settings, "CLIP_CACHE_DIR", d / "clip-cache")
    return d


@pytest.fixture
def synonym_table(tmp_path, monkeypatch):
    """A synonyms.csv that maps Calyptorhynchus funereus to Zanda funerea."""
    from webapp import db
    path = tmp_path / "synonyms.csv"
    path.write_text("scientific_name,canonical_name\n"
                    "Calyptorhynchus funereus,Zanda funerea\n")
    monkeypatch.setattr(settings.config, "synonyms_path", lambda: path)
    for fn in (db._synonyms, db._synonyms_reverse):
        fn.cache_clear()
    yield path
    for fn in (db._synonyms, db._synonyms_reverse):
        fn.cache_clear()


# --- Synthetic detection store -------------------------------------------------
# Each row's deployment_id must be one the neutral_deployments fixture registers.

# birds_store's rows, in DETECTION_COLUMNS order without lat and lon. Thornbill and
# Magpie share the f1.WAV window at 39 s.
SYNTH_ROWS = [
    ("site-a", "loc-1", LOC_1, "f1.WAV", "2024-09-12T10:00:00+10:00",
     "2024-09-12", 10, 39.0, 42.0, "Acanthiza reguloides", "Buff-rumped Thornbill", 0.95),
    ("site-a", "loc-1", LOC_1, "f2.WAV", "2024-09-12T11:00:00+10:00",
     "2024-09-12", 11, 10.0, 13.0, "Acanthiza reguloides", "Buff-rumped Thornbill", 0.55),
    ("site-a", "loc-2", LOC_2, "f3.WAV", "2024-09-13T09:00:00+10:00",
     "2024-09-13", 9, 5.0, 8.0, "Acanthiza reguloides", "Buff-rumped Thornbill", 0.80),
    ("site-a", "loc-2", LOC_2, "f3.WAV", "2024-09-13T09:30:00+10:00",
     "2024-09-13", 9, 20.0, 23.0, "Acanthiza reguloides", "Buff-rumped Thornbill", 0.70),
    ("site-a", "loc-1", LOC_1, "f1.WAV", "2024-09-12T10:00:00+10:00",
     "2024-09-12", 10, 39.0, 42.0, "Gymnorhina tibicen", "Australian Magpie", 0.88),
    ("site-a", "loc-1", LOC_1, "f4.WAV", "2024-09-12T14:00:00+10:00",
     "2024-09-12", 14, 1.0, 4.0, "Gymnorhina tibicen", "Australian Magpie", 0.60),
    ("site-a", "loc-2", LOC_2, "f5.WAV", "2024-09-14T08:00:00+10:00",
     "2024-09-14", 8, 2.0, 5.0, "Malurus cyaneus", "Superb Fairywren", 0.77),
]


# --- The detections-table DDL --------------------------------------------------
# make_store() builds every synthetic store from these columns. test_store_schema.py
# checks them against the columns step03_aggregate.py writes.
DETECTION_COLUMNS = (
    "site", "location", "deployment_id", "file",
    "detection_datetime", "date", "hour",
    "start_s", "end_s",
    "scientific_name", "common_name", "confidence",
    "lat", "lon",
)

_DETECTION_TYPES = {
    "hour": "INTEGER", "start_s": "REAL", "end_s": "REAL", "confidence": "REAL",
}

DETECTION_DDL = "CREATE TABLE detections (\n  " + ",\n  ".join(
    f"{c} {_DETECTION_TYPES.get(c, 'TEXT')}" for c in DETECTION_COLUMNS) + ")"

# Values for the columns a dict row to make_store() leaves out.
DETECTION_DEFAULTS = {
    "site": "site-a", "location": "loc-1", "deployment_id": LOC_1,
    "file": "f1.WAV", "detection_datetime": "2024-09-12T10:00:00+10:00",
    "date": "2024-09-12", "hour": 10,
    "start_s": 0.0, "end_s": 3.0,
    "scientific_name": "Acanthiza reguloides", "common_name": "Buff-rumped Thornbill",
    "confidence": 0.9, "lat": "", "lon": "",
}


def make_store(path, rows) -> None:
    """Build a detections.sqlite at *path*. A row is a DETECTION_COLUMNS-length
    sequence or a dict of columns, with DETECTION_DEFAULTS filling the rest."""
    con = sqlite3.connect(path)
    try:
        con.execute(DETECTION_DDL)
        con.executemany(
            "INSERT INTO detections ({}) VALUES ({})".format(
                ", ".join(DETECTION_COLUMNS), ",".join("?" * len(DETECTION_COLUMNS))),
            [_row_values(r) for r in rows])
        con.commit()
    finally:
        con.close()


def _row_values(row):
    if isinstance(row, dict):
        unknown = set(row) - set(DETECTION_COLUMNS)
        if unknown:
            raise KeyError(f"not detections columns: {sorted(unknown)}")
        return tuple({**DETECTION_DEFAULTS, **row}[c] for c in DETECTION_COLUMNS)
    if len(row) != len(DETECTION_COLUMNS):
        raise ValueError(
            f"row has {len(row)} values, expected {len(DETECTION_COLUMNS)}: {row!r}")
    return tuple(row)


def build_detections_store(path) -> None:
    """Write SYNTH_ROWS into a detections.sqlite at *path*, with lat and lon blank."""
    make_store(path, [r + ("", "") for r in SYNTH_ROWS])


# --- Multi-grid stores: birds and frogs on a 3 s grid, perch on a 5 s grid ------
# In f1.WAV the perch window overlaps the 3 s window at 39 s without containing it.
# In f6.WAV the perch window contains the birds window at 40 s, and the one at 43 s
# straddles its end.
_MG_ROWS = {
    "birds": [
        (LOC_1, "f1.WAV", 39.0, 42.0, "Acanthiza reguloides", "Buff-rumped Thornbill", 0.95),
        (LOC_1, "f1.WAV", 39.0, 42.0, "Gymnorhina tibicen", "Australian Magpie", 0.88),
        (LOC_1, "f6.WAV", 40.0, 43.0, "Malurus cyaneus", "Superb Fairywren", 0.77),
        (LOC_1, "f6.WAV", 43.0, 46.0, "Colluricincla harmonica", "Grey Shrike-thrush", 0.66),
    ],
    "frogs": [
        (LOC_1, "f1.WAV", 39.0, 42.0, "Crinia signifera", "Common Eastern Froglet", 0.90),
    ],
    "perch": [
        (LOC_1, "f1.WAV", 38.0, 43.0, "Vulpes vulpes", "Red Fox", 0.999),
        (LOC_1, "f6.WAV", 39.0, 44.0, "Phascolarctos cinereus", "Koala", 0.999),
    ],
}
_MG_CLASS = {
    "Acanthiza reguloides": "bird", "Gymnorhina tibicen": "bird",
    "Malurus cyaneus": "bird", "Colluricincla harmonica": "bird",
    "Crinia signifera": "frog",
    "Vulpes vulpes": "mammal", "Phascolarctos cinereus": "mammal",
}


def _build_mg_store(path, rows) -> None:
    make_store(path, [
        {"deployment_id": dep, "file": f, "start_s": s, "end_s": e,
         "scientific_name": sci, "common_name": com, "confidence": c}
        for (dep, f, s, e, sci, com, c) in rows])


@pytest.fixture
def multigrid_store(tmp_path, monkeypatch, neutral_deployments):
    """Birds, frogs and perch detection stores, one per profile, and a species_class.csv
    for their species."""
    paths = {}
    for prof, rows in _MG_ROWS.items():
        p = tmp_path / f"{prof}.sqlite"
        _build_mg_store(p, rows)
        paths[prof] = p
    monkeypatch.setattr(settings.config, "db_path",
                        lambda profile: paths.get(profile, tmp_path / f"no-{profile}.sqlite"))

    cls_csv = tmp_path / "species_class.csv"
    with open(cls_csv, "w") as fh:
        fh.write("scientific_name,class\n")
        for sci, cls in _MG_CLASS.items():
            fh.write(f"{sci},{cls}\n")
    monkeypatch.setattr(settings.config, "species_class_path", lambda: cls_csv)

    from webapp import db
    db._species_class.cache_clear()
    yield paths
    db._species_class.cache_clear()


@pytest.fixture
def birds_store(tmp_path, monkeypatch, neutral_deployments):
    """The SYNTH_ROWS store, which config.db_path returns for every profile."""
    path = tmp_path / "detections.sqlite"
    build_detections_store(path)
    monkeypatch.setattr(settings.config, "db_path", lambda profile: path)
    # With no species_class map the multi-class slices of 'bird' are empty, so species counts
    # come through birds only. A clip pool over class_detectors("bird") holds each detection
    # once per detector.
    from webapp import db
    monkeypatch.setattr(settings.config, "species_class_path",
                        lambda: tmp_path / "no_species_class.csv")
    # Display names and recording effort read files under tmp_path.
    overrides = tmp_path / "common_overrides.csv"
    overrides.write_text("scientific_name,common_name\nMalurus cyaneus,Superb Fairy-wren\n")
    monkeypatch.setattr(settings.config, "species_common_overrides_path", lambda: overrides)
    monkeypatch.setattr(settings.config, "species_common_path",
                        lambda: tmp_path / "no_species_common.csv")
    monkeypatch.setattr(settings.config, "REPORTS", tmp_path / "reports")
    caches = (db._species_class, db._species_common, db._species_common_overrides)
    for c in caches:
        c.cache_clear()
    yield path
    for c in caches:
        c.cache_clear()


# --- Shared TestClient ---------------------------------------------------------

@pytest.fixture
def client(birds_store, review_dir):
    """A TestClient over birds_store and review_dir. Entering it runs the app lifespan,
    which creates the review store and indexes birds_store."""
    from fastapi.testclient import TestClient

    from webapp.app import app
    with TestClient(app) as c:
        yield c
