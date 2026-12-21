"""Route tests against the configured detection stores, which they only read."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from webapp import settings

config = settings.config

pytestmark = [
    pytest.mark.realdata,
    pytest.mark.skipif(not config.db_path("birds").exists(),
                       reason="no birds detection store"),
]


@pytest.fixture
def client(review_dir):
    """A client over the configured detection stores, with a tmp_path review store."""
    from webapp.app import app
    with TestClient(app) as c:
        yield c


def test_index_detector_column_shows_that_detectors_count(client):
    from webapp import db
    rows = db.species_rows_for_class("bird", None)
    multi = next((r for r in rows if len(r["counts"]) > 1), None)
    if multi is None:
        pytest.skip("no species detected by >1 detector in this store")
    html = client.get("/?cls=bird&scope=all&sort=frequency").text
    for prof, cnt in multi["counts"].items():
        assert f'data-detector="{prof}">{cnt:,}</td>' in html


def test_species_page_shows_conservation_status(client):
    from webapp import db
    csv_path = settings.config.reports_dir("birds") / "conservation_status.csv"
    if not csv_path.exists():
        pytest.skip("conservation_status.csv not fetched")
    names = {r["common_name"] for r in db.species_rows_for_class("bird", None)}
    if "Gang-gang Cockatoo" not in names:
        pytest.skip("Gang-gang Cockatoo not in store")
    h = client.get("/species/Gang-gang%20Cockatoo?cls=bird&scope=all").text
    assert 'class="constatus' in h
    assert "Endangered" in h
    if "Australian Magpie" not in names:
        pytest.skip("Australian Magpie not in store")
    h2 = client.get("/species/Australian%20Magpie?cls=bird&scope=all").text
    assert "Not listed" in h2


def test_species_page_states_top_definition(client):
    from webapp import db
    name = db.species_rows_for_class("bird", None)[0]["common_name"]   # most abundant
    h = client.get(f"/species/{name}?cls=bird&scope=all&mode=top:birds").text
    assert 'class="cliphelp"' in h
    assert "10 min apart" in h        # settings.CLIP_MIN_GAP_MIN


def test_species_page_shows_review_progress(client):
    from webapp import db
    name = db.species_rows_for_class("bird", None)[0]["common_name"]
    r = client.get(f"/species/{name}?cls=bird&scope=all")
    assert r.status_code == 200
    assert "review-progress" in r.text
    assert 'class="rp-stage"' in r.text and "more needed" in r.text


def test_species_clip_modes_and_bad_mode(client):
    from webapp import db
    name = db.species_rows_for_class("bird", None)[0]["common_name"]
    base = f"/species/{name}?cls=bird&scope=all"
    for mode in ("top:birds", "bottom:birds", "random"):
        r = client.get(f"{base}&mode={mode}")
        assert r.status_code == 200, mode
        assert f'name="mode" value="{mode}"' in r.text
    assert client.get(f"{base}&mode=bogus").status_code == 200
