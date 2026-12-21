"""Tests for ranking and selecting reference recordings."""
from __future__ import annotations

import reference_ranking
import step06_reference_calls as fetch

ND = "https://creativecommons.org/licenses/by-nc-nd/4.0/"
SA = "https://creativecommons.org/licenses/by-nc-sa/4.0/"


def cand(cid, *, lic=SA, q="A", typ="call", rec="Someone", length_s=10, also=(),
         playback="no", in_country=True, lat=None, lon=None):
    """A candidate in the shape xc_api.normalise_record builds. `lat` and `lon` default to
    None, a recording with no coordinates."""
    return {"id": str(cid), "lic": lic, "license": lic, "q": q, "type": typ,
            "recordist": rec, "length_s": length_s, "also": list(also),
            "playback": playback, "in_country": in_country, "source": "XC",
            "lat": lat, "lon": lon}


# ----------------------------------------------------------------------------- licence
# Licence is not a ranking term. A reference clip is served whole, so a no-derivatives
# licence places no limit on it.

def test_licence_does_not_affect_ranking():
    """A better-graded no-derivatives recording ranks above an open-licence one."""
    cands = [cand(1, lic=SA, q="B"), cand(2, lic=ND, q="A")]
    assert [c["id"] for c in reference_ranking.rank_candidates(cands)] == ["2", "1"]


def test_ordering_is_unchanged_when_only_the_licence_differs():
    """Recordings that differ only in licence keep their input order."""
    a, b = cand(1, lic=ND), cand(2, lic=SA)
    assert [c["id"] for c in reference_ranking.rank_candidates([a, b])] == ["1", "2"]
    assert [c["id"] for c in reference_ranking.rank_candidates([b, a])] == ["2", "1"]


def test_call_type_ranks_above_quality_grade():
    """Call type ranks above quality grade."""
    cands = [cand(1, q="B", typ="call"), cand(2, q="A", typ="song"), cand(3, q="A",
                                                                         typ="call")]
    assert [c["id"] for c in reference_ranking.rank_candidates(cands)] == ["3", "1", "2"]


# ---------------------------------------------------------------- playback
# XC's `playback-used` is yes, no or blank. Only a declared yes is ranked down.

def test_declared_playback_ranks_below_no_playback():
    cands = [cand(1, playback="yes"), cand(2, playback="no")]
    assert [c["id"] for c in reference_ranking.rank_candidates(cands)] == ["2", "1"]


def test_blank_playback_ranks_with_no_and_above_yes():
    """A blank `playback` ranks with `no`, and both rank above a declared `yes`."""
    unknown, declared_no, declared_yes = (cand(1, playback=""), cand(2, playback="no"),
                                          cand(3, playback="yes"))
    got = [c["id"] for c in
           reference_ranking.rank_candidates([declared_yes, unknown, declared_no])]
    assert got[-1] == "3", "a declared yes must rank last"
    assert set(got[:2]) == {"1", "2"}, "unknown and no must be indistinguishable"


# ---------------------------------------------------------------- diversity

def test_selection_spreads_across_call_types():
    """select_diverse takes each new call type before a better-ranked repeat.
    `alarm call` categorises as alarm alone (references.categorise)."""
    cands = [cand(1, typ="call", rec="A"), cand(2, typ="call", rec="B"),
             cand(3, typ="call", rec="C"), cand(4, typ="song", rec="D"),
             cand(5, typ="alarm call", rec="E")]
    got = reference_ranking.select_diverse(cands, 3)
    assert got[0]["id"] == "1", "the best-ranked candidate must still come first"
    assert {c["id"] for c in got} == {"1", "4", "5"}


def test_untyped_candidates_do_not_each_count_as_a_new_call_type():
    """Candidates with an empty `type` share one "(untyped)" bucket in select_diverse."""
    cands = [cand(1, typ="call", rec="A"), cand(2, typ="", rec="B"),
             cand(3, typ="", rec="C"), cand(4, typ="song", rec="D")]
    got = [c["id"] for c in reference_ranking.select_diverse(cands, 3)]
    assert got[0] == "1"
    assert "4" in got, "a typed candidate must beat a second untyped one on diversity"
    assert got.count("2") + got.count("3") <= 1, "only one untyped clip may count as new"


