"""Route tests through the `client` TestClient, against the synthetic store.

Tests that need real field data are in test_routes_realdata.py.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from webapp import reviews, settings
from webapp.tests._helpers import LOC_1, draw_stamp

config = settings.config

THORNBILL = "Buff-rumped Thornbill"
THORNBILL_SCI = "Acanthiza reguloides"


def test_index_ok(client):
    r = client.get("/?cls=bird&scope=all&sort=frequency")
    assert r.status_code == 200
    assert "species" in r.text.lower()


def test_index_shows_version(client):
    from webapp.version import app_version
    r = client.get("/?cls=bird&scope=all")
    assert app_version() in r.text


def test_index_all_sorts_ok(client):
    for sort in ("frequency", "recent", "accept", "likely", "uncertain", "reject",
                 "not-reviewed"):
        assert client.get(f"/?cls=bird&scope=all&sort={sort}").status_code == 200


def test_index_per_detector_columns_replace_stacked_detectors(client):
    # the species table has a "#" total column and one count column per class detector
    html = client.get("/?cls=bird&scope=all&sort=frequency").text
    # the "#" header sorts by detections
    assert "sort=frequency" in html and ">#</a>" in html
    n = len(settings.class_detectors("bird"))
    assert n >= 1
    assert html.count('class="det-col num"') == n  # matches header cells only


def _first_in_order(sci: str) -> dict:
    """The first clip of the species' birds order, as a verdict payload."""
    from webapp import order
    det, dep, file, start_ms = order.ClassState("bird", None).next_clips(sci, ["birds"], 1)[0]
    return dict(profile=det, deployment_id=dep, file=file, start_s=start_ms / 1000,
                end_s=start_ms / 1000 + 3.0, scientific_name=sci, common_name=THORNBILL,
                confidence=0.9)


def test_index_shows_per_detector_precision_after_verdict(client):
    # one accept starts the run, so a precision estimate shows, provisional until finished
    assert 'class="dp' not in client.get("/?cls=bird&scope=all").text  # nothing reviewed yet
    assert client.post("/api/verdict", json=dict(
        _first_in_order(THORNBILL_SCI), verdict="accept")).json()["ok"]
    html = client.get("/?cls=bird&scope=all").text
    assert 'class="dp provisional"' in html
    assert ">100%</span>" in html


def test_index_tooltip_names_the_configured_confidence(client, monkeypatch):
    monkeypatch.setattr(settings, "REVIEW_CONFIDENCE", 0.9)
    assert client.post("/api/verdict", json=dict(
        _first_in_order(THORNBILL_SCI), verdict="accept")).json()["ok"]
    html = client.get("/?cls=bird&scope=all").text
    assert "90% interval" in html
    assert "95% interval" not in html


def test_a_verdict_on_a_clip_no_store_holds_is_not_counted(client):
    """An orphan verdict (its detection is in no store) is outside every pool."""
    assert client.post("/api/verdict", json=dict(
        profile="birds", deployment_id=LOC_1, file="ip.WAV",
        start_s=1.0, end_s=4.0, scientific_name=THORNBILL_SCI,
        common_name=THORNBILL, confidence=0.9, verdict="accept")).json()["ok"]
    assert 'class="dp' not in client.get("/?cls=bird&scope=all").text


def test_unknown_class_404(client):
    assert client.get("/?cls=lizards").status_code == 404


def test_species_page_and_charts_api(client):
    assert client.get(f"/species/{THORNBILL}?cls=bird&scope=all").status_code == 200
    j = client.get(f"/api/charts/species/{THORNBILL}?cls=bird&scope=all").json()
    assert "activity_by_hour" in j and len(j["activity_by_hour"]["values"]) == 24


def test_review_progress_carries_species_key(client):
    # the progress panel carries the scientific name the live counter matches verdicts on
    r = client.get(f"/species/{THORNBILL}?cls=bird&scope=all")
    assert f'id="review-progress" data-sci="{THORNBILL_SCI}"' in r.text


