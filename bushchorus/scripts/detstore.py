"""Builder for a profile's detections.sqlite store, the indexes it is built with, and
read-only access to a store.

build_detections_db() writes a sibling temp file and os.replace()s it over the store. The
store is a single non-WAL file, which is what makes that one replace atomic.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

_CREATE_TABLE = """CREATE TABLE detections (
    site TEXT, location TEXT, deployment_id TEXT, file TEXT,
    detection_datetime TEXT, date TEXT, hour INTEGER,
    start_s REAL, end_s REAL,
    scientific_name TEXT, common_name TEXT, confidence REAL,
    lat TEXT, lon TEXT)"""

# Every index the store is built with. Where the store is read-only, db.ensure_indexes()
# cannot create any, so this set must include every index it expects (test_detstore.py).
_INDEXES = {
    # core query paths (species / location / time)
    "idx_species": "CREATE INDEX idx_species ON detections(common_name)",
    "idx_loc": "CREATE INDEX idx_loc ON detections(location)",
    "idx_dt": "CREATE INDEX idx_dt ON detections(detection_datetime)",
    # the webapp's scaling indexes (db.SCALING_INDEXES)
    "idx_dep": "CREATE INDEX idx_dep ON detections(deployment_id)",
    "idx_sci": "CREATE INDEX idx_sci ON detections(scientific_name)",
    "idx_hour": "CREATE INDEX idx_hour ON detections(hour)",
    "idx_conf": "CREATE INDEX idx_conf ON detections(confidence)",
    "idx_sp_conf": "CREATE INDEX idx_sp_conf ON detections(common_name, confidence)",
    # Per-clip window lookup: equality on deployment_id and file, range on start_s.
    "idx_dep_file_start":
        "CREATE INDEX idx_dep_file_start ON detections(deployment_id, file, start_s)",
}


def connect_ro(path) -> sqlite3.Connection:
    """Read-only connection to the SQLite file at *path*."""
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def store_species(db_path) -> set[str]:
    """Distinct scientific names in a detection store, empty when the store is absent."""
    if not Path(db_path).exists():
        return set()
    con = connect_ro(db_path)
    try:
        return {r[0] for r in con.execute(
            "SELECT DISTINCT scientific_name FROM detections") if r[0]}
    finally:
        con.close()


def build_detections_db(db_path, rows: list[dict], cols: list[str]) -> None:
    """Rebuild the detections store at *db_path* from *rows*, atomically. Columns that
    *cols* leaves out stay NULL. A failure before the swap leaves the old store."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_name(db_path.name + ".tmp")
    tmp_path.unlink(missing_ok=True)            # clear any stale temp from a prior crash

    con = sqlite3.connect(tmp_path)
    try:
        con.execute(_CREATE_TABLE)
        con.executemany(
            f"INSERT INTO detections ({','.join(cols)}) "
            f"VALUES ({','.join('?' * len(cols))})",
            [tuple(r[c] for c in cols) for r in rows])
        for ddl in _INDEXES.values():
            con.execute(ddl)
        con.commit()
    finally:
        con.close()

    os.replace(tmp_path, db_path)               # atomic swap (same directory)
