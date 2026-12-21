"""Tests for species a reviewer adds, stored as `human`-detector rows in the review store."""
from __future__ import annotations

import re
import sqlite3

import pytest

from webapp import reviews, settings
from webapp.tests._helpers import ADHOC, LOC_1, verdict_of

config = settings.config


# --- Store layer ---------------------------------------------------------------

def test_fresh_db_has_human_detection_table(review_dir):
    reviews.init_db()
    con = sqlite3.connect(settings.REVIEWS_DB)
    try:
        assert con.execute("PRAGMA user_version").fetchone()[0] == reviews.SCHEMA_VERSION
        cols = {r[1] for r in con.execute("PRAGMA table_info(human_detection)")}
    finally:
        con.close()
    assert {"deployment_id", "file", "start_ms", "scientific_name",
            "start_s", "end_s", "source_profile", "created_by"} <= cols


def _add_fox(*, deployment_id: str = LOC_1, file: str = "f1.WAV",
             start_s: float = 39.0, end_s: float = 42.0,
             scientific_name: str = "Vulpes vulpes",
             common_name: str | None = "Red Fox",
             site: str = "site-a", location: str = "loc-1",
             detection_datetime: str = "2024-09-12T10:00:00+10:00",
             source_profile: str = "birds",
             source_scientific_name: str = "Acanthiza reguloides"):
    """Add a Red Fox human_detection row on the Buff-rumped Thornbill clip's window."""
    return reviews.add_human_detection(
        deployment_id=deployment_id, file=file, start_s=start_s, end_s=end_s,
        scientific_name=scientific_name, common_name=common_name,
        site=site, location=location, detection_datetime=detection_datetime,
        source_profile=source_profile,
        source_scientific_name=source_scientific_name)


def test_add_and_list_human_detection(review_dir):
    reviews.init_db()
    row = _add_fox()
    assert row["scientific_name"] == "Vulpes vulpes"
    assert row["created_by"] == settings.REVIEWER_ID

    rows = reviews.human_rows_for_window(LOC_1, "f1.WAV", 39.0)
    assert [r["scientific_name"] for r in rows] == ["Vulpes vulpes"]
    assert rows[0]["source_profile"] == "birds"
    # the window starting at the row's end_s sees nothing
    assert reviews.human_rows_for_window(LOC_1, "f1.WAV", 42.0) == []


def test_add_human_detection_upserts_one_row(review_dir):
    reviews.init_db()
    first = _add_fox()
    again = _add_fox(common_name=None)
    assert again["created_at"] == first["created_at"]
    assert again["common_name"] == "Red Fox"    # None leaves the stored field unchanged
    assert len(reviews.human_rows_for_window(LOC_1, "f1.WAV", 39.0)) == 1


def test_human_candidates_are_clip_shaped(review_dir):
    reviews.init_db()
    _add_fox()
    cands = reviews.human_candidates(["Vulpes vulpes"])
    assert len(cands) == 1
    c = cands[0]
    assert c["detector"] == "human"
    assert c["confidence"] is None              # verdict carries the certainty
    for k in ("deployment_id", "site", "location", "file", "start_s", "end_s",
              "scientific_name", "detection_datetime", "source_profile"):
        assert k in c
    assert reviews.human_candidates(["Vulpes vulpes"],
                                    deployment_ids=[ADHOC]) == []


def test_human_species_counts(review_dir):
    reviews.init_db()
    _add_fox()
    _add_fox(file="f2.WAV", start_s=10.0, end_s=13.0)
    _add_fox(scientific_name="Ninox connivens", common_name=None)
    counts = reviews.human_species_counts()
    assert counts["Vulpes vulpes"]["total"] == 2
    assert counts["Ninox connivens"]["total"] == 1


def test_verdicts_on_human_rows_use_profile_human(review_dir):
    reviews.init_db()
    _add_fox()
    reviews.set_verdict(profile=reviews.HUMAN_PROFILE, deployment_id=LOC_1,
                        file="f1.WAV", start_s=39.0,
                        scientific_name="Vulpes vulpes", common_name="Red Fox",
                        confidence=None, verdict="likely", row_kind="human")
    assert verdict_of(profile="human", deployment_id=LOC_1, file="f1.WAV",
                               start_s=39.0, scientific_name="Vulpes vulpes") == "likely"


# --- Route layer ---------------------------------------------------------------

def _post_add(client, **over: object):
    body: dict[str, object] = dict(
        deployment_id=LOC_1, file="f1.WAV", start_s=39.0, end_s=42.0,
        species="Vulpes vulpes", verdict="likely",
        site="site-a", location="loc-1",
        detection_datetime="2024-09-12T10:00:00+10:00",
        source_profile="birds",
        source_scientific_name="Acanthiza reguloides")
    body.update(over)
    return client.post("/api/species/add", json=body)