def test_species_page_shows_the_figure_after_a_verdict(client):
    # one accept at the start of the order gives a precision estimate, provisional until finished
    assert "rp-precision" not in client.get(
        f"/species/{THORNBILL}?cls=bird&scope=all").text
    assert client.post("/api/verdict", json=dict(
        _first_in_order(THORNBILL_SCI), verdict="accept")).json()["ok"]
    r = client.get(f"/species/{THORNBILL}?cls=bird&scope=all")
    assert "rp-precision" in r.text
    assert "provisional" in r.text
    assert "precision <b>100%</b>" in r.text
    assert "3 more needed (every clip)" in r.text      # four clips: a census


def test_progress_api_renders_the_block(client):
    r = client.get(f"/api/progress?common_name={THORNBILL}&cls=bird&scope=all")
    assert r.status_code == 200
    assert 'class="rp-row' in r.text and 'data-detector="birds"' in r.text
    assert client.get("/api/progress?common_name=Nobody&cls=bird&scope=all").status_code == 404


def test_species_page_shows_per_detector_verdict_tally(client):
    assert 'class="rp-verdicts"' not in client.get(
        f"/species/{THORNBILL}?cls=bird&scope=all").text
    base = dict(profile="birds", deployment_id=LOC_1,
                scientific_name=THORNBILL_SCI, common_name=THORNBILL, confidence=0.9)
    assert client.post("/api/verdict", json=dict(
        base, file="f1.WAV", start_s=39.0, end_s=42.0, verdict="accept")).json()["ok"]
    assert client.post("/api/verdict", json=dict(
        base, file="f2.WAV", start_s=10.0, end_s=13.0, verdict="reject")).json()["ok"]
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all").text
    assert 'class="rp-verdicts"' in html
    assert '<span class="ok" title="accept"><b>1</b>&nbsp;✓</span>' in html
    assert '<span class="bad" title="reject"><b>1</b>&nbsp;✗</span>' in html


def test_species_clip_modes_and_bad_mode(client):
    base = f"/species/{THORNBILL}?cls=bird&scope=all"
    for mode in ("random", "all"):
        r = client.get(f"{base}&mode={mode}")
        assert r.status_code == 200, mode
        assert f'value="{mode}"' in r.text
    # an unknown mode still renders the page
    assert client.get(f"{base}&mode=bogus").status_code == 200


def test_species_not_in_scope_redirects_to_index(client):
    r = client.get("/species/Totally%20Made%20Up%20Bird?cls=bird&scope=all",
                   follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].startswith("/?")
    assert "cls=bird" in r.headers["location"]


def test_verdict_roundtrip_persists_and_appends_history(client):
    payload = dict(profile="birds", deployment_id=LOC_1,
                   file="t.WAV", start_s=1.0, end_s=4.0,
                   scientific_name=THORNBILL_SCI,
                   common_name=THORNBILL, confidence=0.9,
                   verdict="accept")
    assert client.post("/api/verdict", json=payload).json()["ok"]
    payload["verdict"] = "reject"
    out = client.post("/api/verdict", json=payload).json()
    assert out["verdict"] == "reject"
    assert out["updated_at"] == out["history"][-1]["changed_at"]
    assert out["updated_at"].endswith("+00:00")
    assert [h["verdict"] for h in out["history"]] == ["accept", "reject"]

    h = client.get("/api/history", params={
        "profile": "birds", "deployment_id": LOC_1, "file": "t.WAV",
        "start_s": 1.0, "scientific_name": THORNBILL_SCI}).json()
    assert len(h["history"]) == 2


def test_remarks_roundtrip_via_api(client):
    payload = dict(profile="birds", deployment_id=LOC_1,
                   file="cow.WAV", start_s=2.0, end_s=5.0,
                   scientific_name="Bos taurus", common_name="Cattle",
                   confidence=0.999, verdict="reject", remarks="firewood?")
    out = client.post("/api/verdict", json=payload).json()
    assert out["remarks"] == "firewood?"


def test_verdict_api_records_serving_context(client):
    """Each history row records the clip_mode and row_kind sent with that save, or NULL."""
    payload = dict(profile="birds", deployment_id=LOC_1,
                   file="sc.WAV", start_s=1.0, end_s=4.0,
                   scientific_name=THORNBILL_SCI,
                   common_name=THORNBILL, confidence=0.9,
                   verdict="accept", clip_mode="random:birds", row_kind="primary")
    out = client.post("/api/verdict", json=payload).json()
    assert out["ok"]
    assert out["history"][-1]["clip_mode"] == "random:birds"
    assert out["history"][-1]["row_kind"] == "primary"
    del payload["clip_mode"], payload["row_kind"]
    out = client.post("/api/verdict", json=payload).json()
    assert out["history"][-1]["clip_mode"] is None


