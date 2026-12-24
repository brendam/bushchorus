"""Tests that the reference-call fetchers save each raw response body to raw_dir."""
from __future__ import annotations

import json

import pytest

import netfetch
import step06_reference_calls as ref06
import xc_api

REAL_KEY = "s3cr3t-xc-key"


@pytest.fixture(autouse=True)
def _country(monkeypatch):
    """Every test here searches Australia first, whatever the environment sets."""
    monkeypatch.setattr(xc_api.config, "XC_COUNTRY", "australia")


def _rec(rid, *, type="call", q="A", length="0:05"):
    """A minimal Xeno-canto API v3 recording record."""
    return {"id": rid, "file": f"https://xeno-canto.org/{rid}/download",
            "type": type, "q": q, "length": length, "also": [],
            "playback-used": "no", "rec": "A. Recordist",
            "lic": "//creativecommons.org/licenses/by-nc-sa/4.0/",
            "en": "Test Bird", "rmk": ""}


# ───────────────────────────── Xeno-canto API v3 ─────────────────────────────

def test_v3_writes_the_australian_body_before_returning(monkeypatch, tmp_path):
    """The Australian query's body is saved with `_query` and `_fetched_at` added."""
    page = {"recordings": [_rec("1"), _rec("2")], "numRecordings": "2"}
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: page)
    out = xc_api.xeno_canto_v3_reference("Genus species", REAL_KEY, raw_dir=tmp_path)
    assert [c["id"] for c in out] == ["1", "2"]
    raw = tmp_path / "Genus_species__xc-v3-australia.json"
    assert raw.exists(), sorted(p.name for p in tmp_path.iterdir())
    body = json.loads(raw.read_text())
    assert [r["id"] for r in body["recordings"]] == ["1", "2"]
    assert body["_query"] == "gen:Genus sp:species cnt:australia"
    assert body["_fetched_at"]


def test_v3_raw_url_never_carries_the_api_key(monkeypatch, tmp_path):
    page = {"recordings": [_rec("1")]}
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: page)
    xc_api.xeno_canto_v3_reference("Genus species", REAL_KEY, raw_dir=tmp_path)
    text = (tmp_path / "Genus_species__xc-v3-australia.json").read_text()
    assert REAL_KEY not in text
    assert "key=<redacted>" in text


def test_v3_writes_the_global_body_too(monkeypatch, tmp_path):
    """An empty Australian result runs the global query, and both bodies are saved."""
    pages = [{"recordings": []}, {"recordings": [_rec("g1")]}]
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: pages.pop(0))
    out = xc_api.xeno_canto_v3_reference("Genus species", REAL_KEY, raw_dir=tmp_path)
    assert [c["id"] for c in out] == ["g1"]
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["Genus_species__xc-v3-australia.json",
                     "Genus_species__xc-v3-global.json"]
    au = json.loads((tmp_path / "Genus_species__xc-v3-australia.json").read_text())
    assert au["recordings"] == []


def test_v3_failed_fetch_leaves_an_error_record_and_still_raises(monkeypatch, tmp_path):
    def boom(url, **kw):
        raise RuntimeError("HTTP 503")

    monkeypatch.setattr(xc_api, "get_json", boom)
    with pytest.raises(RuntimeError):
        xc_api.xeno_canto_v3_reference("Genus species", REAL_KEY, raw_dir=tmp_path)
    body = json.loads((tmp_path / "Genus_species__xc-v3-australia.json").read_text())
    assert "HTTP 503" in body["error"]
    assert REAL_KEY not in body["_url"]
    assert "key=<redacted>" in body["_url"]


def test_v3_writes_nothing_when_no_raw_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: {"recordings": [_rec("1")]})
    xc_api.xeno_canto_v3_reference("Genus species", REAL_KEY)
    assert list(tmp_path.iterdir()) == []


def test_v3_names_the_file_by_the_name_actually_sent(monkeypatch, tmp_path):
    """The file is named from the search name the fetcher is given (fetch_species passes
    the alias-resolved name)."""
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: {"recordings": [_rec("1")]})
    xc_api.xeno_canto_v3_reference("Accipiter cirrocephalus", REAL_KEY, raw_dir=tmp_path)
    assert (tmp_path / "Accipiter_cirrocephalus__xc-v3-australia.json").exists()


# ─────────────────────────── the keyless GBIF path ───────────────────────────

def test_gbif_writes_the_match_and_occurrence_bodies(monkeypatch, tmp_path):
    def fake(url, **kw):
        if "species/match" in url:
            return {"usageKey": 42}
        return {"results": [{
            "media": [{"type": "Sound", "identifier": "https://x/1.mp3",
                       "license": "cc-by", "rightsHolder": "R"}],
            "behavior": "call", "references": "https://xeno-canto.org/XC7",
            "country": "AU", "vernacularName": "Test Bird"}]}

    monkeypatch.setattr(xc_api, "get_json", fake)
    monkeypatch.setattr(ref06.config, "COUNTRY_CODE", "AU")
    best = ref06.xeno_canto_reference("Genus species", raw_dir=tmp_path)
    assert best and best["source"] == "XC"
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["Genus_species__gbif-match.json",
                     "Genus_species__gbif-occurrence-au.json"]
    match = json.loads((tmp_path / "Genus_species__gbif-match.json").read_text())
    assert match["usageKey"] == 42
    assert match["_url"].startswith("https://api.gbif.org/v1/species/match")


