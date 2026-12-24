"""Tests for the species-to-class map the review web app's class tabs use."""
from __future__ import annotations

import sqlite3

import pytest

import build_species_class as b


@pytest.fixture(autouse=True)
def no_birdnet_models(monkeypatch, tmp_path):
    """A birdnet model folder that does not exist, so no test reads the downloaded labels."""
    monkeypatch.setenv("BIRDNET_APP_DATA", str(tmp_path / "birdnet"))

# ============================ pure classifier ==================================

def test_classify_assigns_by_precedence_and_defaults_to_other():
    class_sets = [
        ("frog", {"Crinia signifera", "Litoria ewingii"}),
        ("mammal", {"Phascolarctos cinereus", "Vulpes vulpes"}),
        ("bird", {"Corvus mellori", "Litoria ewingii"}),  # overlaps the frog set
    ]
    names = {"Crinia signifera", "Phascolarctos cinereus", "Corvus mellori",
             "Litoria ewingii", "Tiliqua scincoides"}
    out = b.classify(names, class_sets)
    assert out["Crinia signifera"] == "frog"
    assert out["Phascolarctos cinereus"] == "mammal"
    assert out["Corvus mellori"] == "bird"
    assert out["Litoria ewingii"] == "frog"        # in two sets, takes the first set's class
    assert out["Tiliqua scincoides"] == "other"    # in no set -> other


def test_classify_covers_every_input_name():
    out = b.classify({"A b", "C d"}, [("bird", {"A b"})])
    assert set(out) == {"A b", "C d"}
    assert out["C d"] == "other"


def test_classify_overrides_win_over_autoclass():
    class_sets = [("bird", {"Zanda funerea"})]   # auto would say bird
    # override flips a misaligned name, and rescues one that matched nothing
    out = b.classify({"Zanda funerea", "Ranoidea raniformis"}, class_sets,
                     overrides={"Zanda funerea": "bird", "Ranoidea raniformis": "frog"})
    assert out == {"Zanda funerea": "bird", "Ranoidea raniformis": "frog"}


def test_load_overrides_parses_csv_skipping_header_and_comments(tmp_path):
    f = tmp_path / "ov.csv"
    f.write_text("# comment\nscientific_name,class\nZanda funerea,bird\n"
                 "Ranoidea raniformis,frog\nBad line,notaclass\n")
    got = b.load_overrides(f)
    assert got == {"Zanda funerea": "bird", "Ranoidea raniformis": "frog"}  # bad class dropped


def test_load_overrides_missing_file_is_empty(tmp_path):
    assert b.load_overrides(tmp_path / "nope.csv") == {}


# ============================ BirdNET label parsing ============================

def test_birdnet_labels_parses_binomials_and_rolls_trinomials(tmp_path):
    f = tmp_path / "labels.txt"
    f.write_text(
        "Corvus mellori_Little Raven\n"
        "Zosterops lateralis chlorocephalus_Capricorn Silvereye\n"  # subspecies -> binomial
        "\n"
        "Pavo cristatus_Indian Peafowl\n"
    )
    got = b.birdnet_labels(labels_path=f)
    assert got == {"Corvus mellori", "Zosterops lateralis", "Pavo cristatus"}


# ============================ store species ====================================

def _make_store(path, names):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE detections (scientific_name TEXT)")
    con.executemany("INSERT INTO detections(scientific_name) VALUES (?)",
                    [(n,) for n in names])
    con.commit()
    con.close()


def test_store_species_returns_distinct(tmp_path):
    p = tmp_path / "detections.sqlite"
    _make_store(p, ["Corvus mellori", "Corvus mellori", "Anas superciliosa"])
    assert b.store_species(p) == {"Corvus mellori", "Anas superciliosa"}


def test_store_species_missing_file_is_empty(tmp_path):
    assert b.store_species(tmp_path / "nope.sqlite") == set()


# ============================ class-set assembly (network faked) ===============

def _fake_ala(by_class: dict[str, list[str]]):
    """A get_json stub for source_ala(): the *by_class* species for the URL's class fq."""
    import urllib.parse

    def get_json(url):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        fqs = q.get("fq", [])
        cls = next((fq.split("class:", 1)[1] for fq in fqs if fq.startswith("class:")), None)
        species = by_class.get(cls or "", [])
        return {"facetResults": [{"fieldName": "species",
                                  "fieldResult": [{"label": s, "count": 9} for s in species]}]}
    return get_json


