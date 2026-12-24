"""Queries, charts and routes over the synthetic birds_store (conftest.SYNTH_ROWS)."""
from __future__ import annotations

import re
import sqlite3

import pytest

from webapp import app, charts, db, settings
from webapp.tests._helpers import LOC_1, LOC_2, Unreadable

from .conftest import make_store


# --- db: species list / detail -------------------------------------------------
def test_species_rows_frequency_order(birds_store):
    rows = db.species_rows_for_class("bird", None)
    assert [r["common_name"] for r in rows] == [
        "Buff-rumped Thornbill", "Australian Magpie", "Superb Fairywren"]
    assert [r["total"] for r in rows] == [4, 2, 1]
    assert rows[0]["last_obs"] == "2024-09-13T09:30:00+10:00"


def test_species_rows_scope_filter_and_tiebreak(birds_store):
    # At LOC_1, Thornbill and Magpie tie on 2. The tie breaks on common_name.
    rows = db.species_rows_for_class("bird", [LOC_1])
    assert [(r["common_name"], r["total"]) for r in rows] == [
        ("Australian Magpie", 2), ("Buff-rumped Thornbill", 2)]
    # An empty scope list matches no deployment. None matches every one.
    assert db.species_rows_for_class("bird", []) == []


def test_species_detail_locations_sum_to_total(birds_store):
    d = db.species_detail_for_class("bird", "Buff-rumped Thornbill", None)
    assert d is not None
    assert d["total"] == 4
    assert {loc["deployment_id"]: loc["n"] for loc in d["locations"]} == {LOC_1: 2, LOC_2: 2}
    assert sum(loc["n"] for loc in d["locations"]) == d["total"]


def test_species_detail_unknown_is_none(birds_store):
    assert db.species_detail_for_class("bird", "Nonexistent Bird", None) is None


def test_scientific_for_maps_common_and_handles_unknown(birds_store):
    # scientific_for() is how on-disk assets are keyed on the scientific name.
    assert db.scientific_for("birds", "Buff-rumped Thornbill") == "Acanthiza reguloides"
    assert db.scientific_for("birds", "Superb Fairywren") == "Malurus cyaneus"
    assert db.scientific_for("birds", "Nonexistent species") is None


# --- db: clip candidates -------------------------------------------------------
def test_clip_candidates_top_and_bottom_ordered_by_confidence(birds_store):
    top = db.clip_candidates("birds", "Acanthiza reguloides", None, "top", 5)
    bottom = db.clip_candidates("birds", "Acanthiza reguloides", None, "bottom", 5)
    assert [round(c["confidence"], 2) for c in top] == [0.95, 0.80, 0.70, 0.55]
    assert bottom[0]["confidence"] == pytest.approx(0.55)
    # With four detections and n=5, both rules return the whole pool.
    assert {round(c["confidence"], 2) for c in top} == {round(c["confidence"], 2)
                                                        for c in bottom}


def test_clip_candidates_unknown_rule_raises(birds_store):
    with pytest.raises(ValueError):
        db.clip_candidates("birds", "Acanthiza reguloides", None, "bogus", 5)


def test_deployments_in_store(birds_store):
    assert db.deployments_in_store("birds") == [LOC_1, LOC_2]


def test_ensure_indexes_creates_and_is_idempotent(birds_store):
    names = db.ensure_indexes("birds")
    assert set(names) >= {"idx_dep", "idx_sci", "idx_conf", "idx_sp_conf"}
    assert db.ensure_indexes("birds") == names
    con = sqlite3.connect(birds_store)
    have = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='index'")}
    con.close()
    assert set(names) <= have


# --- charts: load_df + index dashboard ----------------------------------------
def test_load_df_scope_and_local_time(birds_store):
    allrows = charts.load_df("birds", None)
    assert len(allrows) == 7
    # dt_local is naive and keeps each detection's stored wall-clock hour.
    assert allrows["dt_local"].dt.tz is None
    assert str(allrows["dt_utc"].dt.tz) == "UTC"
    hours = sorted(allrows["dt_local"].dt.hour.unique())
    stored = sorted({int(t[11:13]) for t in allrows["detection_datetime"]})
    assert hours == stored
    assert len(charts.load_df("birds", [LOC_1])) == 4        # two Thornbill and two Magpie rows
    assert len(charts.load_df("birds", [])) == 0
    assert "dt_local" in charts.load_df("birds", []).columns
    assert len(charts.load_df("birds", None, sci_names=["Malurus cyaneus"])) == 1