def test_selection_prefers_an_unused_recordist():
    """With no new call type left, select_diverse takes a new recordist next."""
    cands = [cand(1, typ="call", rec="Recordist A"), cand(2, typ="call", rec="Recordist A"),
             cand(3, typ="call", rec="Recordist B")]
    got = reference_ranking.select_diverse(cands, 2)
    assert [c["id"] for c in got] == ["1", "3"]


def test_selection_falls_back_to_rank_when_diversity_is_exhausted():
    """With no new type or recordist left, the last pass takes candidates in rank order."""
    cands = [cand(i, typ="call", rec="Only") for i in (1, 2, 3)]
    assert [c["id"] for c in reference_ranking.select_diverse(cands, 2)] == ["1", "2"]


def test_selection_returns_everything_when_want_exceeds_the_pool():
    cands = [cand(1), cand(2)]
    assert len(reference_ranking.select_diverse(cands, 5)) == 2


def test_selection_of_zero_or_empty_is_empty():
    assert reference_ranking.select_diverse([cand(1)], 0) == []
    assert reference_ranking.select_diverse([], 3) == []


def test_a_new_call_type_slot_goes_to_the_best_ranked_whatever_its_licence():
    """select_diverse gives a new call type's slot to the best-ranked candidate, whatever its
    licence."""
    cands = reference_ranking.rank_candidates(
        [cand(1, typ="call", lic=SA, rec="A"), cand(2, typ="song", lic=ND, rec="B"),
         cand(3, typ="song", lic=SA, rec="C", q="C")])
    got = reference_ranking.select_diverse(cands, 2)
    assert [c["id"] for c in got] == ["1", "2"]


# ======================================================================== --skip-covered
# The webapp serves a species' reference from the first profile in its class's
# config.CLASS_DETECTORS order that has one.

import config as _config  # noqa: E402
import references as _references  # noqa: E402


def _with_reference(root, sci):
    folder = root / _references.safe(sci)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"_REFERENCE_{_references.safe(sci)}_XC1_1.mp3").write_bytes(b"ID3")
    return folder


def test_a_species_already_covered_by_a_higher_profile_is_skipped(tmp_path, monkeypatch):
    """A species with reference audio in a profile ahead in config.CLASS_DETECTORS is covered."""
    monkeypatch.setattr(_config, "clips_dir", lambda p: tmp_path / p)
    _with_reference(tmp_path / "birds", "Acanthagenys rufogularis")
    assert fetch.covered_elsewhere("Acanthagenys rufogularis", "perch",
                                   {"Acanthagenys rufogularis": "bird"}) == "birds"


def test_the_highest_profile_is_never_skipped(tmp_path, monkeypatch):
    """The first profile in a class's CLASS_DETECTORS order is never covered."""
    monkeypatch.setattr(_config, "clips_dir", lambda p: tmp_path / p)
    _with_reference(tmp_path / "perch", "Acanthagenys rufogularis")
    assert fetch.covered_elsewhere("Acanthagenys rufogularis", "birds",
                                   {"Acanthagenys rufogularis": "bird"}) is None


def test_a_species_no_higher_profile_has_is_still_fetched(tmp_path, monkeypatch):
    """A higher profile's species folder with no `_REFERENCE_` audio leaves the species
    uncovered."""
    monkeypatch.setattr(_config, "clips_dir", lambda p: tmp_path / p)
    (tmp_path / "birds" / "Acanthagenys_rufogularis").mkdir(parents=True)
    assert fetch.covered_elsewhere("Acanthagenys rufogularis", "perch",
                                   {"Acanthagenys rufogularis": "bird"}) is None