def test_build_class_sets_buckets_each_taxon(tmp_path):
    # local sources
    birds_lbl = tmp_path / "bn.txt"
    birds_lbl.write_text("Corvus mellori_Little Raven\nAnas superciliosa_Pacific Black Duck\n")
    canids = tmp_path / "canids.txt"
    canids.write_text("# feral\nVulpes vulpes\nCanis lupus\n")
    frog_lbls = tmp_path / "frog.txt"
    frog_lbls.write_text("Crinia signifera_Common Froglet\nLitoria ewingii_Brown Tree Frog\n")

    sets = b.build_class_sets(
        locations=[(-36.76, 144.28)],
        birds_store={"Corvus mellori"}, frogs_store={"Crinia signifera"},
        birdnet_labels_path=birds_lbl, vicfrognet_labels=frog_lbls, canids_path=canids,
        get_json=_fake_ala({"Mammalia": ["Phascolarctos cinereus", "Trichosurus vulpecula"],
                            "Reptilia": ["Tiliqua scincoides"]}))
    d = dict(sets[:4])
    assert "Corvus mellori" in d["bird"] and "Anas superciliosa" in d["bird"]
    assert "Crinia signifera" in d["frog"] and "Litoria ewingii" in d["frog"]
    assert "Vulpes vulpes" in d["mammal"] and "Phascolarctos cinereus" in d["mammal"]
    assert "Tiliqua scincoides" in d["other"]
    # order is precedence: frog, mammal, bird, other, then BirdNET 3.0's frog, mammal, bird
    assert [c for c, _ in sets] == ["frog", "mammal", "bird", "other",
                                    "frog", "mammal", "bird"]


def test_a_name_no_other_source_holds_takes_its_birdnet3_taxon_group(tmp_path):
    bn3 = tmp_path / "birdnet" / "acoustic-models" / "v3.0" / "labels_raw-abc.csv"
    bn3.parent.mkdir(parents=True)
    bn3.write_text(
        "\ufeffix,scientific_name,common_name,taxon_group\n"
        "0,Corvus mellori,Little Raven,Amphibia\n"
        "1,Limnodynastes dumerilii,Pobblebonk,Amphibia\n"
        "2,Petaurus notatus,Krefft's Glider,Mammalia\n"
        "3,Ninox boobook,Southern Boobook,Aves\n"
        "4,Teleogryllus commodus,Black Field Cricket,Insecta\n", encoding="utf-8")
    birds_lbl = tmp_path / "bn.txt"
    birds_lbl.write_text("Corvus mellori_Little Raven\n")
    sets = b.build_class_sets(
        locations=[], birds_store=set(), frogs_store=set(), birdnet_labels_path=birds_lbl,
        vicfrognet_labels=tmp_path / "none.txt", canids_path=tmp_path / "none.txt")
    out = b.classify({"Corvus mellori", "Limnodynastes dumerilii", "Petaurus notatus",
                      "Ninox boobook", "Teleogryllus commodus"}, sets)
    assert out == {"Corvus mellori": "bird", "Limnodynastes dumerilii": "frog",
                   "Petaurus notatus": "mammal", "Ninox boobook": "bird",
                   "Teleogryllus commodus": "other"}


def test_build_class_sets_classifies_koala_as_mammal_end_to_end(tmp_path):
    birds_lbl = tmp_path / "bn.txt"
    birds_lbl.write_text("Corvus mellori_Little Raven\n")
    canids = tmp_path / "canids.txt"
    canids.write_text("Vulpes vulpes\n")
    frog_lbls = tmp_path / "frog.txt"
    frog_lbls.write_text("Crinia signifera_Common Froglet\n")
    sets = b.build_class_sets(
        locations=[(-36.76, 144.28)], birds_store=set(), frogs_store=set(),
        birdnet_labels_path=birds_lbl, vicfrognet_labels=frog_lbls, canids_path=canids,
        get_json=_fake_ala({"Mammalia": ["Phascolarctos cinereus"]}))
    out = b.classify({"Phascolarctos cinereus", "Corvus mellori", "Crinia signifera"}, sets)
    assert out == {"Phascolarctos cinereus": "mammal", "Corvus mellori": "bird",
                   "Crinia signifera": "frog"}


# ============================ CSV writing ======================================

def test_write_csv_is_sorted_with_header(tmp_path):
    p = tmp_path / "species_class.csv"
    b.write_csv(p, {"Corvus mellori": "bird", "Anas superciliosa": "bird",
                    "Crinia signifera": "frog"})
    lines = p.read_text().splitlines()
    assert lines[0] == "scientific_name,class"
    assert lines[1:] == ["Anas superciliosa,bird", "Corvus mellori,bird",
                         "Crinia signifera,frog"]
