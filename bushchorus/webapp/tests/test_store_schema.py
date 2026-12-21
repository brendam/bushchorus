"""The conftest detection store's columns, checked against step03_aggregate.py."""
from __future__ import annotations

import ast
import pathlib

import pytest

from .conftest import DETECTION_COLUMNS, DETECTION_DEFAULTS, make_store

# The pipeline script whose iter_detections() row dict sets the detections columns.
_AGGREGATE = (pathlib.Path(__file__).resolve().parents[2]
              / "scripts" / "step03_aggregate.py")


def _aggregator_columns() -> list[str]:
    """The keys of the dict iter_detections() yields, in source order, read from its AST."""
    tree = ast.parse(_AGGREGATE.read_text())
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "iter_detections")
    yields = [n for n in ast.walk(fn)
              if isinstance(n, ast.Yield) and isinstance(n.value, ast.Dict)]
    assert len(yields) == 1, f"expected one dict yield in iter_detections, got {len(yields)}"
    d = yields[0].value
    assert isinstance(d, ast.Dict)
    # Each key must be a literal. A `**` unpacking entry has a None key and fails here.
    keys = []
    for k in d.keys:
        assert isinstance(k, ast.Constant), ast.dump(d)
        keys.append(k.value)
    return keys


@pytest.mark.skipif(not _AGGREGATE.exists(),
                    reason="scripts/step03_aggregate.py absent (webapp published standalone)")
def test_fake_store_columns_match_the_aggregator():
    assert list(DETECTION_COLUMNS) == _aggregator_columns()


def test_every_column_has_a_default():
    assert set(DETECTION_DEFAULTS) == set(DETECTION_COLUMNS)


def test_make_store_writes_the_pinned_columns(tmp_path):
    import sqlite3
    path = tmp_path / "detections.sqlite"
    make_store(path, [{"file": "f9.WAV", "confidence": 0.42}])
    con = sqlite3.connect(path)
    try:
        cols = [r[1] for r in con.execute("PRAGMA table_info(detections)")]
        row = dict(zip(cols, con.execute("SELECT * FROM detections").fetchone(),
                       strict=True))
    finally:
        con.close()
    assert cols == list(DETECTION_COLUMNS)
    assert row["file"] == "f9.WAV" and row["confidence"] == 0.42
    assert row["scientific_name"] == DETECTION_DEFAULTS["scientific_name"]
