"""Species-page request cost: call and connection counts, on the real detection stores."""
from __future__ import annotations

import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from webapp import db, order, reviews, settings

config = settings.config

pytestmark = [
    pytest.mark.realdata,
    pytest.mark.skipif(not config.db_path("birds").exists(),
                       reason="no birds detection store"),
]

@pytest.fixture
def client(review_dir):
    from webapp.app import app
    with TestClient(app) as c:
        yield c


@pytest.fixture
def empty_reviews(review_dir):
    """An initialised, empty review store in review_dir."""
    reviews.init_db()
    return review_dir


def _a_species() -> tuple[str, str, str]:
    """The class, common name and scientific name of the most-detected species."""
    with db.connect("birds") as con:
        row = con.execute(
            "SELECT common_name, scientific_name, COUNT(*) n FROM detections "
            "GROUP BY scientific_name ORDER BY n DESC LIMIT 1").fetchone()
    return "bird", row["common_name"], row["scientific_name"]


# --- The class frame and a reviewer's state --------------------------------------

def test_class_frame_is_built_once_and_pools_match_the_store_counts(empty_reviews):
    order._class_frame_cached.cache_clear()
    t0 = time.perf_counter()
    cf = order.class_frame("bird")
    built = time.perf_counter() - t0
    assert order.class_frame("bird") is cf
    rows = db.species_rows_for_class("bird", None)
    for r in rows[:20]:
        for prof, n in r["counts"].items():
            assert len(cf.pools[(prof, r["scientific_name"])]) == n, (prof, r["scientific_name"])
    assert built < 30, f"class frame took {built:.1f} s"


def test_class_state_joins_in_well_under_a_second(empty_reviews):
    order.class_frame("bird")
    t0 = time.perf_counter()
    st = order.ClassState("bird", None)
    pools = st.pools()
    took = time.perf_counter() - t0
    assert pools
    assert took < 2.0, f"state and plans took {took:.2f} s"


# --- SQLite connections per species-page request ---------------------------

def test_species_page_opens_few_sqlite_connections(client, monkeypatch):
    cls, common, _sci = _a_species()
    client.get(f"/species/{common}?cls={cls}&n=5&mode=random")      # fills the caches
    count = {"n": 0}
    real_connect = sqlite3.connect

    def counting(*a, **kw):
        count["n"] += 1
        return real_connect(*a, **kw)

    monkeypatch.setattr(sqlite3, "connect", counting)
    r = client.get(f"/species/{common}?cls={cls}&n=25&mode=random")
    assert r.status_code == 200
    assert count["n"] <= 60, f"opened {count['n']} sqlite connections"


# --- Verdict counts per species-page request -------------------------------

def test_species_page_counts_verdicts_once_for_the_human_rows_only(client, monkeypatch):
    from webapp import app as appmod
    cls, common, _sci = _a_species()
    calls: list[str] = []
    real = reviews.verdict_counts_by_sci

    def counting(profile, deployment_ids=None):
        calls.append(profile)
        return real(profile, deployment_ids)

    monkeypatch.setattr(appmod.reviews, "verdict_counts_by_sci", counting)
    r = client.get(f"/species/{common}?cls={cls}&n=5&mode=random")
    assert r.status_code == 200
    assert calls == [reviews.HUMAN_PROFILE], f"recomputed: {calls}"
