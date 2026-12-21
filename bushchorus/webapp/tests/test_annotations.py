"""Tests for clip annotations and remarks, from the review store to the species page."""
from __future__ import annotations

import sqlite3

import pytest

from webapp import reviews, settings
from webapp.tests._helpers import LOC_1, ClipKey

config = settings.config

_KEY = ClipKey(profile="birds", deployment_id=LOC_1, file="f1.WAV", start_s=39.0,
               scientific_name="Acanthiza reguloides")


# --- Vocabulary ----------------------------------------------------------------

def test_annotation_vocabulary():
    keys = settings.ANNOTATION_KEYS
    assert {"radio", "distant", "silent", "follow-up",
            "unidentified-frog-insect", "other-bird"} <= keys
    assert set(settings.NOISE_CATEGORIES) <= keys
    grouped = set()
    for g in settings.ANNOTATION_GROUPS.values():
        grouped |= set(g["options"])
    assert grouped == keys


# --- Store layer ---------------------------------------------------------------

def test_fresh_db_has_the_annotations_column(review_dir):
    reviews.init_db()
    con = sqlite3.connect(settings.REVIEWS_DB)
    try:
        assert con.execute("PRAGMA user_version").fetchone()[0] == reviews.SCHEMA_VERSION
        for tbl in ("review", "review_history"):
            cols = {r[1] for r in con.execute(f"PRAGMA table_info({tbl})")}
            assert "annotations" in cols, tbl
    finally:
        con.close()


def test_annotations_persist_and_decode(review_dir):
    reviews.init_db()
    reviews.set_verdict(**_KEY, common_name=None, confidence=None,
                        verdict="accept", annotations=["distant", "chainsaw"])
    rev = reviews.get_review(**_KEY)
    assert rev["annotations"] == ["chainsaw", "distant"]     # stored sorted
    assert rev["verdict"] == "accept"
    hist = reviews.get_history(**{**_KEY, "profile": "birds"})
    assert hist[-1]["annotations"] == ["chainsaw", "distant"]


def test_annotations_none_keeps_empty_clears(review_dir):
    reviews.init_db()
    reviews.set_verdict(**_KEY, common_name=None, confidence=None,
                        verdict="accept", annotations=["silent"])
    reviews.set_verdict(**_KEY, common_name=None, confidence=None, verdict="likely")
    assert reviews.get_review(**_KEY)["annotations"] == ["silent"]
    reviews.set_verdict(**_KEY, common_name=None, confidence=None,
                        verdict="likely", annotations=[])
    assert reviews.get_review(**_KEY)["annotations"] == []


def test_unknown_annotation_key_rejected(review_dir):
    reviews.init_db()
    with pytest.raises(ValueError):
        reviews.set_verdict(**_KEY, common_name=None, confidence=None,
                            verdict="accept", annotations=["nonsense-key"])


def test_annotation_only_save_is_not_a_review(review_dir):
    reviews.init_db()
    reviews.set_verdict(**_KEY, common_name="Buff-rumped Thornbill",
                        confidence=None, verdict="not-reviewed",
                        annotations=["follow-up"])
    assert reviews.get_review(**_KEY)["annotations"] == ["follow-up"]
    assert reviews.verdict_counts_by_sci("birds") == {}
    vmap = reviews.reviewed_verdicts(scientific_name=_KEY["scientific_name"],
                                     profiles=["birds"], include_unreviewed=True)
    (rec,) = vmap.values()
    assert rec["verdict"] == "not-reviewed"
    assert rec["annotations"] == ["follow-up"]


# --- Route layer ---------------------------------------------------------------

def _save(client, **over: object):
    body: dict[str, object] = dict(
        profile="birds", deployment_id=LOC_1, file="f1.WAV", start_s=39.0,
        end_s=42.0, scientific_name="Acanthiza reguloides",
        common_name="Buff-rumped Thornbill", confidence=0.95,
        verdict="accept")
    body.update(over)
    return client.post("/api/verdict", json=body)