def test_a_mammal_is_never_covered_elsewhere(tmp_path, monkeypatch):
    """A birds reference does not cover a mammal, whose only CLASS_DETECTORS profile is perch."""
    monkeypatch.setattr(_config, "clips_dir", lambda p: tmp_path / p)
    _with_reference(tmp_path / "birds", "Trichosurus vulpecula")
    assert fetch.covered_elsewhere("Trichosurus vulpecula", "perch",
                                   {"Trichosurus vulpecula": "mammal"}) is None


def test_an_unclassified_species_defaults_to_its_class_order(tmp_path, monkeypatch):
    """A species missing from the class map takes config.DEFAULT_CLASS."""
    monkeypatch.setattr(_config, "clips_dir", lambda p: tmp_path / p)
    _with_reference(tmp_path / "birds", "Genus species")
    assert fetch.covered_elsewhere("Genus species", "perch", {}) == "birds"


# ================================================================================== locality
# A coarse band of the distance to the nearest deployment site ranks between `in_country` and
# `length_s`. A recording with no coordinates is in LOCALITY_UNKNOWN_BAND, the middle band.

SITE = (-36.76, 144.28)                     # a neutral town standing in for a deployment site
SITES = [SITE]
NEAR = (-37.0, 144.0)                       # band 0
VIC = (-38.3, 145.0)                        # band 1
NSW = (-30.72, 143.51)                      # band 2, LOCALITY_UNKNOWN_BAND
QLD = (-16.9, 145.8)                        # band 3
UK = (51.5, -0.13)                          # band 3


def test_the_nearer_recording_ranks_first_when_all_else_is_equal():
    """Locality orders otherwise equal recordings in either input order."""
    far, near = cand(1, lat=QLD[0], lon=QLD[1]), cand(2, lat=NEAR[0], lon=NEAR[1])
    assert [c["id"] for c in reference_ranking.rank_candidates([far, near], SITES)] == ["2", "1"]
    assert [c["id"] for c in reference_ranking.rank_candidates([near, far], SITES)] == ["2", "1"]


def test_quality_grade_ranks_above_locality():
    """Quality grade ranks above locality."""
    local_b = cand(1, q="B", lat=NEAR[0], lon=NEAR[1])
    distant_a = cand(2, q="A", lat=QLD[0], lon=QLD[1])
    assert [c["id"] for c in
            reference_ranking.rank_candidates([local_b, distant_a], SITES)] == ["2", "1"]


def test_locality_cannot_outrank_call_type_background_or_declared_playback():
    """In each pair the local recording is worse on one term above locality, and ranks second."""
    def loses(worse_kwargs):
        local_worse = cand(1, lat=NEAR[0], lon=NEAR[1], **worse_kwargs)
        distant_better = cand(2, lat=UK[0], lon=UK[1], in_country=False)
        return [c["id"] for c in
                reference_ranking.rank_candidates([local_worse, distant_better], SITES)]
    assert loses({"typ": "song"}) == ["2", "1"], "a local song must not beat a distant call"
    assert loses({"also": ["Corvus coronoides"]}) == ["2", "1"], \
        "background species rank above locality"
    assert loses({"playback": "yes"}) == ["2", "1"], "declared playback ranks above locality"
    assert loses({"typ": "call, unusual barking call"}) == ["2", "1"], \
        "atypical ranks above locality"


def test_an_in_country_recording_ranks_above_a_foreign_one_in_the_same_band():
    """An Australian recording ranks above a foreign one in the same distance band."""
    au_far = cand(1, in_country=True, lat=QLD[0], lon=QLD[1])
    foreign = cand(2, in_country=False, lat=UK[0], lon=UK[1])
    assert [c["id"] for c in
            reference_ranking.rank_candidates([foreign, au_far], SITES)] == ["1", "2"]


def test_a_recording_with_no_coordinates_ranks_between_a_near_and_a_distant_one():
    """A recording with no coordinates ranks between a near one and a distant one."""
    unknown = cand(1, lat=None, lon=None)
    local = cand(2, lat=NEAR[0], lon=NEAR[1])
    distant = cand(3, lat=QLD[0], lon=QLD[1])
    got = [c["id"] for c in reference_ranking.rank_candidates([unknown, distant, local], SITES)]
    assert got == ["2", "1", "3"]


