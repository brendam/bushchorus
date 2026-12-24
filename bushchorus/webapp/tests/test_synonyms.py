"""Scientific-name synonyms merged across the detector stores (synonyms.csv)."""
from __future__ import annotations

import re

import pytest

from webapp import app, charts, db, order, reviews, settings
from webapp.tests._helpers import LOC_1

from .conftest import make_store
from .test_add_species import _post_add


def _build_store(path, rows):
    """Build a detections store at *path* from short row tuples, via make_store()."""
    make_store(path, [
        {"deployment_id": dep, "file": f, "start_s": s, "end_s": e,
         "scientific_name": sci, "common_name": com, "confidence": c}
        for (dep, f, s, e, sci, com, c) in rows])


@pytest.fixture
def synonym_stores(tmp_path, monkeypatch, neutral_deployments):
    """Birds and perch stores holding one species under two binomials and two common-name
    spellings, with a synonyms.csv that maps Calyptorhynchus funereus to Zanda funerea."""
    D = LOC_1
    birds = tmp_path / "birds.sqlite"
    perch = tmp_path / "perch.sqlite"
    _build_store(birds, [
        (D, "f1.WAV", 10.0, 13.0, "Calyptorhynchus funereus", "Yellow-tailed Black-Cockatoo", 0.8),
        (D, "f2.WAV", 20.0, 23.0, "Calyptorhynchus funereus", "Yellow-tailed Black-Cockatoo", 0.6),
    ])
    _build_store(perch, [
        (D, "f1.WAV", 9.0, 14.0, "Zanda funerea", "Yellow-tailed Black Cockatoo", 0.999),
        (D, "f3.WAV", 1.0, 6.0, "Zanda funerea", "Yellow-tailed Black Cockatoo", 0.999),
        (D, "f4.WAV", 2.0, 7.0, "Zanda funerea", "Yellow-tailed Black Cockatoo", 0.999),
    ])
    paths = {"birds": birds, "perch": perch}
    monkeypatch.setattr(settings.config, "db_path",
                        lambda profile: paths.get(profile, tmp_path / f"{profile}.sqlite"))
    cc = tmp_path / "species_class.csv"
    cc.write_text("scientific_name,class\nZanda funerea,bird\n"
                  "Calyptorhynchus funereus,bird\n")
    monkeypatch.setattr(settings.config, "species_class_path", lambda: cc)
    syn = tmp_path / "synonyms.csv"
    syn.write_text("scientific_name,canonical_name\n"
                   "Calyptorhynchus funereus,Zanda funerea\n")
    monkeypatch.setattr(settings.config, "synonyms_path", lambda: syn)
    for fn in (db._species_class, db._synonyms, db._synonyms_reverse):
        fn.cache_clear()
    yield paths
    for fn in (db._species_class, db._synonyms, db._synonyms_reverse):
        fn.cache_clear()


@pytest.fixture
def same_window_synonym_store(tmp_path, monkeypatch, neutral_deployments):
    """A perch store with one window labelled under both binomials of a synonym pair."""
    D = LOC_1
    perch = tmp_path / "perch.sqlite"
    _build_store(perch, [
        (D, "f1.WAV", 0.0, 5.0, "Zanda funerea", "Yellow-tailed Black Cockatoo", 0.9999),
        (D, "f1.WAV", 0.0, 5.0, "Calyptorhynchus funereus", "Tasmanian Cockatoo", 0.999),
        (D, "f1.WAV", 5.0, 10.0, "Zanda funerea", "Yellow-tailed Black Cockatoo", 0.9995),
        (D, "f2.WAV", 0.0, 5.0, "Calyptorhynchus funereus", "Tasmanian Cockatoo", 0.9991),
    ])
    paths = {"perch": perch}
    monkeypatch.setattr(settings.config, "db_path",
                        lambda profile: paths.get(profile, tmp_path / f"{profile}.sqlite"))
    cc = tmp_path / "species_class.csv"
    cc.write_text("scientific_name,class\nZanda funerea,bird\n"
                  "Calyptorhynchus funereus,bird\n")
    monkeypatch.setattr(settings.config, "species_class_path", lambda: cc)
    syn = tmp_path / "synonyms.csv"
    syn.write_text("scientific_name,canonical_name\n"
                   "Calyptorhynchus funereus,Zanda funerea\n")
    monkeypatch.setattr(settings.config, "synonyms_path", lambda: syn)
    for fn in (db._species_class, db._synonyms, db._synonyms_reverse):
        fn.cache_clear()
    yield paths
    for fn in (db._species_class, db._synonyms, db._synonyms_reverse):
        fn.cache_clear()


