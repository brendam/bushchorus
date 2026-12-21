"""Tests for heard_span, the audio span a reviewer had listened to when a verdict was saved."""
from __future__ import annotations

import pytest

from webapp import reviews
from webapp.tests._helpers import LOC_1


def _save(verdict: str = "accept", heard_span=None):
    reviews.set_verdict(
        profile="perch", deployment_id=LOC_1,
        file="f1.WAV", start_s=10.0, scientific_name="Gymnorhina tibicen",
        common_name="Australian Magpie", confidence=0.9,
        verdict=verdict, heard_span=heard_span)


def _history():
    return reviews.get_history(
        profile="perch", deployment_id=LOC_1, file="f1.WAV",
        start_s=10.0, scientific_name="Gymnorhina tibicen")


def test_heard_span_roundtrips_to_history(review_dir):
    reviews.init_db()
    _save(heard_span=[7.0, 21.0])
    h = _history()
    assert h[-1]["heard_span"] == [7.0, 21.0]


def test_none_leaves_stored_span_and_history_records_the_raw_event(review_dir):
    reviews.init_db()
    _save(heard_span=[7.0, 21.0])
    _save(verdict="reject", heard_span=None)
    h = _history()
    assert h[-1]["heard_span"] is None
    assert h[0]["heard_span"] == [7.0, 21.0]     # the first save's span, kept as sent


@pytest.mark.parametrize("bad", [[1.0], [1.0, 2.0, 3.0], [5.0, 5.0],
                                 [9.0, 3.0], ["a", "b"], "7-21", 7.0])
def test_invalid_heard_span_rejected(review_dir, bad):
    reviews.init_db()
    with pytest.raises(ValueError):
        _save(heard_span=bad)


def test_fresh_db_has_the_heard_span_column(review_dir):
    reviews.init_db()
    import sqlite3
    con = sqlite3.connect(reviews.settings.REVIEWS_DB)
    assert con.execute("PRAGMA user_version").fetchone()[0] == reviews.SCHEMA_VERSION
    cols = {r[1] for r in con.execute("PRAGMA table_info(review)")}
    assert "heard_span" in cols
    con.close()