def test_a_recording_with_no_coordinates_ties_with_one_in_the_unknown_band():
    """A recording with no coordinates ties with one whose coordinates fall in the same band."""
    unknown = cand(1, lat=None, lon=None)
    mid = cand(2, lat=NSW[0], lon=NSW[1])           # band 2, LOCALITY_UNKNOWN_BAND
    assert [c["id"] for c in reference_ranking.rank_candidates([unknown, mid], SITES)] == ["1", "2"]
    assert [c["id"] for c in reference_ranking.rank_candidates([mid, unknown], SITES)] == ["2", "1"]


def test_unparseable_coordinates_are_treated_as_missing_not_as_distance_zero():
    """Blank and non-numeric `lat`/`lon` rank in LOCALITY_UNKNOWN_BAND."""
    junk = cand(1, lat="", lon="")
    also_junk = cand(2, lat="n/a", lon="n/a")
    mid = cand(3, lat=str(NSW[0]), lon=str(NSW[1]))
    assert [c["id"] for c in
            reference_ranking.rank_candidates([junk, also_junk, mid], SITES)] == ["1", "2", "3"]


def test_coordinates_are_read_as_strings_the_way_xc_sends_them():
    """String `lat`/`lon` parse to a distance."""
    far = cand(1, lat="-16.9", lon="145.8")
    near = cand(2, lat="-37.0", lon="144.0")
    assert [c["id"] for c in reference_ranking.rank_candidates([far, near], SITES)] == ["2", "1"]


def test_length_orders_within_a_band_and_locality_orders_across_bands():
    """Within one distance band the shorter recording ranks first."""
    long_local = cand(1, length_s=90, lat=NEAR[0], lon=NEAR[1])
    short_local = cand(2, length_s=8, lat=SITE[0], lon=SITE[1])
    assert [c["id"] for c in
            reference_ranking.rank_candidates([long_local, short_local], SITES)] == ["2", "1"]
    # Across bands the nearer recording ranks first, whatever its length.
    short_far = cand(3, length_s=8, lat=QLD[0], lon=QLD[1])
    long_local2 = cand(4, length_s=90, lat=NEAR[0], lon=NEAR[1])
    assert [c["id"] for c in
            reference_ranking.rank_candidates([short_far, long_local2], SITES)] == ["4", "3"]


def test_two_recordings_in_the_nearest_band_are_ordered_by_length():
    """Two band-0 recordings tie on locality and are ordered by length."""
    a = cand(1, length_s=40, lat=-37.0, lon=144.0)
    b = cand(2, length_s=12, lat=-36.5, lon=144.4)
    assert [c["id"] for c in reference_ranking.rank_candidates([a, b], SITES)] == ["2", "1"], \
        "within one band, the shorter clip must still win"


def test_locality_does_not_reorder_a_pool_that_has_no_coordinates_at_all():
    """With every candidate in LOCALITY_UNKNOWN_BAND, the other sort terms give the order."""
    pool = [cand(1, q="B", typ="song"), cand(2, q="A", typ="call", length_s=30),
            cand(3, q="A", typ="call", length_s=5), cand(4, q="A", typ="call",
                                                         also=["Corvus coronoides"])]
    assert [c["id"] for c in reference_ranking.rank_candidates(pool, SITES)] == ["3", "2", "4", "1"]


def test_distance_band_is_monotonic_in_true_distance():
    """A nearer point never gets a higher band number."""
    order = [SITE, NEAR, VIC, NSW, QLD, UK]
    bands = [reference_ranking._locality_rank(cand(i, lat=la, lon=lo), SITES)
             for i, (la, lo) in enumerate(order)]
    assert bands == sorted(bands), bands
    assert bands[0] < bands[-1], "the site must band better than the other hemisphere"