def test_gbif_records_a_no_match_rather_than_nothing(monkeypatch, tmp_path):
    """A failed species match still leaves the match body on disk."""
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: {"matchType": "NONE"})
    assert ref06.xeno_canto_reference("Genus species", raw_dir=tmp_path) is None
    body = json.loads((tmp_path / "Genus_species__gbif-match.json").read_text())
    assert body["matchType"] == "NONE"


def test_gbif_genus_match_is_not_searched(monkeypatch, tmp_path):
    def fake(url, **kw):
        if "species/match" in url:
            return {"usageKey": 42, "rank": "GENUS", "matchType": "HIGHERRANK"}
        return {"results": [{
            "media": [{"type": "Sound", "identifier": "https://x/1.wav"}],
            "behavior": "call", "references": "https://xeno-canto.org/XC8",
            "species": "Genus otherspecies"}]}

    monkeypatch.setattr(xc_api, "get_json", fake)
    assert ref06.xeno_canto_reference("Genus species", raw_dir=tmp_path) is None
    assert [p.name for p in tmp_path.iterdir()] == ["Genus_species__gbif-match.json"]


def test_gbif_writes_the_global_occurrence_body_when_au_is_empty(monkeypatch, tmp_path):
    calls = []

    def fake(url, **kw):
        calls.append(url)
        if "species/match" in url:
            return {"usageKey": 42}
        if "&country=AU" in url:
            return {"results": []}
        return {"results": [{
            "media": [{"type": "Sound", "identifier": "https://x/1.mp3"}],
            "behavior": "song", "references": "https://xeno-canto.org/XC9"}]}

    monkeypatch.setattr(xc_api, "get_json", fake)
    monkeypatch.setattr(ref06.config, "COUNTRY_CODE", "AU")
    best = ref06.xeno_canto_reference("Genus species", raw_dir=tmp_path)
    assert best and best["region"] == "global"
    assert len(calls) == 3
    assert "species/match" in calls[0]
    assert calls[1].endswith("&country=AU")
    assert "taxonKey=42" in calls[2] and "country=" not in calls[2]
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["Genus_species__gbif-match.json",
                     "Genus_species__gbif-occurrence-au.json",
                     "Genus_species__gbif-occurrence-global.json"]


def test_gbif_writes_nothing_when_no_raw_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: {"matchType": "NONE"})
    assert ref06.xeno_canto_reference("Genus species") is None
    assert list(tmp_path.iterdir()) == []


# ───────────────────────────────── iNaturalist ─────────────────────────────────

def test_inat_writes_the_taxa_and_observation_bodies(monkeypatch, tmp_path):
    def fake(url, **kw):
        if "/taxa?" in url:
            return {"results": [{"id": 7, "name": "Genus species"}]}
        return {"results": [{"id": 55, "license_code": "cc-by",
                             "sounds": [{"file_url": "https://x/a.wav",
                                         "attribution": "someone"}]}]}

    monkeypatch.setattr(xc_api, "get_json", fake)
    monkeypatch.setattr(ref06.config, "INAT_PLACE_ID", "6744")
    ref = ref06.inat_reference("Genus species", raw_dir=tmp_path)
    assert ref and ref["source"] == "iNat"
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["Genus_species__inat-observations-place6744.json",
                     "Genus_species__inat-taxa.json"]
    taxa = json.loads((tmp_path / "Genus_species__inat-taxa.json").read_text())
    assert taxa["results"][0]["id"] == 7


def test_inat_records_an_empty_taxa_lookup(monkeypatch, tmp_path):
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: {"results": []})
    assert ref06.inat_reference("Genus species", raw_dir=tmp_path) is None
    body = json.loads((tmp_path / "Genus_species__inat-taxa.json").read_text())
    assert body["results"] == []


def test_inat_writes_nothing_when_no_raw_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: {"results": []})
    assert ref06.inat_reference("Genus species") is None
    assert list(tmp_path.iterdir()) == []


# ─────────────────────── find_references threads raw_dir ───────────────────────

def test_find_references_threads_raw_dir_to_the_v3_getter(monkeypatch, tmp_path):
    monkeypatch.setattr(ref06.config, "XENO_CANTO_API_KEY", REAL_KEY)
    monkeypatch.setattr(xc_api, "get_json", lambda url, **kw: {"recordings": [_rec("1")]})
    out = ref06.find_references("Genus species", top_n=1, raw_dir=tmp_path)
    assert [c["id"] for c in out] == ["1"]
    assert (tmp_path / "Genus_species__xc-v3-australia.json").exists()


def test_find_references_without_raw_dir_passes_the_v3_fetcher_two_arguments(monkeypatch, tmp_path):
    """Without raw_dir, find_references passes the v3 fetcher two arguments. Tests patch it
    with a two-argument callable."""
    monkeypatch.setattr(ref06.config, "XENO_CANTO_API_KEY", REAL_KEY)
    monkeypatch.setattr(xc_api, "xeno_canto_v3_reference",
                        lambda scientific_name, key: [
                            {"audio_url": "u", "id": "9", "source": "XC"}])
    assert [c["id"] for c in ref06.find_references("Genus species", top_n=1)] == ["9"]


# ───────────────────────────── netfetch.redact_key ──────────────────────────────

def test_redact_key_replaces_the_key_parameter_value():
    """redact_key replaces the value of the `key` query parameter."""
    url = "https://xeno-canto.org/api/3/recordings?query=nr%3A1&key=abc123&per_page=10"
    out = netfetch.redact_key(url)
    assert "abc123" not in out
    assert "key=<redacted>" in out
    assert "query=nr%3A1" in out  # the other parameters keep their percent-escapes
    assert netfetch.redact_key("https://x/?a=1") == "https://x/?a=1"