def test_a_window_labelled_under_two_binomials_is_one_detection(same_window_synonym_store):
    """Clip pools, species detail and class rows count the shared window once."""
    pool = db.all_clip_candidates(["perch"], "Zanda funerea", None)
    assert len(pool) == 3
    shared = [c for c in pool if c["file"] == "f1.WAV" and c["start_s"] == 0.0]
    assert len(shared) == 1 and shared[0]["confidence"] == 0.9999
    top = db.clip_candidates("perch", "Zanda funerea", None, "top", 5)
    assert len(top) == 3
    detail = db.species_detail_by_sci("perch", db.synonyms_of("Zanda funerea"), None)
    assert detail is not None
    assert detail["total"] == 3 and detail["locations"][0]["n"] == 3
    rows = db.species_rows_for_class("bird", None)
    assert len(rows) == 1 and rows[0]["counts"] == {"perch": 3}


def test_canonical_sci_and_synonyms_of(synonym_stores):
    assert db.canonical_sci("Calyptorhynchus funereus") == "Zanda funerea"
    assert db.canonical_sci("Zanda funerea") == "Zanda funerea"
    assert db.canonical_sci("Corvus mellori") == "Corvus mellori"
    assert set(db.synonyms_of("Calyptorhynchus funereus")) == \
        {"Zanda funerea", "Calyptorhynchus funereus"}
    assert set(db.synonyms_of("Zanda funerea")) == \
        {"Zanda funerea", "Calyptorhynchus funereus"}
    assert db.synonyms_of("Corvus mellori") == ["Corvus mellori"]


def test_a_canonical_name_missing_from_the_class_map_takes_its_synonyms_class(
        synonym_stores, tmp_path):
    (tmp_path / "species_class.csv").write_text(
        "scientific_name,class\nCalyptorhynchus funereus,bird\n")
    db._species_class.cache_clear()
    assert db.class_of("Zanda funerea") == "bird"
    assert db.class_of("Corvus mellori") == "other"


def test_species_rows_for_class_merges_synonyms(synonym_stores):
    rows = db.species_rows_for_class("bird", None)
    assert len(rows) == 1
    r = rows[0]
    assert r["scientific_name"] == "Zanda funerea"
    assert r["counts"] == {"birds": 2, "perch": 3}
    assert r["total"] == 3                                 # the max across detectors
    assert r["display_name"] == "Yellow-tailed Black-Cockatoo"   # a non-Perch name is preferred


def test_species_detail_for_class_merges_synonyms(synonym_stores):
    d = db.species_detail_for_class("bird", "Yellow-tailed Black-Cockatoo", None)
    assert d is not None
    assert d["scientific_name"] == "Zanda funerea"
    assert d["counts"] == {"birds": 2, "perch": 3}
    assert d["total"] == 3


def test_all_clip_candidates_pools_synonyms(synonym_stores):
    clips = db.all_clip_candidates(["birds", "perch"], "Zanda funerea", None)
    assert {c["scientific_name"] for c in clips} == \
        {"Zanda funerea", "Calyptorhynchus funereus"}
    assert len(clips) == 5                                 # 2 birds + 3 perch rows


def test_conservation_status_finds_a_row_under_a_synonym(synonym_stores, tmp_path,
                                                          monkeypatch):
    from webapp import app
    monkeypatch.setattr(app.config, "reports_dir", lambda profile: tmp_path)
    csv_path = tmp_path / "conservation_status.csv"
    header = "common_name,scientific_name,epbc,region,region_status,source_url\n"
    csv_path.write_text(header + "Cockatoo,Calyptorhynchus funereus,,VIC,Vulnerable,raw\n")
    assert app._conservation_status("birds", "Zanda funerea")["url"] == "raw"
    csv_path.write_text(header + "Cockatoo,Calyptorhynchus funereus,,VIC,Vulnerable,raw\n"
                        "Cockatoo,Zanda funerea,,VIC,Endangered,own\n")
    assert app._conservation_status("birds", "Zanda funerea")["url"] == "own"


