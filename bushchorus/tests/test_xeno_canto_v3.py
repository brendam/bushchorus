"""Tests for choosing reference recordings from Xeno-canto API v3 results."""
from __future__ import annotations

import pytest

import reference_audition
import reference_verdicts
import step06_reference_calls as ref06
import xc_api


@pytest.fixture(autouse=True)
def _country(monkeypatch):
    """Every test here searches Australia first, whatever the environment sets."""
    monkeypatch.setattr(xc_api.config, "XC_COUNTRY", "australia")


def _rec(rid, *, type="call", q="A", length="0:05", also=None, playback="no"):
    """A Xeno-canto API v3 recording with *rid* as its id. The defaults are a short
    quality-A call with no background species and no playback."""
    return {"id": rid, "file": f"https://xeno-canto.org/{rid}/download",
            "type": type, "q": q, "length": length, "also": also or [],
            "playback-used": playback, "rec": "A. Recordist",
            "lic": "//creativecommons.org/licenses/by-nc-sa/4.0/",
            "en": "Test Bird", "rmk": f"remark {rid}"}


def test_v3_ranks_on_type_then_grade_background_playback_and_length(monkeypatch):
    # Each record but "1" differs from the default in one field the ranking demotes.
    page = {"recordings": [
        _rec("2", type="song"),
        _rec("3", q="C"),
        _rec("4", also=["Other sp"]),
        _rec("5", playback="yes"),
        _rec("6", length="2:30"),
        _rec("1"),
    ]}
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: page)
    out = xc_api.xeno_canto_v3_reference("Genus species", "fake-key")
    assert out, "expected candidates"
    assert out[0]["id"] == "1"
    assert out[0]["region"] == "Australia"     # the stub answers the Australian query first
    assert out[0]["rmk"] == "remark 1"         # XC's remarks field, carried as sent
    assert "XC1" in out[0]["attribution"]
    assert [c["id"] for c in out] == ["1", "6", "5", "4", "3", "2"]


def test_v3_demotes_recordist_flagged_atypical_calls(monkeypatch):
    """A call whose type the recordist marks unusual ranks below a plain call and above a
    song."""
    page = {"recordings": [
        _rec("odd", type="call, unusual 'barking' call."),
        _rec("song", type="song"),
        _rec("plain", type="call"),
    ]}
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: page)
    ids = [c["id"] for c in xc_api.xeno_canto_v3_reference("Genus species", "fake-key")]
    assert ids == ["plain", "odd", "song"]



def test_v3_ranks_nearer_the_given_sites_first(monkeypatch):
    """The v3 fetcher ranks the recording nearer the given site first."""
    page = {"recordings": [{**_rec("qld"), "lat": "-16.9", "lon": "145.8"},
                           {**_rec("vic"), "lat": "-36.8", "lon": "144.3"}]}
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: page)

    def ids(sites):
        return [c["id"] for c in
                xc_api.xeno_canto_v3_reference("Genus species", "k", sites=sites)]
    assert ids([(-36.76, 144.28)]) == ["vic", "qld"]
    assert ids([(-16.92, 145.77)]) == ["qld", "vic"]


def test_find_references_passes_its_sites_to_the_fetcher(monkeypatch):
    """find_references passes its sites through to the v3 fetcher."""
    seen = {}

    def fetcher(scientific_name, key, **kw):
        seen.update(kw)
        return [xc_api.normalise_record(_rec("1"), in_country=True)]
    monkeypatch.setattr(ref06.config, "XENO_CANTO_API_KEY", "k")
    monkeypatch.setattr(xc_api, "xeno_canto_v3_reference", fetcher)
    ref06.find_references("Genus species", sites=[(-36.76, 144.28)])
    assert seen["sites"] == [(-36.76, 144.28)]


def test_scoped_queries_try_the_country_then_worldwide():
    assert xc_api.scoped_queries("Genus", "species", "australia") == [
        ("australia", "gen:Genus sp:species cnt:australia"),
        ("global", "gen:Genus sp:species")]
    assert xc_api.scoped_queries("Genus", "species", "") == [("global", "gen:Genus sp:species")]


def test_a_country_name_with_a_space_is_quoted():
    assert xc_api.scoped_queries("Genus", "species", "united kingdom")[0] == (
        "united kingdom", 'gen:Genus sp:species cnt:"united kingdom"')


def test_v3_with_no_country_runs_one_worldwide_query(monkeypatch):
    monkeypatch.setattr(xc_api.config, "XC_COUNTRY", "")
    urls = []

    def get(url, **kw):
        urls.append(url)
        return {"recordings": [_rec("1")]}
    monkeypatch.setattr(xc_api, "get_json", get)
    out = xc_api.xeno_canto_v3_reference("Genus species", "k")
    assert len(urls) == 1 and "cnt" not in urls[0]
    assert out[0]["in_country"] is False
    assert out[0]["region"] == "global"


def test_v3_marks_the_country_query_and_names_the_region(monkeypatch):
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: {"recordings": [_rec("1")]})
    out = xc_api.xeno_canto_v3_reference("Genus species", "k")
    assert out[0]["in_country"] is True
    assert out[0]["region"] == "Australia"