def test_add_species_api_creates_row_and_verdict(client):
    r = _post_add(client)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["row"]["scientific_name"] == "Vulpes vulpes"
    assert data["row"]["verdict"] == "likely"
    assert reviews.human_rows_for_window(LOC_1, "f1.WAV", 39.0)
    assert verdict_of(profile="human", deployment_id=LOC_1, file="f1.WAV",
                               start_s=39.0,
                               scientific_name="Vulpes vulpes") == "likely"


def test_add_species_rejects_bad_input(client):
    # An added species cannot be saved at reject.
    assert _post_add(client, verdict="reject").status_code == 400
    assert _post_add(client, verdict="nope").status_code == 400
    assert _post_add(client, species="  ").status_code == 400


def test_add_species_rolls_back_the_human_row_when_the_verdict_write_fails(client):
    """A heard_span with lo > hi makes set_verdict raise after the row is written."""
    r = _post_add(client, species="Canis lupus", heard_span=[9.0, 1.0])
    assert r.status_code == 400, r.text
    rows = reviews.human_rows_for_window(LOC_1, "f1.WAV", 39.0)
    assert [x for x in rows if x["scientific_name"] == "Canis lupus"] == []


def test_add_species_resolves_picker_label(client):
    # On f2.WAV: the f1.WAV window at 39 s already lists Australian Magpie.
    r = _post_add(client, species="Australian Magpie (Gymnorhina tibicen)",
                  file="f2.WAV", start_s=10.0, end_s=13.0)
    assert r.status_code == 200, r.text
    assert r.json()["row"]["scientific_name"] == "Gymnorhina tibicen"
    assert r.json()["row"]["common_name"] == "Australian Magpie"


def test_verdict_api_accepts_human_profile(client):
    _post_add(client)
    r = client.post("/api/verdict", json={
        "profile": "human", "deployment_id": LOC_1, "file": "f1.WAV",
        "start_s": 39.0, "scientific_name": "Vulpes vulpes",
        "common_name": "Red Fox", "confidence": None, "verdict": "accept",
        "row_kind": "human"})
    assert r.status_code == 200, r.text
    assert r.json()["verdict"] == "accept"


def test_human_row_renders_under_clip(client):
    _post_add(client)
    r = client.get("/species/Buff-rumped%20Thornbill?cls=bird&scope=all&mode=all&status=")
    assert r.status_code == 200
    assert 'data-profile="human"' in r.text
    assert "Vulpes vulpes" in r.text


def test_species_page_offers_add_species(client):
    r = client.get("/species/Buff-rumped%20Thornbill?cls=bird&scope=all&mode=all&status=")
    assert r.status_code == 200
    assert "add species" in r.text.lower()


def test_human_only_species_surfaces_on_index_and_own_page(client):
    # Ninox connivens is in no detection store. birds_store has no species_class map,
    # so every species is class 'other'.
    r = _post_add(client, species="Ninox connivens", verdict="uncertain")
    assert r.status_code == 200, r.text
    assert "Ninox connivens" in client.get("/?cls=other&scope=all").text
    page = client.get("/species/Ninox%20connivens?cls=other&scope=all&mode=all&status=")
    assert page.status_code == 200            # renders, never redirects away
    assert "Ninox connivens" in page.text
    assert 'data-profile="human"' in page.text


def test_human_only_location_counts_its_adds(client):
    for start_s in (39.0, 42.0):
        r = _post_add(client, species="Ninox connivens", verdict="accept",
                      start_s=start_s, end_s=start_s + 3.0)
        assert r.status_code == 200, r.text
    from webapp import app as webapp_app
    detail = webapp_app._merge_human_into_detail(None, "Ninox connivens", None)
    assert detail is not None
    assert {loc["deployment_id"]: loc["n"] for loc in detail["locations"]} == {LOC_1: 2}


def test_photo_for_the_human_profile_is_the_placeholder(client, birds_store, tmp_path,
                                                        monkeypatch):
    monkeypatch.setattr(
        settings.config, "db_path",
        lambda profile: tmp_path / "absent.sqlite" if profile == "human" else birds_store)
    photo = client.get("/photo/human/Ninox%20connivens")
    assert photo.status_code == 200
    assert photo.headers["content-type"].startswith("image/svg+xml")


