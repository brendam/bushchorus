"""Tests for other reviewers' verdicts: the badges, confirming one, and the `by` filter."""
from __future__ import annotations

import re
import sqlite3

import pytest

from webapp import reviews, settings
from webapp.tests._helpers import LOC_1, LOC_2, ClipKey, draw_stamp

THORNBILL = "Buff-rumped Thornbill"
THORNBILL_SCI = "Acanthiza reguloides"

# Three of the synthetic store's Thornbill clips (conftest.SYNTH_ROWS).
T1 = ClipKey(profile="birds", deployment_id=LOC_1, file="f1.WAV", start_s=39.0,
             scientific_name=THORNBILL_SCI)
T2 = ClipKey(profile="birds", deployment_id=LOC_1, file="f2.WAV", start_s=10.0,
             scientific_name=THORNBILL_SCI)
T3 = ClipKey(profile="birds", deployment_id=LOC_2, file="f3.WAV", start_s=5.0,
             scientific_name=THORNBILL_SCI)


@pytest.fixture
def db(review_dir):
    reviews.init_db()
    reviews.ensure_reviewer("alice", "Alice")
    return review_dir


def _save(clip, verdict, *, reviewer_id=None, **kw):
    reviews.set_verdict(**clip, common_name=THORNBILL, confidence=0.9,
                        verdict=verdict, reviewer_id=reviewer_id, **kw)


def test_fresh_db_has_confirmed_from_on_both_tables(review_dir):
    reviews.init_db()
    con = sqlite3.connect(settings.REVIEWS_DB)
    try:
        assert con.execute("PRAGMA user_version").fetchone()[0] == reviews.SCHEMA_VERSION
        for tbl in ("review", "review_history"):
            cols = {r[1] for r in con.execute(f"PRAGMA table_info({tbl})")}
            assert "confirmed_from" in cols, tbl
    finally:
        con.close()


# --- Store: reading the others -----------------------------------------------------

def test_others_reviews_for_keys_excludes_the_current_reviewer(db):
    _save(T1, "accept")                                  # the default reviewer
    _save(T1, "reject", reviewer_id="alice", remarks="wrong bird")
    _save(T2, "likely", reviewer_id="alice")
    key1 = (T1["profile"], T1["deployment_id"], T1["file"],
            reviews.start_ms(T1["start_s"]), T1["scientific_name"])
    key2 = (T2["profile"], T2["deployment_id"], T2["file"],
            reviews.start_ms(T2["start_s"]), T2["scientific_name"])
    key3 = (T3["profile"], T3["deployment_id"], T3["file"],
            reviews.start_ms(T3["start_s"]), T3["scientific_name"])
    out = reviews.others_reviews_for_keys([key1, key2, key3])
    assert set(out) == {key1, key2, key3}
    assert [o["reviewer_id"] for o in out[key1]] == ["alice"]     # never the current one
    a = out[key1][0]
    assert a["reviewer"] == "Alice"                       # display name via the join
    assert a["verdict"] == "reject" and a["remarks"] == "wrong bird"
    assert out[key2][0]["verdict"] == "likely"
    assert out[key3] == []


def test_others_reviews_include_a_remark_only_row(db):
    _save(T1, "not-reviewed", reviewer_id="alice", annotations=["follow-up"],
          remarks="check this")
    key1 = (T1["profile"], T1["deployment_id"], T1["file"],
            reviews.start_ms(T1["start_s"]), T1["scientific_name"])
    out = reviews.others_reviews_for_keys([key1])
    assert out[key1][0]["verdict"] == "not-reviewed"
    assert out[key1][0]["annotations"] == ["follow-up"]


def test_reviewers_with_verdicts_lists_display_names(db):
    assert reviews.reviewers_with_verdicts() == []
    _save(T1, "accept", reviewer_id="alice")
    _save(T2, "accept")
    got = reviews.reviewers_with_verdicts()
    assert {r["reviewer_id"] for r in got} == {"alice", settings.REVIEWER_ID}
    assert next(r for r in got if r["reviewer_id"] == "alice")["display_name"] == "Alice"


# --- Store: confirm -----------------------------------------------------------------