def test_verdict_api_rejects_bad_serving_context(client):
    r = client.post("/api/verdict", json=dict(
        profile="birds", deployment_id="d", file="f", start_s=1.0,
        scientific_name="s", verdict="accept", clip_mode="sideways"))
    assert r.status_code == 400
    r = client.post("/api/verdict", json=dict(
        profile="birds", deployment_id="d", file="f", start_s=1.0,
        scientific_name="s", verdict="accept", row_kind="banana"))
    assert r.status_code == 400


def test_species_page_stamps_resolved_mode_on_clips(client):
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all&mode=all&n=20").text
    assert 'data-mode="all"' in html
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all").text
    assert 'data-mode="random"' in html


def test_species_page_stamps_full_draw_context(client):
    """data-draw on each clip row is the draw context its verdict saves as draw_params."""
    from webapp import reviews
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all&mode=random&n=10").text
    draw = draw_stamp(html)
    assert draw["scope"] == "all" and draw["n"] == 10
    assert draw["pool_n"] == 4             # the species' detections across the detectors
    assert draw["order_salt"] == reviews.order_salt()
    assert "seed" not in draw
    # The All mode records its filters and page.
    draw = draw_stamp(client.get(
        f"/species/{THORNBILL}?cls=bird&scope=all&mode=all&status=not-reviewed").text)
    assert draw["status"] == "not-reviewed" and draw["page"] == 1
    assert "order_salt" not in draw


def test_verdict_api_records_draw_params(client):
    payload = dict(profile="birds", deployment_id=LOC_1,
                   file="dp.WAV", start_s=1.0, end_s=4.0,
                   scientific_name=THORNBILL_SCI,
                   common_name=THORNBILL, confidence=0.9,
                   verdict="accept", clip_mode="random", row_kind="primary",
                   draw_params={"scope": "all", "status": "not-reviewed",
                                "n": 10, "seed": 0, "pool_n": 42})
    out = client.post("/api/verdict", json=payload).json()
    assert out["ok"]
    assert out["history"][-1]["draw_params"]["pool_n"] == 42
    del payload["draw_params"]
    out = client.post("/api/verdict", json=payload).json()
    assert out["history"][-1]["draw_params"] is None


def test_verdict_api_rejects_bad_draw_params(client):
    r = client.post("/api/verdict", json=dict(
        profile="birds", deployment_id="d", file="f", start_s=1.0,
        scientific_name="s", verdict="accept", draw_params="not-an-object"))
    assert r.status_code == 422     # 422 = pydantic type rejection


def test_invalid_verdict_rejected(client):
    r = client.post("/api/verdict", json=dict(
        profile="birds", deployment_id="d", file="f", start_s=1.0,
        scientific_name="s", verdict="bogus"))
    assert r.status_code == 400


def test_signoff_records_and_surfaces_in_api(client):
    dep = LOC_1
    before = client.get("/api/storage/signed-off").json()
    assert all(d["deployment_id"] != dep or not d["signed_off"]
               for d in before["deployments"])
    r = client.post("/deployments/signoff",
                    data={"dep_id": dep, "signed_off": "1", "cls": "bird"},
                    follow_redirects=False)
    assert r.status_code == 303
    after = client.get("/api/storage/signed-off").json()
    match = [d for d in after["deployments"] if d["deployment_id"] == dep]
    assert match and match[0]["signed_off"] is True
    assert "on_nas" in match[0] and "state" in match[0]
    html = client.get("/deployments?cls=bird").text
    assert f'data-signoff-at="{match[0]["updated_at"]}"' in html
    assert match[0]["updated_at"][:16].replace("T", " ") + " UTC" in html