def test_human_rows_pool_into_existing_species_page(client):
    # Malurus cyaneus has one store detection, on f5.WAV.
    r = _post_add(client, species="Malurus cyaneus", file="f2.WAV",
                  start_s=10.0, end_s=13.0, verdict="accept")
    assert r.status_code == 200, r.text
    page = client.get("/species/Superb%20Fairywren?cls=bird&scope=all&mode=all&status=")
    assert page.status_code == 200
    assert 'data-profile="human"' in page.text
    assert "f5.WAV" in page.text


def test_added_rows_show_counts_with_no_target_or_precision(client):
    """The species page's row for added species has no sample target and no precision band."""
    r = _post_add(client, species="Ninox connivens", verdict="accept")
    assert r.status_code == 200, r.text
    html = client.get("/species/Ninox%20connivens?cls=other&scope=all&mode=all&status=").text
    row = re.search(r'<p class="rp-row[^>]*data-detector="human".*?</p>', html, re.S)
    assert row is not None
    assert "needed" not in row.group(0)
    assert "rp-bar" not in row.group(0)
    assert not re.search(r'class="rp-precision[^>]*data-detector="human"', html)


def test_added_rows_leave_a_species_to_do_count_alone(client, monkeypatch):
    """Rows added by hand count neither as clips the order needs nor as reviews done."""
    from webapp import app as webapp_app
    # birds_store has no species_class map, so the added rows need the species' class given.
    monkeypatch.setattr(webapp_app.db, "class_of", lambda sci: "bird")

    def row():
        return next(r for r in webapp_app._ordered_species("bird", "all", "frequency")
                    if r["scientific_name"] == "Malurus cyaneus")

    before = row()
    for start_s in (10.0, 13.0, 16.0):
        r = _post_add(client, species="Malurus cyaneus", file="f2.WAV",
                      start_s=start_s, end_s=start_s + 3.0, verdict="accept")
        assert r.status_code == 200, r.text
    after = row()

    assert before["not-reviewed"] > 0
    assert after["not-reviewed"] == before["not-reviewed"]


# --- Refuse a species the window already lists -----------------------------------


@pytest.fixture
def mg_client(multigrid_store, review_dir):
    """TestClient over the multigrid_store detection stores."""
    from fastapi.testclient import TestClient

    from webapp.app import app
    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize("species, listed_as, named", [
    ("Acanthiza reguloides", "the clip's own species", "Buff-rumped Thornbill"),
    ("Australian Magpie (Gymnorhina tibicen)", "co-species in the same store", "Australian Magpie"),
    ("Crinia signifera", "same grid, the frogs store", "Common Eastern Froglet"),
    ("Vulpes vulpes", "cross-grid overlap from perch", "Red Fox"),
])
def test_add_species_refuses_a_species_already_in_the_window(
        mg_client, species, listed_as, named):
    r = _post_add(mg_client, species=species)
    assert r.status_code == 409, (listed_as, r.text)
    detail = r.json()["detail"]
    assert named in detail and "verdict" in detail, detail   # names the row to use
    assert reviews.human_rows_for_window(LOC_1, "f1.WAV", 39.0) == []


def test_add_species_refuses_a_species_already_added_by_hand(mg_client):
    assert _post_add(mg_client, species="Ninox connivens").status_code == 200
    r = _post_add(mg_client, species="Ninox connivens", verdict="accept")
    assert r.status_code == 409, r.text
    assert "Ninox connivens" in r.json()["detail"]
    assert len(reviews.human_rows_for_window(LOC_1, "f1.WAV", 39.0)) == 1
    # likely is the first add's verdict. The refused add sent accept.
    assert verdict_of(profile="human", deployment_id=LOC_1, file="f1.WAV",
                               start_s=39.0,
                               scientific_name="Ninox connivens") == "likely"


def test_add_species_refuses_a_second_reviewers_add_of_the_same_species(mg_client):
    # the guard reads every hand-added row in the window, whoever created it
    assert _post_add(mg_client, species="Ninox connivens").status_code == 200
    r = _post_add(mg_client, species="Ninox connivens", verdict="accept",
                  reviewer_id="helper")
    assert r.status_code == 409, r.text
    rows = reviews.human_rows_for_window(LOC_1, "f1.WAV", 39.0)
    assert len(rows) == 1
    assert rows[0]["created_by"] != "helper"


def test_add_species_still_accepts_a_species_the_window_lacks(mg_client):
    # Koala is in the perch store on f6.WAV only.
    r = _post_add(mg_client, species="Phascolarctos cinereus")
    assert r.status_code == 200, r.text
    # Gymnorhina tibicen is listed in the 39 s window of this file.
    r = _post_add(mg_client, species="Gymnorhina tibicen", start_s=45.0, end_s=48.0)
    assert r.status_code == 200, r.text