def test_confirm_copies_verdict_and_records_the_agreement(db):
    _save(T1, "reject", reviewer_id="alice",
          remarks="alice's note", annotations=["follow-up"])
    reviews.confirm_verdict(**T1, from_reviewer="alice", common_name=THORNBILL, confidence=0.9,
                            clip_mode="all", row_kind="primary",
                            heard_span=[38.0, 43.0])
    mine = reviews.get_review(**T1)
    assert mine["verdict"] == "reject"
    assert mine["confirmed_from"] == "alice"
    # Remarks and annotations stay with the reviewer who wrote them.
    assert mine["remarks"] is None and mine["annotations"] == []
    # alice's own row is untouched
    assert reviews.get_review(**T1, reviewer_id="alice")["remarks"] == "alice's note"
    hist = reviews.get_history(**T1)
    assert [(h["reviewer_id"], h["verdict"], h["confirmed_from"]) for h in hist] == [
        ("alice", "reject", None), (settings.REVIEWER_ID, "reject", "alice")]
    assert hist[-1]["confirmed_from_name"] == "Alice"
    assert hist[-1]["heard_span"] == [38.0, 43.0]        # the confirmer's own listening


def test_a_later_independent_verdict_clears_confirmed_from(db):
    """confirmed_from is written as sent and does not COALESCE to the earlier confirmation."""
    _save(T1, "accept", reviewer_id="alice")
    reviews.confirm_verdict(**T1, from_reviewer="alice", common_name=THORNBILL, confidence=0.9)
    _save(T1, "reject")
    assert reviews.get_review(**T1)["confirmed_from"] is None
    assert reviews.get_history(**T1)[-1]["confirmed_from"] is None


def test_confirm_refuses_when_there_is_nothing_to_confirm(db):
    with pytest.raises(LookupError):
        reviews.confirm_verdict(**T1, from_reviewer="alice", common_name=THORNBILL, confidence=0.9)
    _save(T1, "not-reviewed", reviewer_id="alice", remarks="just a note")
    with pytest.raises(LookupError):                     # a note is not a verdict
        reviews.confirm_verdict(**T1, from_reviewer="alice", common_name=THORNBILL, confidence=0.9)
    assert reviews.get_review(**T1)["verdict"] == "not-reviewed"


def test_confirm_refuses_self(db):
    _save(T1, "accept")
    with pytest.raises(ValueError):
        reviews.confirm_verdict(**T1, from_reviewer=settings.REVIEWER_ID, common_name=THORNBILL,
                                confidence=0.9)


# --- Species page -----------------------------------------------------------------

def test_species_page_renders_others_badges_and_the_toggle(client):
    reviews.ensure_reviewer("alice", "Alice")
    _save(T1, "accept")
    _save(T1, "reject", reviewer_id="alice", remarks="wrong bird")
    r = client.get(f"/species/{THORNBILL}?cls=bird&scope=all&mode=all")
    assert r.status_code == 200
    html = r.text
    # the other reviewer's verdict is a badge, keyed by reviewer, distinct from buttons
    assert 'class="other-badge v-reject"' in html
    assert 'data-reviewer="alice"' in html
    assert "wrong bird" in html
    # the others picker lists the other reviewer only
    assert 'class="others-select"' in html
    assert '<option value="alice">Alice</option>' in html
    assert f'<option value="{settings.REVIEWER_ID}"' not in html
    # the status filter's reviewer select
    assert 'name="by"' in html
    # the verdict buttons show the current reviewer's own verdict
    assert 'class="verdict v-accept on"' in html
    # aria-pressed carries the `on` state for a screen reader. The patterns need class before
    # aria-pressed in the button tag.
    assert re.search(r'class="verdict v-accept on"[^>]*aria-pressed="true"', html)
    assert re.search(r'class="verdict v-reject "[^>]*aria-pressed="false"', html)


def test_species_page_has_no_overlay_when_no_one_else_has_reviewed(client):
    _save(T1, "accept")
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all&mode=all").text
    assert "other-badge" not in html
    assert "others-select" not in html
    assert 'name="by"' not in html