def test_index_charts_full_payload(birds_store):
    c = charts.index_charts("bird", None)
    assert c["total_detections"] == 7 and c["species_count"] == 3
    assert c["top_species"]["labels"][0] == "Buff-rumped Thornbill"
    assert c["top_species"]["values"][0] == 4
    assert c["activity_by_hour"]["values"][10] == 2        # Thornbill and Magpie in f1.WAV at 10:00
    loc = dict(zip(c["location_comparison"]["labels"],
                   c["location_comparison"]["values"], strict=True))
    # The labels are db.humanise_location() names of each deployment_id.
    assert loc["Loc 1"] == 4 and loc["Loc 2"] == 3
    assert "effort_hours" in c
    # hits_vs_events is charts.index_events()'s payload.
    assert "hits_vs_events" not in c


def test_index_events_payload(birds_store):
    e = charts.index_events("bird", None)
    hve = dict(zip(e["hits_vs_events"]["labels"], e["hits_vs_events"]["hits"], strict=True))
    assert hve["Buff-rumped Thornbill"] == 4


def test_index_chart_labels_are_the_species_table_names(birds_store):
    table = {r["display_name"] for r in db.species_rows_for_class("bird", None)}
    assert "Superb Fairy-wren" in table and "Superb Fairywren" not in table
    top = charts.index_charts("bird", None)["top_species"]["labels"]
    events = charts.index_events("bird", None)["hits_vs_events"]["labels"]
    assert set(top) == table and set(events) == table


def test_species_charts_payload(birds_store):
    c = charts.species_charts("bird", "Buff-rumped Thornbill", None)
    assert len(c["activity_by_hour"]["values"]) == 24
    assert c["over_time"]["labels"][0] == "2024-09-12"
    assert sum(c["over_time"]["values"]) == 4


# --- app: index sort (_ordered_species) ---------------------------------------
def test_ordered_species_sorts_by_verdict_counts(birds_store, review_dir):
    from webapp import app, reviews
    reviews.init_db()
    # Accepts: Magpie 2, Thornbill 1, Fairywren 0.
    reviews.set_verdict(profile="birds", deployment_id=LOC_1, file="f1.WAV",
                        start_s=39.0, scientific_name="Gymnorhina tibicen",
                        common_name="Australian Magpie", confidence=0.88,
                        verdict="accept")
    reviews.set_verdict(profile="birds", deployment_id=LOC_1, file="f4.WAV",
                        start_s=1.0, scientific_name="Gymnorhina tibicen",
                        common_name="Australian Magpie", confidence=0.60,
                        verdict="accept")
    reviews.set_verdict(profile="birds", deployment_id=LOC_1, file="f1.WAV",
                        start_s=39.0, scientific_name="Acanthiza reguloides",
                        common_name="Buff-rumped Thornbill", confidence=0.95,
                        verdict="accept")

    by_correct = [r["common_name"] for r in
                  app._ordered_species("bird", settings.SCOPE_ALL, "accept")]
    assert by_correct == ["Australian Magpie", "Buff-rumped Thornbill",
                          "Superb Fairywren"]
    # not-reviewed = the clips the order still needs: Thornbill 3, Fairywren 1, Magpie 0
    by_todo = [r["common_name"] for r in
               app._ordered_species("bird", settings.SCOPE_ALL, "not-reviewed")]
    assert by_todo == ["Buff-rumped Thornbill", "Superb Fairywren",
                       "Australian Magpie"]


# --- routes -------------------------------------------------------------------
def test_index_charts_api(client):
    j = client.get("/api/charts/index?cls=bird&scope=all").json()
    assert j["total_detections"] == 7
    assert "effort_hours" in j and "hits_vs_events" not in j
    assert j["top_species"]["values"][0] == 4
    je = client.get("/api/charts/index/events?cls=bird&scope=all").json()
    assert je["hits_vs_events"]["hits"][0] == 4


def test_index_page_renders(client):
    r = client.get("/?profile=birds&scope=all&sort=frequency")
    assert r.status_code == 200
    assert "Buff-rumped Thornbill" in r.text


def test_deployments_page_renders(client):
    r = client.get("/deployments?profile=birds")
    assert r.status_code == 200


def test_deployments_page_survives_an_unreadable_nas(client, monkeypatch):
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", Unreadable("/mnt/nas"))
    r = client.get("/deployments?profile=birds")
    assert r.status_code == 200
    assert "NAS unreadable" in r.text


def test_deployments_page_shows_a_dash_when_no_nas_is_set(client, monkeypatch):
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", None)
    r = client.get("/deployments")
    assert r.status_code == 200
    assert "NAS unreadable" not in r.text
    assert '<span class="bad">—</span>' in r.text
    assert "no NAS mirror — keep the local copy" in r.text