def test_a_recording_with_no_coordinates_bands_between_the_nearest_and_the_farthest():
    """A recording with no coordinates bands between one at the site and one in the UK."""
    neutral = reference_ranking._locality_rank(cand(1), SITES)
    best = reference_ranking._locality_rank(cand(2, lat=SITE[0], lon=SITE[1]), SITES)
    worst = reference_ranking._locality_rank(cand(3, lat=UK[0], lon=UK[1]), SITES)
    assert best < neutral < worst


def test_the_unknown_band_is_neither_the_nearest_nor_past_the_last_edge():
    assert (0 < reference_ranking.LOCALITY_UNKNOWN_BAND
            < len(reference_ranking.LOCALITY_BANDS_KM))


def test_call_type_diversity_takes_a_slot_ahead_of_locality():
    """Call-type diversity in select_diverse ranks above locality."""
    cands = reference_ranking.rank_candidates([
        cand(1, typ="call", rec="A", lat=NEAR[0], lon=NEAR[1]),
        cand(2, typ="call", rec="A", lat=SITE[0], lon=SITE[1]),
        cand(3, typ="song", rec="B", lat=QLD[0], lon=QLD[1])], SITES)
    got = [c["id"] for c in reference_ranking.select_diverse(cands, 2)]
    assert got[0] in {"1", "2"}, "the best-ranked local clip still leads"
    assert "3" in got, "a distant clip of a NEW type still takes the second slot"


def test_each_site_is_local_to_the_recordings_near_it():
    """With several sites, a recording near any one of them is in band 0."""
    sites = [SITE, QLD]
    at_qld = cand(1, lat=QLD[0] + 0.1, lon=QLD[1])
    at_site = cand(2, lat=NEAR[0], lon=NEAR[1])
    between = cand(3, lat=NSW[0], lon=NSW[1])
    assert reference_ranking._locality_rank(at_qld, sites) == 0
    assert reference_ranking._locality_rank(at_site, sites) == 0
    got = [c["id"] for c in reference_ranking.rank_candidates([between, at_qld, at_site], sites)]
    assert got == ["1", "2", "3"]           # 1 and 2 tie in band 0 and keep their input order


def test_with_no_sites_locality_does_not_reorder():
    """With no sites, every recording gets the same locality rank and the input order stands."""
    far, near = cand(1, lat=QLD[0], lon=QLD[1]), cand(2, lat=NEAR[0], lon=NEAR[1])
    assert [c["id"] for c in reference_ranking.rank_candidates([far, near])] == ["1", "2"]
    assert [c["id"] for c in reference_ranking.rank_candidates([near, far])] == ["2", "1"]
    assert (reference_ranking._locality_rank(far, [])
            == reference_ranking._locality_rank(cand(3), []))


def test_sites_are_one_point_per_deployment_from_the_store():
    """deployment_sites gives one point per distinct coordinate pair, skipping blanks and nulls."""
    import sqlite3
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE detections (deployment_id TEXT, lat, lon)")
    con.executemany("INSERT INTO detections VALUES (?, ?, ?)", [
        ("a", -36.76, 144.28), ("a", -36.76, 144.28),
        ("b", -37.56, 143.85), ("c", "", ""), ("d", None, None)])
    assert sorted(reference_ranking.deployment_sites(con)) == [(-37.56, 143.85), (-36.76, 144.28)]


def test_sites_are_combined_across_stores_and_a_missing_store_is_skipped(tmp_path):
    import sqlite3

    def store(name, rows):
        path = tmp_path / name
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE detections (deployment_id TEXT, lat, lon)")
        con.executemany("INSERT INTO detections VALUES (?, ?, ?)", rows)
        con.commit()
        con.close()
        return path
    birds = store("birds.sqlite", [("a", -36.76, 144.28), ("b", -37.56, 143.85)])
    frogs = store("frogs.sqlite", [("a", -36.76, 144.28), ("c", -16.9, 145.8)])
    got = reference_ranking.sites_in_stores([birds, frogs, tmp_path / "absent.sqlite"])
    assert got == [(-37.56, 143.85), (-36.76, 144.28), (-16.9, 145.8)]