def test_status_filter_by_another_reviewer_is_their_worklist(client):
    reviews.ensure_reviewer("alice", "Alice")
    _save(T1, "reject", reviewer_id="alice")
    _save(T3, "reject", reviewer_id="alice")
    _save(T2, "reject")                                   # mine — must not match by=alice
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all&mode=all"
                      "&status=reject&by=alice").text
    assert 'data-file="f1.WAV"' in html and 'data-file="f3.WAV"' in html
    assert 'data-file="f2.WAV"' not in html
    assert "1 of 1 (2 clip(s))" in html
    # the draw context records whose verdicts the pool was filtered by
    assert draw_stamp(html)["by"] == "alice"
    # and the by-select shows the choice
    assert '<option value="alice" selected>' in html


def test_status_filter_by_flagged_finds_the_other_reviewers_flags(client):
    reviews.ensure_reviewer("alice", "Alice")
    _save(T1, "not-reviewed", reviewer_id="alice", annotations=["follow-up"])
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all&mode=all"
                      "&status=flagged&by=alice").text
    assert 'data-file="f1.WAV"' in html
    assert "(1 clip(s))" in html


def test_unknown_by_falls_back_to_own_verdicts(client):
    _save(T2, "reject")
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all&mode=all"
                      "&status=reject&by=nobody").text
    assert 'data-file="f2.WAV"' in html
    assert "by" not in draw_stamp(html)


# --- Confirm route -----------------------------------------------------------------

def _confirm_payload(**extra):
    return {**dict(profile="birds", deployment_id=LOC_1, file="f1.WAV", start_s=39.0,
                   end_s=42.0, scientific_name=THORNBILL_SCI, common_name=THORNBILL,
                   confidence=0.95, from_reviewer="alice", clip_mode="all", row_kind="primary"),
            **extra}


def test_confirm_route_writes_own_row_with_provenance(client):
    reviews.ensure_reviewer("alice", "Alice")
    _save(T1, "likely", reviewer_id="alice")
    out = client.post("/api/verdict/confirm",
                      json=_confirm_payload(heard_span=[38.0, 43.0])).json()
    assert out["ok"] and out["verdict"] == "likely"
    assert out["confirmed_from"] == "alice"
    assert [h["reviewer_id"] for h in out["history"]] == ["alice", settings.REVIEWER_ID]
    assert out["history"][-1]["confirmed_from"] == "alice"
    assert out["history"][-1]["heard_span"] == [38.0, 43.0]
    assert out["history"][-1]["clip_mode"] == "all"


def test_confirm_route_404s_when_the_other_has_no_verdict(client):
    reviews.ensure_reviewer("alice", "Alice")
    r = client.post("/api/verdict/confirm", json=_confirm_payload())
    assert r.status_code == 404
    assert "alice has no verdict" in r.json()["detail"]
    assert reviews.get_review(**T1)["verdict"] == "not-reviewed"


def test_confirm_route_rejects_self(client):
    _save(T1, "accept")
    r = client.post("/api/verdict/confirm",
                    json=_confirm_payload(from_reviewer=settings.REVIEWER_ID))
    assert r.status_code == 400


def test_history_api_carries_confirmed_from(client):
    reviews.ensure_reviewer("alice", "Alice")
    _save(T1, "accept", reviewer_id="alice")
    client.post("/api/verdict/confirm", json=_confirm_payload())
    h = client.get("/api/history", params={
        "profile": "birds", "deployment_id": LOC_1, "file": "f1.WAV",
        "start_s": 39.0, "scientific_name": THORNBILL_SCI}).json()["history"]
    assert h[-1]["confirmed_from"] == "alice"
    assert h[-1]["confirmed_from_name"] == "Alice"


# --- Counts are per reviewer ----------------------------------------------------------

def test_another_reviewers_verdicts_do_not_move_my_counts(client):
    """Another reviewer's verdicts stay out of the current reviewer's counts: the store,
    the species page and the index."""
    reviews.ensure_reviewer("alice", "Alice")
    for clip in (T1, T2, T3):
        _save(clip, "reject", reviewer_id="alice")
    _save(T1, "accept")
    assert reviews.verdict_counts_by_sci("birds") == {THORNBILL_SCI: {"accept": 1}}
    assert reviews.verdict_counts_by_sci("birds", reviewer_id="alice") == {
        THORNBILL_SCI: {"reject": 3}}
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all&mode=all").text
    assert 'data-reviewed="1"' in html
    assert 'data-reviewed="4"' not in html
    idx = client.get("/?cls=bird&scope=all&sort=frequency").text
    assert 'status=reject">3</a>' not in idx