def test_signoff_api_survives_an_unreadable_nas(client, monkeypatch):
    """A signed-off deployment's on_nas is None when NAS_AUDIO_DIR cannot be read."""
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", Unreadable("/mnt/nas"))
    client.post("/deployments/signoff",
                data={"dep_id": LOC_1, "signed_off": "1", "cls": "bird"},
                follow_redirects=False)
    r = client.get("/api/storage/signed-off")
    assert r.status_code == 200
    match = [d for d in r.json()["deployments"] if d["deployment_id"] == LOC_1]
    assert match and match[0]["on_nas"] is None
    assert match[0]["nas_readable"] is False


def test_audio_clip_404_when_source_absent(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", tmp_path / "no-nas")
    monkeypatch.setattr(settings.config, "DATA", tmp_path / "empty-data")
    r = client.get("/audio/clip", params={
        "profile": "birds", "common_name": "Buff-rumped Thornbill",
        "deployment_id": LOC_1, "file": "missing.WAV",
        "start_s": 39.0, "end_s": 42.0, "scientific_name": "Acanthiza reguloides"})
    assert r.status_code == 404


def test_audio_clip_serves_the_cut_file_and_a_byte_range(client, tmp_path, monkeypatch):
    from webapp import clips_cache
    cut = tmp_path / "cut.wav"
    cut.write_bytes(b"RIFF" + bytes(range(200)))
    monkeypatch.setattr(clips_cache, "extract_clip", lambda **kwargs: cut)
    params = {"profile": "birds", "common_name": "Buff-rumped Thornbill",
              "deployment_id": LOC_1, "file": "f1.WAV",
              "start_s": 39.0, "end_s": 42.0, "scientific_name": "Acanthiza reguloides"}
    r = client.get("/audio/clip", params=params)
    assert r.status_code == 200 and r.content == cut.read_bytes()
    assert r.headers["content-type"] == "audio/wav"
    part = client.get("/audio/clip", params=params, headers={"Range": "bytes=4-7"})
    assert part.status_code == 206 and part.content == bytes(range(4))


def test_audio_clip_500_names_ffmpeg_when_the_cut_fails(client, monkeypatch):
    from webapp import clips_cache

    def fail(**kwargs):
        raise clips_cache.ClipCutError("ffmpeg exited 1")
    monkeypatch.setattr(clips_cache, "extract_clip", fail)
    r = client.get("/audio/clip", params={
        "profile": "birds", "common_name": "Buff-rumped Thornbill",
        "deployment_id": LOC_1, "file": "f1.WAV",
        "start_s": 39.0, "end_s": 42.0, "scientific_name": "Acanthiza reguloides"})
    assert r.status_code == 500
    assert "ffmpeg" in r.json()["detail"]


def test_audio_reference_404_and_serve(client, tmp_path, monkeypatch):
    from webapp import app, clips_cache
    monkeypatch.setattr(app.config, "clips_dir", lambda profile: tmp_path / profile)
    assert client.get("/audio/reference",
                      params={"profile": "birds",
                              "common_name": "Buff-rumped Thornbill"}).status_code == 404
    # The route resolves the URL's common name to its scientific-name asset folder.
    d = tmp_path / "birds" / clips_cache.safe("Acanthiza reguloides")
    d.mkdir(parents=True)
    (d / "_REFERENCE_call.mp3").write_bytes(b"\xff\xfb\x00")
    r = client.get("/audio/reference",
                   params={"profile": "birds", "common_name": "Buff-rumped Thornbill"})
    assert r.status_code == 200 and "audio/mpeg" in r.headers["content-type"]


def test_assets_keyed_on_scientific_not_common(client, tmp_path, monkeypatch):
    from urllib.parse import quote

    from webapp import app, clips_cache
    monkeypatch.setattr(app.config, "clips_dir", lambda profile: tmp_path / profile)
    sci_dir = tmp_path / "birds" / clips_cache.safe("Acanthiza reguloides")
    sci_dir.mkdir(parents=True)
    (sci_dir / "_PHOTO_Acanthiza_reguloides_iNat.jpg").write_bytes(b"\xff\xd8\xff")
    assert not (tmp_path / "birds" / clips_cache.safe("Buff-rumped Thornbill")).exists()
    r = client.get(f"/photo/birds/{quote('Buff-rumped Thornbill')}")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/jpeg"
    assert r.content == b"\xff\xd8\xff"


# --- species picker -----------------------------------------------------------
def test_all_species_dedupes_across_stores_with_labels(birds_store):
    sp = db.all_species()
    by_sci = {s["scientific_name"]: s["label"] for s in sp}
    # Every profile reads birds_store, so each species comes from every store.
    assert set(by_sci) == {"Gymnorhina tibicen", "Acanthiza reguloides",
                           "Malurus cyaneus"}
    # The label is common_overrides.csv's name, over the store's "Superb Fairywren".
    assert by_sci["Malurus cyaneus"] == "Superb Fairy-wren (Malurus cyaneus)"
    assert [s["label"] for s in sp] == sorted(s["label"] for s in sp)


def test_all_species_carries_the_url_name_and_class(birds_store):
    wren = next(s for s in db.all_species() if s["scientific_name"] == "Malurus cyaneus")
    assert wren["common_name"] == "Superb Fairywren"      # the store's name, not the override
    assert wren["cls"] == "bird"


def test_species_picker_options_carry_the_url_name_and_class(client):
    r = client.get("/species/Australian%20Magpie?cls=bird&scope=all")
    assert ('<option value="Superb Fairy-wren (Malurus cyaneus)" data-sci="Malurus cyaneus" '
            'data-common="Superb Fairywren" data-cls="bird">') in r.text


def test_species_page_renders_species_picker(client):
    # The species-list datalist feeds the add-species typeahead on every clip.
    r = client.get("/species/Australian%20Magpie?cls=bird&scope=all")
    assert r.status_code == 200
    assert 'id="species-list"' in r.text
    assert 'class="addsp-name"' in r.text
    # Every species in the stores is offered, including one with no clip on this page.
    assert 'data-sci="Malurus cyaneus"' in r.text
    assert 'value="Superb Fairy-wren (Malurus cyaneus)"' in r.text


def _clip_keys(html: str) -> list[tuple[str, str]]:
    """The (file, start) of each clip <article> in *html*, in page order. Co-species rows
    carry data-file and data-start too, so the match starts at the article tag."""
    return re.findall(
        r'<article class="clip"[^>]*?data-file="([^"]+)"[^>]*?data-start="([^"]+)"', html)


# --- location labels ----------------------------------------------------------
def test_humanise_location_strips_property_and_titlecases():
    assert db.humanise_location("site-a/gate-at-road") == "Gate at Road"
    assert db.humanise_location("site-a/gully") == "Gully"
    assert db.humanise_location("site-a/edge-of-track") == "Edge of Track"
    assert db.humanise_location("site-b/north-fence") == "North Fence"
    assert db.humanise_location("site-a/gate-at-road-2") == "Gate at Road 2"
    # An id with no site part is humanised whole.
    assert db.humanise_location("the-back-paddock") == "The Back Paddock"


# --- 'all' browse mode: pagination + not-reviewed filter ----------------------
def test_all_clip_candidates_exhaustive_and_time_ordered(birds_store):
    # SYNTH_ROWS holds four Thornbill rows.
    rows = db.all_clip_candidates(["birds"], "Acanthiza reguloides", None)
    assert len(rows) == 4
    assert [r["detection_datetime"] for r in rows] == \
        sorted(r["detection_datetime"] for r in rows)
    assert all(r["detector"] == "birds" for r in rows)
    # scope filter narrows to one deployment
    loc2 = db.all_clip_candidates(["birds"], "Acanthiza reguloides", [LOC_2])
    assert {r["deployment_id"] for r in loc2} == {LOC_2}
    assert len(loc2) == 2


def test_species_all_mode_paginates(client):
    # cls=other reads the store through perch alone, so each Thornbill row appears once.
    base = "/species/Buff-rumped%20Thornbill?cls=other&scope=all&mode=all&n=3"
    p1 = client.get(base + "&page=1").text
    assert 'class="pagination"' in p1
    assert "page 1 of 2" in p1
    assert len(_clip_keys(p1)) == 3
    p2 = client.get(base + "&page=2").text
    assert "page 2 of 2" in p2
    assert len(_clip_keys(p2)) == 1
    assert len(set(_clip_keys(p1)) | set(_clip_keys(p2))) == 4
    assert set(_clip_keys(p1)).isdisjoint(_clip_keys(p2))


def test_species_all_mode_not_reviewed_filter(client):
    from webapp import reviews
    reviews.init_db()
    base = "/species/Buff-rumped%20Thornbill?cls=other&scope=all&mode=all&n=20"
    before = _clip_keys(client.get(base + "&status=not-reviewed").text)
    assert ("f1.WAV", "39.0") in before
    for prof in settings.class_detectors("other"):
        reviews.set_verdict(profile=prof, deployment_id=LOC_1, file="f1.WAV",
                            start_s=39.0, scientific_name="Acanthiza reguloides",
                            common_name="Buff-rumped Thornbill", confidence=0.95,
                            verdict="reject")
    after = _clip_keys(client.get(base + "&status=not-reviewed").text)
    assert ("f1.WAV", "39.0") not in after
    assert len(after) == len(before) - 1
    # An empty status= is no filter.
    assert ("f1.WAV", "39.0") in _clip_keys(client.get(base + "&status=").text)


@pytest.mark.parametrize("per_page,pages,first_n,last_n", [
    (1, 4, 1, 1),   # 4 detections, 1 per page -> 4 pages of 1
    (2, 2, 2, 2),   # 2 pages of 2
    (3, 2, 3, 1),   # 3 then 1
    (5, 1, 4, 4),   # all 4 on a single page
    (20, 1, 4, 4),  # per-page larger than the total -> still one page of 4
])
def test_all_mode_pagination_respects_per_page(client, per_page, pages, first_n, last_n):
    base = ("/species/Buff-rumped%20Thornbill?cls=other&scope=all&mode=all&n="
            + str(per_page))
    p1 = client.get(base + "&page=1").text
    assert "page 1 of " + str(pages) in p1
    assert len(_clip_keys(p1)) == first_n
    assert len(_clip_keys(client.get(base + "&page=" + str(pages)).text)) == last_n
    seen = []
    for pg in range(1, pages + 1):
        seen += _clip_keys(client.get(base + "&page=" + str(pg)).text)
    assert len(seen) == 4 and len(set(seen)) == 4


# --- default clip mode --------------------------------------------------------
@pytest.fixture
def perch_only_client(tmp_path, monkeypatch, review_dir, neutral_deployments):
    """A client whose birds store is empty and whose perch store holds three bird rows."""
    birds_path = tmp_path / "birds.sqlite"
    perch_path = tmp_path / "perch.sqlite"
    make_store(birds_path, [])                             # an empty store, still a detector
    make_store(perch_path, [
        {"file": "g%d.WAV" % i, "detection_datetime": "2024-09-12T0%d:00:00+10:00" % i,
         "hour": i, "start_s": 5.0, "end_s": 8.0,
         "scientific_name": "Carduelis chloris",
         "common_name": "European Greenfinch", "confidence": 0.999}
        for i in range(1, 4)])
    paths = {"birds": birds_path, "frogs": birds_path, "perch": perch_path}
    monkeypatch.setattr(settings.config, "db_path",
                        lambda p: paths.get(p, tmp_path / f"no-{p}.sqlite"))
    cls_csv = tmp_path / "species_class.csv"
    cls_csv.write_text("scientific_name,class\nCarduelis chloris,bird\n")  # else 'other'
    monkeypatch.setattr(settings.config, "species_class_path", lambda: cls_csv)
    db._species_class.cache_clear()
    from fastapi.testclient import TestClient

    from webapp.app import app
    with TestClient(app) as c:
        yield c
    db._species_class.cache_clear()


def test_default_mode_draws_from_the_detector_with_detections(perch_only_client):
    # No mode= opens the pooled random mode, which draws from the perch rows.
    r = perch_only_client.get("/species/European%20Greenfinch?cls=bird&scope=all")
    assert r.status_code == 200
    assert "No clips to show" not in r.text
    assert _clip_keys(r.text)


def test_clip_modes_greys_out_empty_detector(birds_store):
    # birds_store gives every profile a store, so the bird class has both detectors.
    modes = {m["key"]: m for m in app._clip_modes("bird", {"perch": 5})}
    assert modes["top:perch"]["enabled"] is True
    assert modes["top:birds"]["enabled"] is False
    assert modes["bottom:birds"]["enabled"] is False
    assert modes["random"]["enabled"] and modes["all"]["enabled"]
    assert all(m["enabled"] for m in app._clip_modes("bird"))


def test_index_count_links_default_to_20_per_page(birds_store, review_dir):
    # index.html links a verdict count only when it is nonzero.
    from fastapi.testclient import TestClient

    from webapp import reviews
    reviews.init_db()
    reviews.set_verdict(profile="birds", deployment_id=LOC_1, file="f1.WAV", start_s=39.0,
                        scientific_name="Acanthiza reguloides",
                        common_name="Buff-rumped Thornbill", confidence=0.95, verdict="reject")
    html = TestClient(app.app).get("/?cls=bird").text
    assert "mode=all&amp;n=20&amp;status=reject" in html      # & is HTML-escaped in href
