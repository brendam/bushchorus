"""Tests for a human-added detection row withdrawn by its creator's reject."""
from __future__ import annotations

import pytest

from webapp import reviews, settings
from webapp.tests._helpers import LOC_1

FOX = "Vulpes vulpes"
THORNBILL = "Buff-rumped Thornbill"


@pytest.fixture
def db(review_dir):
    reviews.init_db()
    reviews.ensure_reviewer("alice", "Alice")
    return review_dir


def _add_fox(reviewer_id=None):
    reviews.add_human_detection(
        deployment_id=LOC_1, file="f1.WAV", start_s=39.0, end_s=42.0,
        scientific_name=FOX, common_name="Red Fox", site="site-a",
        location="loc-1", detection_datetime="2024-09-12T10:00:00+10:00",
        source_profile="birds", source_scientific_name="Acanthiza reguloides",
        reviewer_id=reviewer_id)


def _verdict(verdict, reviewer_id=None):
    reviews.set_verdict(profile="human", deployment_id=LOC_1, file="f1.WAV",
                        start_s=39.0, scientific_name=FOX, common_name="Red Fox",
                        confidence=None, verdict=verdict, reviewer_id=reviewer_id,
                        row_kind="human")


def test_creators_reject_withdraws_the_row_everywhere_but_its_window(db):
    _add_fox()
    _verdict("likely")
    assert [c["scientific_name"] for c in reviews.human_candidates([FOX])] == [FOX]
    assert reviews.human_rows_for_window(LOC_1, "f1.WAV", 39.0)[0]["withdrawn"] is False

    _verdict("reject")  # by the reviewer who added the row
    assert reviews.human_candidates([FOX]) == []
    assert FOX not in reviews.human_species_counts()
    assert reviews.verdict_counts_by_sci("human") == {}  # the withdrawing reject leaves the tally
    rows = reviews.human_rows_for_window(LOC_1, "f1.WAV", 39.0)
    assert [r["scientific_name"] for r in rows] == [FOX]
    assert rows[0]["withdrawn"] is True
    assert reviews.human_rows_for_windows([(LOC_1, "f1.WAV", 39000)])[
        (LOC_1, "f1.WAV", 39000)][0]["withdrawn"] is True
    assert len(reviews.get_history(profile="human", deployment_id=LOC_1, file="f1.WAV",
                                   start_s=39.0, scientific_name=FOX)) == 2

    _verdict("accept")  # reverses the withdrawal
    assert [c["scientific_name"] for c in reviews.human_candidates([FOX])] == [FOX]
    assert reviews.human_species_counts()[FOX]["total"] == 1
    assert reviews.verdict_counts_by_sci("human") == {FOX: {"accept": 1}}
    assert reviews.human_rows_for_window(LOC_1, "f1.WAV", 39.0)[0]["withdrawn"] is False


def test_another_reviewers_reject_is_a_disagreement_not_a_withdrawal(db):
    _add_fox()
    _verdict("accept")
    _verdict("reject", reviewer_id="alice")
    assert [c["scientific_name"] for c in reviews.human_candidates([FOX])] == [FOX]
    assert reviews.human_species_counts()[FOX]["total"] == 1
    assert reviews.human_rows_for_window(LOC_1, "f1.WAV", 39.0)[0]["withdrawn"] is False
    assert reviews.verdict_counts_by_sci("human", reviewer_id="alice") == {
        FOX: {"reject": 1}}
    assert reviews.human_row_withdrawn(deployment_id=LOC_1, file="f1.WAV", start_s=39.0,
                                       scientific_name=FOX) is False


def test_a_row_with_no_verdict_yet_is_not_withdrawn(db):
    _add_fox()
    assert reviews.human_rows_for_window(LOC_1, "f1.WAV", 39.0)[0]["withdrawn"] is False
    assert [c["scientific_name"] for c in reviews.human_candidates([FOX])] == [FOX]


# --- Routes ------------------------------------------------------------------------

def _post(client, verdict):
    return client.post("/api/verdict", json=dict(
        profile="human", deployment_id=LOC_1, file="f1.WAV", start_s=39.0, end_s=42.0,
        scientific_name=FOX, common_name="Red Fox", confidence=None, verdict=verdict,
        row_kind="human")).json()


def test_withdrawn_row_greys_in_its_window_and_leaves_the_index(client):
    _add_fox()
    out = _post(client, "likely")
    assert out["withdrawn"] is False
    # the birds_store fixture has no species_class map, so every species is 'other'
    idx = client.get("/?cls=other&scope=all&sort=frequency").text
    assert "Vulpes vulpes" in idx
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all&mode=all").text
    assert 'class="corow humanrow"' in html

    out = _post(client, "reject")
    assert out["withdrawn"] is True
    idx = client.get("/?cls=other&scope=all&sort=frequency").text
    assert "Vulpes vulpes" not in idx
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all&mode=all").text
    assert 'class="corow humanrow withdrawn"' in html
    assert "withdrawn" in html
    r = client.get("/species/Red%20Fox?cls=other&scope=all&mode=all",
                   follow_redirects=False)
    assert r.status_code == 303  # no live rows, redirected to the index


def test_store_profile_verdicts_do_not_carry_withdrawn(client):
    out = client.post("/api/verdict", json=dict(
        profile="birds", deployment_id=LOC_1, file="f1.WAV", start_s=39.0, end_s=42.0,
        scientific_name="Acanthiza reguloides", common_name=THORNBILL, confidence=0.9,
        verdict="reject")).json()
    assert out["ok"] and "withdrawn" not in out
    assert reviews.get_review(
        profile="birds", deployment_id=LOC_1, file="f1.WAV", start_s=39.0,
        scientific_name="Acanthiza reguloides",
        reviewer_id=settings.REVIEWER_ID)["verdict"] == "reject"