def test_clip_candidates_resolves_synonym_within_store(synonym_stores):
    top = db.clip_candidates("perch", "Zanda funerea", None, "top", 5)
    assert len(top) == 3 and all(c["scientific_name"] == "Zanda funerea" for c in top)
    topb = db.clip_candidates("birds", "Zanda funerea", None, "top", 5)
    assert len(topb) == 2 and all(c["scientific_name"] == "Calyptorhynchus funereus"
                                  for c in topb)


def test_shipped_synonyms_csv_has_no_chains():
    """canonical_sci() looks a name up once, so a canonical name must not be a synonym."""
    got = db._read_common_csv(settings.config.synonyms_path())
    assert not set(got.values()) & set(got)


def test_verdict_counts_by_sci_groups_on_scientific(synonym_stores, review_dir):
    reviews.init_db()
    reviews.set_verdict(profile="birds", deployment_id=LOC_1, file="f1.WAV",
                        start_s=10.0, scientific_name="Calyptorhynchus funereus",
                        common_name="Yellow-tailed Black-Cockatoo", confidence=0.8,
                        verdict="reject")
    reviews.set_verdict(profile="birds", deployment_id=LOC_1, file="f2.WAV",
                        start_s=20.0, scientific_name="Zanda funerea",
                        common_name="Yellow-tailed Black-Cockatoo", confidence=0.6,
                        verdict="accept")
    by = reviews.verdict_counts_by_sci("birds", None)
    assert by.get("Calyptorhynchus funereus", {}).get("reject") == 1
    # The pool reads both rows under the canonical name.
    pool = order.ClassState("bird", None).pool("birds", "Zanda funerea")
    assert pool is not None
    assert pool.counts() == {"accept": 1, "likely": 0, "uncertain": 0, "reject": 1}
    assert order.ClassState("bird", None).pool("birds", "Calyptorhynchus funereus") is None


def test_per_detector_review_counts_and_clips_still_needed(synonym_stores, review_dir):
    reviews.init_db()
    detail = db.species_detail_for_class("bird", "Yellow-tailed Black-Cockatoo", None)
    assert detail is not None
    assert detail["counts"] == {"birds": 2, "perch": 3}
    reviews.set_verdict(profile="birds", deployment_id=LOC_1, file="f1.WAV",
                        start_s=10.0, scientific_name="Zanda funerea", common_name="x",
                        confidence=0.8, verdict="accept")
    reviews.set_verdict(profile="perch", deployment_id=LOC_1, file="f3.WAV",
                        start_s=1.0, scientific_name="Zanda funerea", common_name="x",
                        confidence=0.999, verdict="reject")
    reviews.set_verdict(profile="perch", deployment_id=LOC_1, file="f4.WAV",
                        start_s=2.0, scientific_name="Zanda funerea", common_name="x",
                        confidence=0.999, verdict="accept")
    per, pua = app._per_detector_review("bird", detail, None)
    by = {d["detector"]: d for d in per}
    assert by["birds"]["reviewed"] == 1 and by["birds"]["accept"] == 1
    assert by["perch"]["reviewed"] == 2 and by["perch"]["reject"] == 1
    assert by["birds"]["total"] == 2 and by["perch"]["total"] == 3
    # Pools no bigger than the pilot are censuses: each still needs its unverified clips.
    assert by["birds"]["more_needed"] == 1 and by["perch"]["more_needed"] == 1
    assert by["birds"]["plan"].census and by["perch"]["plan"].census
    assert pua == 0          # birds detected the species too


def test_perch_unique_accepted_for_perch_only_species(synonym_stores, review_dir):
    reviews.init_db()
    # A hand-built detail. The Perch-only gate reads only the keys of counts.
    detail = {"scientific_name": "Zanda funerea", "counts": {"perch": 5}}
    reviews.set_verdict(profile="perch", deployment_id=LOC_1, file="f3.WAV",
                        start_s=1.0, scientific_name="Zanda funerea", common_name="x",
                        confidence=0.999, verdict="accept")
    reviews.set_verdict(profile="perch", deployment_id=LOC_1, file="f4.WAV",
                        start_s=2.0, scientific_name="Zanda funerea", common_name="x",
                        confidence=0.999, verdict="likely")
    per, pua = app._per_detector_review("bird", detail, None)
    assert pua == 2          # accept + likely