def test_verdict_api_round_trips_annotations(client):
    r = _save(client, annotations=["distant", "radio"])
    assert r.status_code == 200, r.text
    assert r.json()["annotations"] == ["distant", "radio"]
    assert _save(client, annotations=["bogus"]).status_code == 400


def test_annotation_dropdown_renders_set_keys_as_tokens(client):
    # The store serves every profile, so the birds detection is a line on the perch card.
    _save(client, profile="perch", annotations=["distant"])
    r = client.get("/species/Buff-rumped%20Thornbill?cls=bird&scope=all&mode=all&status=")
    assert r.status_code == 200
    assert 'class="ann-select"' in r.text
    assert "optgroup" in r.text
    assert 'class="ann-chip on" data-ann="distant"' in r.text
    # only the tokens carry data-ann
    assert 'data-ann="follow-up"' not in r.text
    # the first clip's markup
    clip_html = r.text.split('class="clip"', 2)[1]
    assert 'class="ann-set"' in clip_html
    assert clip_html.index('class="remarks"') < clip_html.index('class="ann-set"')


def test_flagged_status_filter_lists_flagged_clips(client):
    # The flagged status lists clips annotated follow-up.
    _save(client, verdict="not-reviewed", annotations=["follow-up"])
    r = client.get("/species/Buff-rumped%20Thornbill"
                   "?cls=bird&scope=all&mode=all&status=flagged")
    assert r.status_code == 200
    assert "f1.WAV" in r.text
    assert "f2.WAV" not in r.text          # unflagged clips filtered out
    # A flag alone leaves the clip in the not-reviewed list.
    r2 = client.get("/species/Buff-rumped%20Thornbill"
                    "?cls=bird&scope=all&mode=all&status=not-reviewed")
    assert "f1.WAV" in r2.text


def test_comment_star_matches_any_nonblank_remark(client):
    _save(client, verdict="accept", remarks="check with ecologist")
    r = client.get("/species/Buff-rumped%20Thornbill"
                   "?cls=bird&scope=all&mode=all&status=&q=%2A")
    assert r.status_code == 200
    assert "f1.WAV" in r.text
    assert "f2.WAV" not in r.text          # blank-remark clips filtered out


def test_flagged_filter_works_without_a_verdict(client):
    _save(client, verdict="not-reviewed", annotations=["follow-up"])
    r = client.get("/species/Buff-rumped%20Thornbill"
                   "?cls=bird&scope=all&mode=all&status=flagged&n=20")
    assert r.status_code == 200
    assert "f1.WAV" in r.text
    assert "f2.WAV" not in r.text


def test_remark_shows_as_note_marker_and_saved_caption(client):
    """A clip's remark is its note: shown by the note marker and the "note saved" caption."""
    r = client.get("/species/Buff-rumped%20Thornbill?cls=bird&scope=all&mode=all&status=")
    assert r.status_code == 200
    clip_html = r.text.split('class="clip"', 2)[1]
    assert 'class="note-mark" hidden' in clip_html          # no note yet: marker hidden
    assert 'class="rem-saved"' in clip_html                 # caption element present, empty
    assert "leave the field" in clip_html                   # the tooltip says when it saves
    _save(client, profile="perch", verdict="not-reviewed", remarks="two birds, second fainter")
    r = client.get("/species/Buff-rumped%20Thornbill?cls=bird&scope=all&mode=all&status=")
    clip_html = r.text.split('class="clip"', 2)[1]
    assert 'class="note-mark" hidden' not in clip_html
    assert 'class="note-mark"' in clip_html                 # note present: marker shown
    assert "two birds, second fainter" in clip_html         # in the box and the marker's tooltip
    assert clip_html.count("two birds, second fainter") >= 2
    assert 'class="rem-saved">note saved' in clip_html      # render-time caption
