"""Tests for the reference popup: /api/reference/info, /audio/reference and co-species rows."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import references
from webapp import app as A
from webapp import settings
from webapp.tests._helpers import LOC_1

ND = "https://creativecommons.org/licenses/by-nc-nd/4.0/"
SA = "https://creativecommons.org/licenses/by-nc-sa/4.0/"
SCI = "Acanthiza reguloides"  # Buff-rumped Thornbill
CRINIA = "Crinia parinsignifera"  # Eastern Sign-bearing Froglet


@pytest.fixture
def cross_named_stores(tmp_path, monkeypatch):
    """Birds, frogs and perch stores. Frogs names CRINIA 'Eastern Sign-bearing Froglet',
    perch names it by its binomial, and birds lacks it."""
    from webapp.tests.conftest import _build_mg_store
    rows = {
        "birds": [(LOC_1, "f1.WAV", 39.0, 42.0,
                   "Gymnorhina tibicen", "Australian Magpie", 0.88)],
        "frogs": [(LOC_1, "f1.WAV", 39.0, 42.0,
                   CRINIA, "Eastern Sign-bearing Froglet", 0.90)],
        "perch": [(LOC_1, "f1.WAV", 38.0, 43.0,
                   CRINIA, CRINIA, 0.999)],
    }
    paths = {}
    for prof, r in rows.items():
        p = tmp_path / f"{prof}.sqlite"
        _build_mg_store(p, r)
        paths[prof] = p
    monkeypatch.setattr(settings.config, "db_path",
                        lambda profile: paths.get(profile, tmp_path / f"no-{profile}.sqlite"))
    cls_csv = tmp_path / "species_class.csv"
    cls_csv.write_text("scientific_name,class\n"
                       f"{CRINIA},frog\nGymnorhina tibicen,bird\n")
    monkeypatch.setattr(settings.config, "species_class_path", lambda: cls_csv)
    from webapp import db
    db._species_class.cache_clear()
    yield paths
    db._species_class.cache_clear()


@pytest.fixture
def cross_client(cross_named_stores, review_dir):
    from webapp.app import app
    with TestClient(app) as c:
        yield c


def _refs(tmp_path, monkeypatch, only_profile=None, sci=SCI):
    """Two credited reference clips for *sci*, served by `_species_clip_dir` for
    *only_profile* (every profile when None) and an empty folder for the others."""
    d = tmp_path / "refs" / sci.replace(" ", "_")
    d.mkdir(parents=True)
    files = ["_REFERENCE_a_1.mp3", "_REFERENCE_b_2.mp3"]
    for f in files:
        (d / f).write_bytes(b"ID3")
    references.write_clip_credits(d, [
        {"file": files[0], "attribution": f"Recordist A (Xeno-canto XC1), {ND}",
         "license": ND, "record": "https://xeno-canto.org/1", "source": "XC"},
        {"file": files[1], "attribution": f"Recordist B (Xeno-canto XC2), {SA}",
         "license": SA, "record": "https://xeno-canto.org/2", "source": "XC"},
    ])
    empty = tmp_path / "refs" / "empty"
    empty.mkdir(parents=True)
    monkeypatch.setattr(
        A, "_species_clip_dir",
        lambda profile, sci: d if only_profile in (None, profile) else empty)
    return d


def test_info_returns_count_credits_and_flags(client, tmp_path, monkeypatch):
    _refs(tmp_path, monkeypatch)
    j = client.get("/api/reference/info",
                   params={"profile": "birds",
                           "common_name": "Buff-rumped Thornbill"}).json()
    assert j["count"] == 2
    assert j["scientific_name"] == SCI
    assert j["asset_profile"] == "birds"
    assert [c["nd"] for c in j["credits"]] == [True, False]
    assert "Recordist A" in j["credits"][0]["display"]


def test_info_resolves_asset_profile_across_stores(client, tmp_path, monkeypatch):
    # the clips are only under birds, and the request comes from perch
    _refs(tmp_path, monkeypatch, only_profile="birds")
    j = client.get("/api/reference/info",
                   params={"profile": "perch",
                           "common_name": "Buff-rumped Thornbill"}).json()
    assert j["count"] == 2 and j["asset_profile"] == "birds"


def test_info_resolves_when_stores_disagree_on_common_name(cross_client, tmp_path,
                                                           monkeypatch):
    # a birds request under perch's name for the species (the binomial), with the clips
    # only under frogs. The name resolves from any store before the folders are searched.
    _refs(tmp_path, monkeypatch, only_profile="frogs", sci=CRINIA)
    j = cross_client.get("/api/reference/info",
                         params={"profile": "birds", "common_name": CRINIA}).json()
    assert j["scientific_name"] == CRINIA
    assert j["count"] == 2 and j["asset_profile"] == "frogs"


def test_audio_reference_resolves_when_stores_disagree_on_common_name(
        cross_client, tmp_path, monkeypatch):
    # a frogs request under the binomial, a name only the perch store carries
    _refs(tmp_path, monkeypatch, only_profile="frogs", sci=CRINIA)
    r = cross_client.get("/audio/reference",
                         params={"profile": "frogs", "common_name": CRINIA,
                                 "clip_index": 0})
    assert r.status_code == 200


def test_info_no_references_is_count_zero_not_404(client, tmp_path, monkeypatch):
    _refs(tmp_path, monkeypatch, only_profile="nowhere")
    r = client.get("/api/reference/info",
                   params={"profile": "birds",
                           "common_name": "Buff-rumped Thornbill"})
    assert r.status_code == 200 and r.json()["count"] == 0


def test_info_unknown_species_404(client):
    r = client.get("/api/reference/info",
                   params={"profile": "birds", "common_name": "No Such Bird"})
    assert r.status_code == 404


def test_corow_carries_popup_data(client, multigrid_store):
    # app.js reads data-profile and data-common from the co-species row
    r = client.get("/species/Buff-rumped%20Thornbill?cls=bird&scope=all")
    assert r.status_code == 200
    assert 'class="corow' in r.text
    assert "data-common=" in r.text and "data-profile=" in r.text


# --- Lookup by scientific name ------------------------------------------------
# A request with scientific_name resolves by it. An unknown one is a 404.

def test_info_by_scientific_name_ignores_unknown_display_name(client, tmp_path,
                                                              monkeypatch):
    _refs(tmp_path, monkeypatch)
    j = client.get("/api/reference/info",
                   params={"profile": "birds",
                           "common_name": "Pobblebonk-style Override",
                           "scientific_name": SCI})
    assert j.status_code == 200
    assert j.json()["scientific_name"] == SCI
    assert j.json()["count"] == 2


def test_info_unknown_scientific_name_404(client, tmp_path, monkeypatch):
    _refs(tmp_path, monkeypatch)
    r = client.get("/api/reference/info",
                   params={"profile": "birds", "common_name": "x",
                           "scientific_name": "Fakeus nonexistus"})
    assert r.status_code == 404


def test_audio_reference_by_scientific_name(client, tmp_path, monkeypatch):
    _refs(tmp_path, monkeypatch)
    r = client.get("/audio/reference",
                   params={"profile": "birds",
                           "common_name": "Pobblebonk-style Override",
                           "scientific_name": SCI, "clip_index": 0})
    assert r.status_code == 200