# --- Species charts and the add-species guard ---------------------------------

def test_charts_count_a_window_labelled_under_two_binomials_once(same_window_synonym_store):
    """The perch store holds four rows on three windows; the charts count three, under the
    canonical name and its common name."""
    df = charts.load_df("perch", None)
    assert len(df) == 3
    assert set(df["scientific_name"]) == {"Zanda funerea"}
    assert set(df["common_name"]) == {"Yellow-tailed Black Cockatoo"}
    c = charts.species_charts("bird", "Yellow-tailed Black Cockatoo", None)
    assert sum(c["over_time"]["values"]) == 3
    ev = charts.index_events("bird", None)["hits_vs_events"]
    table = [r["display_name"] for r in db.species_rows_for_class("bird", None)]
    assert ev["labels"] == table and ev["hits"] == [3]


def test_species_charts_pool_stores_that_spell_the_common_name_differently(synonym_stores):
    c = charts.species_charts("bird", "Yellow-tailed Black-Cockatoo", None)
    # Every fixture row has DETECTION_DEFAULTS' 10:00 datetime: 2 birds + 3 perch.
    assert c["activity_by_hour"]["values"][10] == 5
    assert sum(c["over_time"]["values"]) == 5


def test_species_charts_reached_by_the_other_store_spelling(synonym_stores):
    # The perch store's spelling of the common name.
    c = charts.species_charts("bird", "Yellow-tailed Black Cockatoo", None)
    assert c["activity_by_hour"]["values"][10] == 5


def test_species_charts_unknown_species_is_empty_not_everything(synonym_stores):
    c = charts.species_charts("bird", "Not A Species", None)
    assert sum(c["activity_by_hour"]["values"]) == 0


def test_add_species_guard_sees_through_a_synonym(synonym_stores, review_dir):
    """Adding a clip's own species under its other binomial is refused with 409 and writes
    no human row."""
    from fastapi.testclient import TestClient

    from webapp.app import app
    D = LOC_1
    with TestClient(app) as c:
        r = _post_add(c, deployment_id=D, file="f1.WAV", start_s=9.0, end_s=14.0,
                      species="Calyptorhynchus funereus",
                      source_profile="perch", source_scientific_name="Zanda funerea")
        assert r.status_code == 409, r.text
        r = _post_add(c, deployment_id=D, file="f1.WAV", start_s=10.0, end_s=13.0,
                      species="Zanda funerea",
                      source_profile="birds",
                      source_scientific_name="Calyptorhynchus funereus")
        assert r.status_code == 409, r.text
        # A clip of another species, whose window holds a BirdNET row stored under the synonym.
        r = _post_add(c, deployment_id=D, file="f1.WAV", start_s=10.0, end_s=13.0,
                      species="Zanda funerea", source_profile="birds",
                      source_scientific_name="Cacatua galerita")
        assert r.status_code == 409, r.text
        assert "(BirdNET 2.4)" in r.json()["detail"]
    assert reviews.human_rows_for_window(D, "f1.WAV", 9.0) == []
    assert reviews.human_rows_for_window(D, "f1.WAV", 10.0) == []



def _card_verdict(client, file: str, start_s: float) -> str | None:
    html = client.get(f"/species/Yellow-tailed Black-Cockatoo?mode=all&clip={file}@{start_s}").text
    card = re.search(rf'<article class="clip"[^>]*data-file="{file}".*?</article>', html, re.S)
    assert card, html
    on = re.search(r'class="verdict v-([a-z-]+) on"', card.group(0))
    return on.group(1) if on else None


_SYNONYM_CARD = dict(profile="birds", deployment_id=LOC_1, file="f2.WAV", start_s=20.0,
                     scientific_name="Calyptorhynchus funereus",
                     common_name="Yellow-tailed Black-Cockatoo", confidence=0.6,
                     clip_mode="all", row_kind="primary")


def _stored_names() -> list[str]:
    with reviews._connect() as con:
        return [r[0] for r in con.execute("SELECT DISTINCT scientific_name FROM review")]