def test_backup_endpoint_writes_timestamped_snapshot(client, tmp_path, monkeypatch):
    bdir = tmp_path / "backups"
    monkeypatch.setattr(settings, "BACKUP_DIR", bdir)
    r = client.post("/api/backup")
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] and j["size_bytes"] > 0
    p = Path(j["path"])
    assert p.exists() and p.parent == bdir
    assert p.name.startswith("reviews-") and p.suffix == ".sqlite"
    assert "T" in p.stem            # the date-time separator in the stamp
    import sqlite3
    con = sqlite3.connect(p)
    v = con.execute("PRAGMA user_version").fetchone()[0]
    con.close()
    assert v == reviews.SCHEMA_VERSION


def test_backup_endpoint_keeps_each_click(client, tmp_path, monkeypatch):
    """Two back-to-back backups keep two files. The filename stamp carries microseconds."""
    bdir = tmp_path / "backups"
    monkeypatch.setattr(settings, "BACKUP_DIR", bdir)
    p1 = client.post("/api/backup").json()["path"]
    p2 = client.post("/api/backup").json()["path"]
    assert p1 != p2
    assert len(list(bdir.glob("reviews-*.sqlite"))) == 2


def test_backup_endpoint_reports_a_sqlite_failure_as_a_message(client, tmp_path,
                                                               monkeypatch):
    import sqlite3
    bdir = tmp_path / "backups"
    monkeypatch.setattr(settings, "BACKUP_DIR", bdir)

    def _boom(dest):
        raise sqlite3.OperationalError("output file already exists")

    monkeypatch.setattr(reviews, "backup", _boom)
    r = client.post("/api/backup")
    assert r.status_code == 409
    assert "output file already exists" in r.json()["detail"]
    assert str(bdir) in r.json()["detail"]


def test_photo_placeholder_served(client):
    r = client.get("/photo/birds/Totally%20Made%20Up%20Bird")
    assert r.status_code == 200
    assert "svg" in r.headers["content-type"]


# --- Species page over multigrid_store ---------------------------------------

@pytest.fixture
def mg_client(multigrid_store, review_dir):
    from webapp.app import app
    with TestClient(app) as c:
        yield c


def test_species_page_renders_cospecies_rows_and_gates_cross_grid_reject(mg_client):
    r = mg_client.get(
        "/species/Buff-rumped%20Thornbill?cls=bird&scope=all&mode=all&n=20")
    assert r.status_code == 200
    html = r.text
    assert 'class="corow"' in html
    assert 'data-sci="Crinia signifera"' in html          # the frogs detector, same 3 s window
    # The fox's 38-43 s window lies inside the played audio (39-42 s plus CLIP_PAD_S
    # each side), so its reject is enabled.
    assert 'crossgrid' in html and 'data-sci="Vulpes vulpes"' in html
    assert "disabled title=\"Reject is locked" not in html
    # the page-top expand/collapse default control is present
    assert 'id="cospecies-default"' in html


def test_cross_grid_reject_gated_when_window_exceeds_played_audio(mg_client):
    """The Colluricincla window (43-46 s) ends past the Koala clip's played 38-45 s."""
    r = mg_client.get("/species/Koala?cls=mammal&scope=all&mode=all&n=20")
    assert r.status_code == 200
    html = r.text
    assert 'crossgrid' in html and 'data-sci="Colluricincla harmonica"' in html
    assert "disabled title=\"Reject is locked" in html


def test_cross_grid_rows_carry_left_right_window_keys(mg_client):
    """The earlier of the two cross-grid windows on the Koala clip is L, the later is R."""
    import re
    html = mg_client.get("/species/Koala?cls=mammal&scope=all&mode=all&n=20").text
    def slot(sci):
        m = re.search(rf'data-sci="{sci}".*?class="cg-slot[^"]*"[^>]*>(\w)<', html, re.S)
        return m and m.group(1)
    assert slot("Malurus cyaneus") == "L"
    assert slot("Colluricincla harmonica") == "R"
    # The L/R pill takes its row's detector colour class.
    assert 'class="cg-slot m-birds"' in html


def test_species_page_shows_model_badges_and_drops_redundant_review_pill(mg_client):
    r = mg_client.get(
        "/species/Buff-rumped%20Thornbill?cls=bird&scope=all&mode=all&n=20")
    assert r.status_code == 200
    html = r.text
    # Badges for the clip (birds), the co-species row (frogs) and the cross-grid row (perch).
    assert 'class="mbadge m-birds"' in html
    assert 'class="mbadge m-frogs"' in html
    assert 'class="mbadge m-perch"' in html
    assert 'review-pill' not in html


