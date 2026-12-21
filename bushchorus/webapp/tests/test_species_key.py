"""A species URL name resolves to the one common name the index links."""
from __future__ import annotations

import re
from urllib.parse import quote

import pytest

from webapp import db
from webapp.tests._helpers import LOC_1
from webapp.tests.conftest import make_store


def _h1(html: str) -> str:
    m = re.search(r"<h1>(.*?)</h1>", html)
    assert m, "no <h1>"
    return m.group(1)


def test_display_name_redirects_to_the_store_key(client):
    # birds_store records Malurus cyaneus as "Superb Fairywren"; the override displays it as
    # "Superb Fairy-wren". The index links the stored name.
    key = next(r["common_name"] for r in db.species_rows_for_class("bird", None)
               if r["scientific_name"] == "Malurus cyaneus")
    assert key == "Superb Fairywren"
    r = client.get("/species/Superb%20Fairy-wren?cls=bird&scope=all&mode=all&n=5",
                   follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == f"/species/{quote(key)}?cls=bird&scope=all&mode=all&n=5"


def test_scientific_name_redirects_to_the_store_key(client):
    r = client.get("/species/Malurus%20cyaneus?cls=bird&scope=all", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/species/Superb%20Fairywren?cls=bird&scope=all"


def test_the_key_itself_does_not_redirect(client):
    r = client.get("/species/Superb%20Fairywren?cls=bird&scope=all", follow_redirects=False)
    assert r.status_code == 200
    assert _h1(r.text) == "Superb Fairy-wren"


@pytest.fixture
def synonym_client(birds_store, review_dir, synonym_table):
    """A client over a store holding one species under the two labels synonym_table merges."""
    birds_store.unlink()
    make_store(birds_store, [
        {"deployment_id": LOC_1, "file": "c1.WAV", "start_s": 3.0, "end_s": 6.0,
         "scientific_name": "Calyptorhynchus funereus",
         "common_name": "Yellow-tailed Black-Cockatoo", "confidence": 0.9},
        {"deployment_id": LOC_1, "file": "c2.WAV", "start_s": 9.0, "end_s": 12.0,
         "scientific_name": "Zanda funerea",
         "common_name": "Zanda cockatoo", "confidence": 0.8},
    ])
    from fastapi.testclient import TestClient

    from webapp.app import app
    with TestClient(app) as c:
        yield c


def test_a_synonym_label_redirects_to_the_index_key(synonym_client):
    rows = [r for r in db.species_rows_for_class("bird", None)
            if r["scientific_name"] == "Zanda funerea"]
    assert len(rows) == 1, "the two labels merge into one index row"
    key = rows[0]["common_name"]
    other = ({"Yellow-tailed Black-Cockatoo", "Zanda cockatoo"} - {key}).pop()
    r = synonym_client.get(f"/species/{quote(other)}?cls=bird&scope=all",
                           follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == f"/species/{quote(key)}?cls=bird&scope=all"
    for sci in ("Zanda funerea", "Calyptorhynchus funereus"):
        r = synonym_client.get(f"/species/{quote(sci)}?cls=bird&scope=all",
                               follow_redirects=False)
        assert r.status_code == 303, sci
        assert r.headers["location"] == f"/species/{quote(key)}?cls=bird&scope=all"


def test_the_merged_page_heads_itself_as_the_index_does(synonym_client):
    row = next(r for r in db.species_rows_for_class("bird", None)
               if r["scientific_name"] == "Zanda funerea")
    r = synonym_client.get(f"/species/{quote(row['common_name'])}?cls=bird&scope=all",
                           follow_redirects=False)
    assert r.status_code == 200
    assert _h1(r.text) == row["display_name"]


def test_an_unknown_name_still_goes_to_the_index(client):
    r = client.get("/species/Totally%20Made%20Up%20Bird?cls=bird&scope=all",
                   follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].startswith("/?")