def test_a_cached_record_is_in_country_by_its_cnt_field(monkeypatch):
    assert xc_api.normalise_record({**_rec("1"), "cnt": "Australia"})["in_country"] is True
    assert xc_api.normalise_record({**_rec("1"), "cnt": "Brazil"})["in_country"] is False
    monkeypatch.setattr(xc_api.config, "XC_COUNTRY", "")
    assert xc_api.normalise_record({**_rec("1"), "cnt": "Australia"})["in_country"] is False
    assert xc_api.normalise_record({**_rec("1"), "cnt": ""})["in_country"] is False

def test_audition_puts_the_heard_candidate_first_then_fills_in_rank_order():
    cands = [_rec(i) for i in ("a", "b", "c", "d")]
    for c, cid in zip(cands, ("a", "b", "c", "d"), strict=True):
        c["id"] = cid
    # Only b clears AUDITION_MIN_CONF. d's 0.40 is under it.
    scores = {"a": 0.001, "b": 0.90, "c": 0.004, "d": 0.40}
    picked = reference_audition.choose_audited(cands, scores, want=2)
    assert [c["id"] for c in picked] == ["b", "a"]


def test_audition_bar_rejects_a_marginal_clip_when_clear_ones_exist():
    """A candidate scoring below the audition bar loses its place to one above it."""
    cands = [_rec(i) for i in ("weak", "clear")]
    for c, cid in zip(cands, ("weak", "clear"), strict=True):
        c["id"] = cid
    picked = reference_audition.choose_audited(cands, {"weak": 0.19, "clear": 0.99},
                                               want=1)
    assert picked[0]["id"] == "clear"


def test_audition_falls_back_to_rank_when_too_few_are_heard():
    """choose_audited() fills the slots left after the heard candidates in metadata rank order.
    With no scores at all it keeps the rank order."""
    cands = [_rec(i) for i in ("a", "b", "c")]
    for c, cid in zip(cands, ("a", "b", "c"), strict=True):
        c["id"] = cid
    picked = reference_audition.choose_audited(
        cands, {"a": 0.001, "b": 0.002, "c": 0.60}, want=3)
    assert [c["id"] for c in picked] == ["c", "a", "b"]
    picked = reference_audition.choose_audited(cands, {}, want=2)
    assert [c["id"] for c in picked] == ["a", "b"]


def test_rejects_from_keeps_only_reject_rows_in_any_letter_case(tmp_path):
    """A missing verdict file gives an empty set."""
    p = tmp_path / "reference_rejects.csv"
    p.write_text(
        "scientific_name,source,id,verdict,reviewer,date,reason\n"
        "Petroica phoenicea,XC,744191,reject,reviewer-a,2026-01-01,reason a\n"
        "Petroica phoenicea,XC,366977,keep,reviewer-a,2026-01-01,reason b\n"
        "Turdus merula,XC,999,REJECT,reviewer-a,2026-01-01,case is ignored\n")
    rejects = reference_verdicts.rejects_from(reference_verdicts.load_verdicts(p))
    assert rejects == {("XC", "744191"), ("XC", "999")}
    absent = reference_verdicts.load_verdicts(tmp_path / "absent.csv")
    assert reference_verdicts.rejects_from(absent) == set()


def test_find_references_drops_rejected_candidates(monkeypatch):
    """find_references() drops a v3 candidate whose (source, id) is in *rejects*."""
    page = {"recordings": [_rec("744191"), _rec("366977")]}
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: page)
    monkeypatch.setattr(ref06.config, "XENO_CANTO_API_KEY", "fake-key")
    out = ref06.find_references("Genus species", top_n=3, rejects={("XC", "744191")})
    assert [c["id"] for c in out] == ["366977"]


def test_v3_prefers_australia_then_stops(monkeypatch):
    calls = []

    def fake(url, **kw):
        calls.append(url)
        return {"recordings": [_rec("au1")]}

    monkeypatch.setattr(xc_api, "get_json", fake)
    out = xc_api.xeno_canto_v3_reference("Genus species", "k")
    assert out[0]["id"] == "au1"
    assert len(calls) == 1 and "australia" in calls[0]


def test_find_references_uses_v3_when_key_set(monkeypatch):
    monkeypatch.setattr(ref06.config, "XENO_CANTO_API_KEY", "key")
    monkeypatch.setattr(xc_api, "xeno_canto_v3_reference",
                        lambda scientific_name, key: [
                            {"audio_url": "u", "id": "9", "source": "XC"}])
    monkeypatch.setattr(ref06, "xeno_canto_reference",
                        lambda scientific_name: pytest.fail("GBIF fallback should not run"))
    out = ref06.find_references("Genus species", top_n=3)
    assert [r["id"] for r in out] == ["9"]


def test_find_references_falls_back_without_key(monkeypatch):
    monkeypatch.setattr(ref06.config, "XENO_CANTO_API_KEY", "")
    monkeypatch.setattr(xc_api, "xeno_canto_v3_reference",
                        lambda scientific_name, key: pytest.fail("v3 must not run without a key"))
    monkeypatch.setattr(ref06, "xeno_canto_reference",
                        lambda scientific_name: {"audio_url": "u", "id": "g1", "source": "XC"})
    out = ref06.find_references("Genus species", top_n=3)
    assert len(out) == 1 and out[0]["id"] == "g1"      # one recording whatever top_n is
