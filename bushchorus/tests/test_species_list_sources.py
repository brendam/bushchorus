"""Tests for the species-list sources."""
from __future__ import annotations

import types
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import species_list_sources as s

# ============================ name normalisation ===============================

def test_normalise_rolls_trinomial_to_binomial():
    assert s.normalise_name("Zosterops lateralis chlorocephalus") == "Zosterops lateralis"


def test_normalise_collapses_whitespace():
    assert s.normalise_name("  Litoria   ewingii ") == "Litoria ewingii"


def test_normalise_rejects_genus_only_and_sp():
    assert s.normalise_name("Corvus") is None
    assert s.normalise_name("Crinia sp") is None
    assert s.normalise_name("Litoria cf") is None
    assert s.normalise_name("") is None


def test_normalise_is_case_sensitive():
    assert s.normalise_name("litoria ewingii") == "litoria ewingii"


# ============================ expand_ambiguous =================================

def test_expand_two_full_binomials():
    assert s.expand_ambiguous("Geocrinia laevis or Crinia signifera") == \
        ["Geocrinia laevis", "Crinia signifera"]


def test_expand_genus_elided_second_alternative():
    assert s.expand_ambiguous("Litoria ewingii or verreauxii") == \
        ["Litoria ewingii", "Litoria verreauxii"]


def test_expand_drops_unidentifiable_alternative():
    assert s.expand_ambiguous("Litoria fallax or Crinia sp") == ["Litoria fallax"]


def test_expand_plain_label():
    assert s.expand_ambiguous("Crinia signifera") == ["Crinia signifera"]


# ================================ source_inat ==================================

def _inat_pages(pages: dict, total: int):
    """A get_json stub serving *pages* by the URL's page number, and the list of URLs it got."""
    calls = []

    def _get(url):
        calls.append(url)
        page = int(parse_qs(urlparse(url).query)["page"][0])
        results = pages.get(page, [])
        return {"results": results, "total_results": total}

    return _get, calls


def _ct(name, count, rank="species"):
    return {"count": count, "taxon": {"name": name, "rank": rank}}


def test_inat_unions_pages_and_stops_on_total():
    get, calls = _inat_pages(
        {1: [_ct("Corvus coronoides", 10), _ct("Cracticus tibicen", 8)],
         2: [_ct("Litoria ewingii", 3)]},
        total=3)
    got = s.source_inat(-37, 144, 25, per_page=2, get_json=get)
    assert got == {"Corvus coronoides", "Cracticus tibicen", "Litoria ewingii"}
    # Stops after page 2, when page * per_page reaches total_results.
    assert len(calls) == 2


def test_inat_empty_results_returns_empty_set():
    get, _ = _inat_pages({}, total=0)
    assert s.source_inat(-37, 144, 25, get_json=get) == set()


def test_inat_min_count_floor():
    get, _ = _inat_pages({1: [_ct("Corvus coronoides", 5), _ct("Rara avis", 1)]}, total=2)
    assert s.source_inat(-37, 144, 25, per_page=500, min_count=2, get_json=get) == \
        {"Corvus coronoides"}


def test_inat_drops_coarse_rank_and_null_taxon_rolls_subspecies():
    page = [
        _ct("Acanthiza pusilla", 9, rank="genus"),
        {"count": 4, "taxon": None},
        _ct("Zosterops lateralis chlorocephalus", 6, rank="subspecies"),
    ]
    get, _ = _inat_pages({1: page}, total=3)
    assert s.source_inat(-37, 144, 25, per_page=500, get_json=get) == {"Zosterops lateralis"}


# ================================ source_ala ===================================

def _ala_facets(results):
    return {"facetResults": [{"fieldName": "species", "fieldResult": results}]}


def test_ala_parses_facet_and_applies_min_count():
    payload = _ala_facets([
        {"label": "Crinia signifera", "count": 7664},
        {"label": "Heleioporus albopunctatus", "count": 1},
        {"label": "", "count": 50},
        {"label": "Litoria", "count": 30},                     # genus alone
    ])
    got = s.source_ala(-37, 144, 25, min_count=2, get_json=lambda url: payload)
    assert got == {"Crinia signifera"}


def test_ala_empty_facets_is_non_fatal():
    assert s.source_ala(-37, 144, 25, get_json=lambda url: {"facetResults": []}) == set()


def test_ala_radius_query_carries_lat_lon_radius():
    seen = {}

    def _get(url):
        seen["q"] = parse_qs(urlparse(url).query)
        return _ala_facets([{"label": "Corvus coronoides", "count": 9}])

    s.source_ala(-37.56, 143.85, 25, get_json=_get)
    assert seen["q"]["lat"] == ["-37.56"] and seen["q"]["lon"] == ["143.85"]
    assert seen["q"]["radius"] == ["25"]
    assert "cl1049" not in " ".join(seen["q"].get("fq", []))


def test_ala_region_query_uses_cl1049_and_no_radius():
    seen = {}

    def _get(url):
        seen["q"] = parse_qs(urlparse(url).query)
        return _ala_facets([{"label": "Crinia signifera", "count": 99}])

    s.source_ala(0, 0, 25, region="Region A", get_json=_get)
    assert any("Region A" in fq for fq in seen["q"]["fq"])
    assert "lat" not in seen["q"] and "radius" not in seen["q"]


# ============================== source_birdnet =================================

def test_birdnet_runs_the_year_round_2_4_geo_model_and_parses_scientific():
    seen = {}

    def fake_run(cmd, *a, **k):
        seen["cmd"] = cmd
        script, out, lat, lon, thresh = cmd[cmd.index("-c") + 1:]
        assert "version='2.4'" in script and "week" not in script
        assert (lat, lon, thresh) == ("-36.76", "144.28", "0.03")
        Path(out).write_text(
            "Cacatua galerita_Sulphur-crested Cockatoo\n"
            "Eolophus roseicapilla_Galah\n"
            "NoUnderscoreJunk\n\n")
        return types.SimpleNamespace(returncode=0)

    got = s.source_birdnet(-36.76, 144.28, sf_thresh=0.03, run=fake_run)
    assert got == {"Cacatua galerita", "Eolophus roseicapilla"}
    assert "birdnet_analyzer.species" not in seen["cmd"]


# ============================ source_vicfrognet ================================

def test_vicfrognet_emits_all_ambiguous_candidates(tmp_path):
    labels = tmp_path / "VicFrogNET_Labels.txt"
    labels.write_text(
        "Crinia signifera_Common Eastern Froglet\n"
        "Geocrinia laevis or Crinia signifera_Southern Smooth Froglet\n"
        "Litoria fallax or Crinia sp_Dwarf Tree Frog\n"
        "Litoria ewingii or verreauxii_Whistling Tree Frog\n")
    got = s.source_vicfrognet(labels_path=labels)
    assert {"Crinia signifera", "Geocrinia laevis", "Litoria fallax",
            "Litoria ewingii", "Litoria verreauxii"} <= got
    assert "Crinia sp" not in got


def test_vicfrognet_missing_file_returns_empty():
    assert s.source_vicfrognet(labels_path=Path("/nonexistent/labels.txt")) == set()


# =============================== source_curated ================================

def test_curated_strips_comments_and_blanks(tmp_path):
    f = tmp_path / "feral.txt"
    f.write_text("# header comment\n\nVulpes vulpes\nFelis catus  # the cat\n\n")
    assert s.source_curated(f) == {"Vulpes vulpes", "Felis catus"}


def test_curated_missing_file_returns_empty():
    assert s.source_curated(Path("/nonexistent/curated.txt")) == set()
