"""relisten.py and the blind re-listen on the species page and in /api/verdict."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from webapp import db, order, relisten, reviews, settings
from webapp.tests._helpers import LOC_1, LOC_2

from .conftest import make_store

config = settings.config

MAGPIE = "Gymnorhina tibicen"

_ROWS = {
    "perch": [(LOC_1, "f1.WAV", 10.0, 15.0), (LOC_1, "f1.WAV", 20.0, 25.0),
              (LOC_2, "f2.WAV", 30.0, 35.0), (LOC_2, "f2.WAV", 40.0, 45.0),
              (LOC_2, "f4.WAV", 60.0, 65.0)],
    "birds": [(LOC_1, "f1.WAV", 11.0, 14.0), (LOC_1, "f1.WAV", 23.0, 26.0),
              (LOC_2, "f3.WAV", 50.0, 53.0), (LOC_2, "f3.WAV", 80.0, 83.0)],
    "frogs": [],
}


@pytest.fixture
def stores(tmp_path, monkeypatch, review_dir, neutral_deployments):
    paths = {}
    for prof, rows in _ROWS.items():
        p = tmp_path / f"{prof}.sqlite"
        make_store(p, [{"location": dep.split("/")[1], "deployment_id": dep, "file": f,
                        "start_s": s, "end_s": e, "scientific_name": MAGPIE,
                        "common_name": "Australian Magpie"} for (dep, f, s, e) in rows])
        paths[prof] = p
    monkeypatch.setattr(config, "db_path",
                        lambda profile: paths.get(profile, tmp_path / f"no-{profile}.sqlite"))
    cls_csv = tmp_path / "species_class.csv"
    cls_csv.write_text(f"scientific_name,class\n{MAGPIE},bird\n")
    monkeypatch.setattr(config, "species_class_path", lambda: cls_csv)
    db._species_class.cache_clear()
    order._class_frame_cached.cache_clear()
    reviews.init_db()
    yield paths
    db._species_class.cache_clear()
    order._class_frame_cached.cache_clear()


@pytest.fixture
def client(stores):
    from webapp.app import app
    with TestClient(app) as c:
        yield c


def _save(det, dep, file, start_s, verdict, row_kind="primary", **kw):
    reviews.set_verdict(profile=det, deployment_id=dep, file=file, start_s=start_s,
                        scientific_name=MAGPIE, common_name="Australian Magpie",
                        confidence=0.9, verdict=verdict, clip_mode="random",
                        row_kind=row_kind, **kw)


def _advance(k):
    """*k* saves on another species: the gap is counted in the reviewer's saves of any
    kind, and these verdicts sit outside every pool."""
    for i in range(k):
        reviews.set_verdict(profile="perch", deployment_id=LOC_1, file="elsewhere.WAV",
                            start_s=float(i), scientific_name="Corvus mellori",
                            common_name="Little Raven", confidence=0.5, verdict="reject")


def _state():
    return order.ClassState("bird", None)


# --- Candidates and the slot ---------------------------------------------------

def test_relisten_kind_reads_the_first_verdicts_row_kind():
    assert reviews.relisten_kind("primary") == "own"
    assert reviews.relisten_kind(None) == "own"
    assert reviews.relisten_kind("cospecies") == "row"
    assert reviews.relisten_kind("crossgrid") == "row"


def test_a_candidate_needs_twenty_saves_and_an_unfinished_pool(stores):
    assert settings.RELISTEN_GAP == 20
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept")
    _advance(19)
    assert relisten.candidates(_state(), MAGPIE, ["perch"]) == {"own": [], "row": []}
    _advance(1)
    c = relisten.candidates(_state(), MAGPIE, ["perch"])
    assert c == {"own": [("perch", LOC_1, "f1.WAV", 10000)], "row": []}
    # Verifying the rest finishes the census pool: no re-listens for it.
    for dep, f, s, _e in _ROWS["perch"][1:]:
        _save("perch", dep, f, s, "reject")
    assert relisten.candidates(_state(), MAGPIE, ["perch"]) == {"own": [], "row": []}


def test_candidates_split_by_how_the_first_verdict_was_made(stores):
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept", row_kind="crossgrid")
    _save("perch", LOC_1, "f1.WAV", 20.0, "accept")
    _save("perch", LOC_1, "f1.WAV", 20.0, "likely", row_kind="cospecies")   # a later save
    _advance(20)
    c = relisten.candidates(_state(), MAGPIE, ["perch"])
    assert c["row"] == [("perch", LOC_1, "f1.WAV", 10000)]
    assert c["own"] == [("perch", LOC_1, "f1.WAV", 20000)]


def test_a_re_listen_itself_resets_the_gap(stores):
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept")
    _advance(20)
    reviews.record_relisten(profile="perch", deployment_id=LOC_1, file="f1.WAV",
                            start_s=10.0, scientific_name=MAGPIE, verdict="accept")
    assert relisten.candidates(_state(), MAGPIE, ["perch"])["own"] == []
    _advance(20)
    assert relisten.candidates(_state(), MAGPIE, ["perch"])["own"] == [
        ("perch", LOC_1, "f1.WAV", 10000)]


def test_choose_is_seeded_and_fires_about_one_page_in_twenty_per_clip():
    cands = {"own": [("perch", LOC_1, "f.WAV", 1)], "row": [("birds", LOC_1, "f.WAV", 2)]}
    assert relisten.choose(cands, 20, "page-a") is not None
    assert relisten.choose(cands, 20, "page-a") == relisten.choose(cands, 20, "page-a")
    fired = sum(relisten.choose(cands, 1, f"p{i}") is not None for i in range(400))
    assert 8 <= fired <= 40                       # 5% of 400 is 20
    assert relisten.choose({"own": [], "row": []}, 20, "x") is None
    picks = {relisten.choose(cands, 20, f"p{i}") for i in range(60)}
    assert picks == set(cands["own"]) | set(cands["row"])
    assert 0 <= relisten.slot_position(5, "s") < 5


# --- The page ------------------------------------------------------------------

def test_the_page_serves_one_blind_clip_in_the_run_of_order_clips(client):
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept")
    _advance(20)
    html = client.get("/species/Australian%20Magpie?cls=bird&scope=all&mode=random&n=20").text
    articles = re.findall(r'<article class="clip"[^>]*>', html)
    blind = [a for a in articles if 'data-relisten="1"' in a]
    assert len(blind) == 1
    assert 'id="clip-perch-f1.WAV@10.0"' in blind[0]
    # The eight unverified detections are seven cards (birds f1@23 is a line on perch
    # f1@20) plus the inserted blind clip.
    assert len(articles) == 8
    # Nothing on the page shows a verdict: the blind clip reads as unverified.
    assert not re.search(r'class="verdict v-(accept|likely|uncertain|reject) on"', html)
    assert 'data-remarks=""' in blind[0]
    # A reload repeats the choice.
    html2 = client.get("/species/Australian%20Magpie?cls=bird&scope=all&mode=random&n=20").text
    assert re.findall(r'<article class="clip"[^>]*>', html2) == articles


def test_no_slot_without_a_candidate(client):
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept")
    _advance(19)                                             # one save short of the gap
    html = client.get("/species/Australian%20Magpie?cls=bird&scope=all&mode=random&n=20").text
    assert 'data-relisten' not in html
    assert len(re.findall(r'<article class="clip"', html)) == 7


def test_the_slot_never_displaces_the_last_clip_a_pool_needs(client):
    # Four of the five perch clips are verified, leaving f4.WAV at 60 s the one unverified clip.
    # A page of n=20 (SLOT_EVERY) always draws the re-listen.
    for dep, f, s, _e in _ROWS["perch"][:4]:
        _save("perch", dep, f, s, "accept")
    _advance(20)
    url = "/species/Australian%20Magpie?cls=bird&scope=all&mode=random:perch&n=20"
    html = client.get(url).text
    articles = re.findall(r'<article class="clip"[^>]*>', html)
    assert 'id="clip-perch-f4.WAV@60.0"' in html, "the unverified clip is served"
    assert len([a for a in articles if 'data-relisten="1"' in a]) == 1
    assert len(articles) == 2


def test_the_slot_replaces_a_clip_only_on_a_full_page(client, monkeypatch):
    monkeypatch.setattr(relisten, "SLOT_EVERY", 4)           # A page of n=4 always draws one.
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept")
    _advance(20)
    html = client.get("/species/Australian%20Magpie?cls=bird&scope=all&mode=random&n=4").text
    articles = re.findall(r'<article class="clip"[^>]*>', html)
    assert len(articles) == 4
    assert len([a for a in articles if 'data-relisten="1"' in a]) == 1


# --- The save -------------------------------------------------------------------

def _payload(verdict, **kw):
    out = dict(profile="perch", deployment_id=LOC_1, file="f1.WAV", start_s=10.0, end_s=15.0,
               scientific_name=MAGPIE, common_name="Australian Magpie", confidence=0.999,
               verdict=verdict, clip_mode="random", row_kind="primary", relisten=True)
    out.update(kw)
    return out


def test_an_agreeing_re_listen_is_a_flagged_history_event(client):
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept", remarks="first")
    out = client.post("/api/verdict", json=_payload("accept", remarks="")).json()
    assert out["relisten"] == {"previous": "accept", "blind": "accept", "kind": "own",
                               "agree": True}
    # An empty note from a re-listen save keeps the stored note.
    assert out["verdict"] == "accept" and out["remarks"] == "first"
    hist = out["history"]
    assert [h["relisten"] for h in hist] == [False, True]
    assert hist[-1]["draw_params"]["relisten"] == {"previous": "accept", "kind": "own"}
    assert hist[-1]["remarks"] == "first"


def test_a_differing_re_listen_writes_the_blind_verdict(client):
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept", row_kind="cospecies", remarks="first",
          annotations=["distant"], confirmed_from="someone-else")
    out = client.post("/api/verdict", json=_payload("reject", remarks="blind note",
                                                    annotations=[])).json()
    assert out["relisten"] == {"previous": "accept", "blind": "reject", "kind": "row",
                               "agree": False}
    stored = reviews.get_review(profile="perch", deployment_id=LOC_1, file="f1.WAV",
                                start_s=10.0, scientific_name=MAGPIE)
    assert out["verdict"] == stored["verdict"] == "reject"
    # The blind note replaces the stored note. An empty annotation list keeps the stored list.
    assert stored["remarks"] == "blind note" and stored["annotations"] == ["distant"]
    # The blind verdict is the reviewer's own, so confirmed_from is cleared.
    assert stored["confirmed_from"] is None
    assert [h["verdict"] for h in out["history"]] == ["accept", "reject"]
    assert [h["relisten"] for h in out["history"]] == [False, True]
    # The next save on the clip is an ordinary one.
    out = client.post("/api/verdict", json=_payload("accept", relisten=False)).json()
    assert out["verdict"] == "accept" and "relisten" not in out
    assert [h["relisten"] for h in out["history"]] == [False, True, False]


def test_a_re_listen_needs_a_stored_verdict_and_a_real_one(client):
    r = client.post("/api/verdict", json=_payload("accept"))
    assert r.status_code == 409
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept")
    r = client.post("/api/verdict", json=_payload("not-reviewed"))
    assert r.status_code == 400


def test_agreement_rates_by_kind(stores):
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept")
    _save("perch", LOC_1, "f1.WAV", 20.0, "reject", row_kind="crossgrid")
    _save("perch", LOC_2, "f2.WAV", 30.0, "likely")
    for s, dep, f, v in ((10.0, LOC_1, "f1.WAV", "accept"), (20.0, LOC_1, "f1.WAV", "accept"),
                         (30.0, LOC_2, "f2.WAV", "uncertain")):
        reviews.record_relisten(profile="perch", deployment_id=dep, file=f, start_s=s,
                                scientific_name=MAGPIE, verdict=v)
    assert relisten.agreement(["perch"], MAGPIE) == {
        "own": {"agree": 1, "total": 2}, "row": {"agree": 0, "total": 1}}
    assert relisten.agreement(["birds"], MAGPIE) == {
        "own": {"agree": 0, "total": 0}, "row": {"agree": 0, "total": 0}}


def test_agreement_by_reviewer_and_month_covers_every_reviewer(stores):
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept")
    _save("perch", LOC_1, "f1.WAV", 20.0, "reject", row_kind="crossgrid")
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept", reviewer_id="other")
    reviews.record_relisten(profile="perch", deployment_id=LOC_1, file="f1.WAV",
                            start_s=10.0, scientific_name=MAGPIE, verdict="likely")
    reviews.record_relisten(profile="perch", deployment_id=LOC_1, file="f1.WAV",
                            start_s=20.0, scientific_name=MAGPIE, verdict="reject")
    reviews.record_relisten(profile="perch", deployment_id=LOC_1, file="f1.WAV",
                            start_s=10.0, scientific_name=MAGPIE, verdict="accept",
                            reviewer_id="other")
    me = reviews.current_reviewer().reviewer_id
    month = reviews._now()[:7]
    rows = relisten.agreement_by_month(["perch"])
    assert sorted(rows, key=lambda r: (r["reviewer_id"], r["kind"])) == sorted([
        {"reviewer_id": me, "month": month, "kind": "own", "agree": 0, "total": 1},
        {"reviewer_id": me, "month": month, "kind": "row", "agree": 1, "total": 1},
        {"reviewer_id": "other", "month": month, "kind": "own", "agree": 1, "total": 1},
    ], key=lambda r: (r["reviewer_id"], r["kind"]))


def test_the_page_shows_no_agreement_and_the_history_no_label(client):
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept")
    reviews.record_relisten(profile="perch", deployment_id=LOC_1, file="f1.WAV",
                            start_s=10.0, scientific_name=MAGPIE, verdict="accept")
    html = client.get("/species/Australian%20Magpie?cls=bird&scope=all&mode=all").text
    assert "re-listen" not in html.lower()
    js = (Path(__file__).resolve().parents[1] / "static" / "app.js").read_text()
    assert "offerRelistenChoice" not in js and "'blind re-listen'" not in js