def test_a_card_stored_under_a_synonym_reads_its_verdict(synonym_stores, review_dir):
    """A verdict posted under a synonym is stored under the canonical name and reads back on
    the card and in /api/history, also after init_db runs again."""
    from fastapi.testclient import TestClient

    from webapp.app import app as web
    reviews.init_db()
    with TestClient(web) as c:
        r = c.post("/api/verdict", json={**_SYNONYM_CARD, "verdict": "accept"})
        assert r.status_code == 200, r.text
        assert _card_verdict(c, "f2.WAV", 20.0) == "accept"
    assert _stored_names() == ["Zanda funerea"]
    with TestClient(web) as c:
        assert _card_verdict(c, "f2.WAV", 20.0) == "accept"
        q = {k: _SYNONYM_CARD[k] for k in
             ("profile", "deployment_id", "file", "start_s", "scientific_name")}
        hist = c.get("/api/history", params=q).json()["history"]
        assert [h["verdict"] for h in hist] == ["accept"]


def test_a_confirm_on_a_card_stored_under_a_synonym(synonym_stores, review_dir):
    """A confirm posted under a synonym copies the other reviewer's verdict from its
    canonical-name row and stores the copy under the canonical name."""
    from fastapi.testclient import TestClient

    from webapp.app import app as web
    reviews.init_db()
    reviews.set_verdict(**{**_SYNONYM_CARD, "scientific_name": "Zanda funerea"},
                        verdict="reject", reviewer_id="other")
    with TestClient(web) as c:
        r = c.post("/api/verdict/confirm",
                   json={**_SYNONYM_CARD, "from_reviewer": "other"})
        assert r.status_code == 200, r.text
        assert r.json()["verdict"] == "reject"
        assert _card_verdict(c, "f2.WAV", 20.0) == "reject"
    assert _stored_names() == ["Zanda funerea"]

# --- The species picker and typed species names -------------------------------

def _picker(sci: str) -> list[dict]:
    db._all_species_cached.cache_clear()
    return [s for s in db.all_species()
            if db.canonical_sci(s["scientific_name"]) == db.canonical_sci(sci)]


def test_all_species_collapses_synonyms_to_one_canonical_entry(synonym_stores):
    entries = _picker("Zanda funerea")
    assert len(entries) == 1, entries
    assert entries[0]["scientific_name"] == "Zanda funerea"
    assert entries[0]["label"] == "Yellow-tailed Black-Cockatoo (Zanda funerea)"


def test_species_input_still_accepts_the_non_canonical_binomial(synonym_stores):
    db._all_species_cached.cache_clear()
    assert app._resolve_species_input("Calyptorhynchus funereus") == \
        ("Zanda funerea", "Yellow-tailed Black-Cockatoo")
    assert app._resolve_species_input("Zanda funerea") == \
        ("Zanda funerea", "Yellow-tailed Black-Cockatoo")


def test_reference_lookup_accepts_the_non_canonical_binomial(synonym_stores):
    db._all_species_cached.cache_clear()
    sci, _prof, _files = app._resolve_reference(
        "perch", "", scientific_name="Calyptorhynchus funereus")
    assert sci == "Zanda funerea"


def test_shipped_synonyms_csv_kinds_and_relabel_rows():
    """Shipped synonyms.csv: a known kind on every row, detector and note on relabel rows only."""
    import csv
    rows = [r for r in csv.reader(open(settings.config.synonyms_path(), newline=""))
            if r and r[0] and not r[0].lstrip().startswith("#")][1:]
    assert rows and all(len(r) == 5 for r in rows)
    relabel = [r for r in rows if r[2] == "relabel"]
    for r in rows:
        assert r[2] in db.RELABEL_KINDS, r
        if r[2] == "relabel":
            assert r[3] in settings.PROFILES and r[4].strip().endswith("."), r
        else:
            assert r[3] == "" and r[4] == "", r
    got = db.relabels()
    assert [g["scientific_name"] for g in got] == [r[0] for r in relabel]


def test_relabels_is_empty_for_a_two_column_file(synonym_stores):
    db.relabels.cache_clear()
    assert db.relabels() == []
    db.relabels.cache_clear()