def test_birdnet3_has_its_own_badge_class_slice_and_review_count(multigrid_store, review_dir,
                                                                tmp_path):
    from webapp import app as app_module
    from webapp import db

    from .conftest import _build_mg_store
    multigrid_store["birdnet3"] = tmp_path / "birdnet3.sqlite"
    _build_mg_store(multigrid_store["birdnet3"], [
        (LOC_1, "f1.WAV", 39.0, 42.0, THORNBILL_SCI, THORNBILL, 0.7),
        (LOC_1, "f1.WAV", 39.0, 42.0, "Crinia signifera", "Common Eastern Froglet", 0.6),
    ])
    with TestClient(app_module.app) as c:
        index = c.get("/?cls=bird&scope=all").text
        assert 'class="mbadge m-birdnet3"' in index
        assert "Common%20Eastern%20Froglet" not in index
        about = c.get("/about?cls=bird").text
        assert '<b>BirdNET 3.0</b><sup><a href="#src-birdnet3">' in about
        assert 'id="src-birdnet3"' in about
        page = c.get(f"/species/{THORNBILL}?cls=bird&scope=all&mode=all&n=20").text
        assert '<span class="mbadge m-birdnet3"' in page and ">BirdNET 3.0</span>" in page
        reviews.set_verdict(profile="birdnet3", deployment_id=LOC_1, file="f1.WAV",
                            start_s=39.0, scientific_name=THORNBILL_SCI,
                            common_name=THORNBILL, confidence=0.7, verdict="accept")
        detail = db.species_detail_for_class("bird", THORNBILL, None)
        assert detail is not None
        per, _ = app_module._per_detector_review("bird", detail, None)
        reviewed = {d["detector"]: d["reviewed"] for d in per}
        assert reviewed == {"birds": 0, "birdnet3": 1}


# --- Clips per page and the default draw -------------------------------------

def test_clip_n_choice_is_remembered_across_links_that_drop_it(mg_client):
    sp = "/species/Buff-rumped%20Thornbill?cls=bird&scope=all"
    # An explicit n= sets CLIP_N_COOKIE, which the TestClient sends on later requests.
    r = mg_client.get(f"{sp}&mode=all&n=20")
    assert r.status_code == 200
    assert 'value="20" selected' in r.text
    r = mg_client.get(f"{sp}&mode=random")
    assert 'value="20" selected' in r.text, "n= reverted to the default"
    r = mg_client.get(f"{sp}&mode=random&n=3")
    assert 'value="3" selected' in r.text
    r = mg_client.get(f"{sp}&mode=all")
    assert 'value="3" selected' in r.text


def test_a_clips_per_page_cookie_the_menu_does_not_offer_is_ignored(client):
    client.cookies.set("clip_n", "1")
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all&mode=all").text
    assert 'value="20" selected' in html
    client.cookies.set("clip_n", "5")
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all&mode=all").text
    assert 'value="5" selected' in html


def test_default_landing_is_the_order_20_at_a_time(client):
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all").text
    # "draw from" is random mode's detector menu.
    assert 'name="mode" value="random"' in html
    assert "draw from" in html
    assert "more needed" in html
    # settings.DEFAULT_CLIP_N
    assert 'value="20" selected' in html


def test_species_page_shows_no_conservation_badge_without_a_status_row(client):
    """A species with no conservation_status.csv row shows no badge."""
    html = client.get(f"/species/{THORNBILL}?cls=bird&scope=all").text
    assert 'class="constatus' not in html


def test_pages_are_not_stored_by_the_browser_and_assets_are(client):
    for url in ("/", "/about", "/how-to-review",
                "/species/Buff-rumped%20Thornbill?cls=bird&scope=all"):
        r = client.get(url)
        assert r.status_code == 200, url
        assert r.headers.get("cache-control") == "no-store", url
    for url in ("/static/app.js", "/healthz"):
        r = client.get(url)
        assert r.status_code == 200, url
        assert "no-store" not in r.headers.get("cache-control", ""), url
