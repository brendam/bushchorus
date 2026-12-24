"""Tests for the ALA status lookup in step10_conservation_status."""
from __future__ import annotations

import sqlite3
import sys

import pytest

import step10_conservation_status as c


def _fake_get_json(common):
    def get_json(url, retries=3):
        if url.startswith(c.NAME_MATCH):
            return {"success": True, "matchType": "exactMatch", "rank": "species",
                    "taxonConceptID": "urn:lsid:x", "vernacularName": common}
        return {"conservationStatuses": {"VIC": {"status": "vulnerable"}}}
    return get_json


def test_ala_status_returns_common_name(monkeypatch):
    monkeypatch.setattr(c, "get_json", _fake_get_json("Koala"))
    monkeypatch.setattr(c.config, "ALA_REGION", "VIC")
    st = c.ala_status("Phascolarctos cinereus")
    assert st is not None and st["common"] == "Koala"
    assert st["region_status"] == "vulnerable"


def test_ala_status_reads_no_regional_list_without_a_region(monkeypatch):
    monkeypatch.setattr(c, "get_json", _fake_get_json("Koala"))
    monkeypatch.setattr(c.config, "ALA_REGION", "")
    st = c.ala_status("Phascolarctos cinereus")
    assert st is not None and st["region_status"] == ""


@pytest.mark.parametrize("answer", [
    {"success": True, "matchType": "higherMatch", "rank": "genus",
     "scientificName": "Psitteuteles", "taxonConceptID": "urn:lsid:genus"},
    {"success": False, "issues": ["noMatch"]},
])
def test_a_name_ala_has_no_species_for_is_none(monkeypatch, answer):
    def get_json(url, retries=3):
        assert url.startswith(c.NAME_MATCH), "read the statuses of another taxon"
        return answer
    monkeypatch.setattr(c, "get_json", get_json)
    assert c.ala_status("Psitteuteles porphyrocephalus") is None


def test_an_unmatched_species_leaves_the_table_and_a_failed_fetch_keeps_its_row(
        monkeypatch, tmp_path):
    db = tmp_path / "d.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE detections (scientific_name TEXT, common_name TEXT)")
    con.executemany("INSERT INTO detections VALUES (?, ?)",
                    [("Aus unmatched", "Unmatched"), ("Bus failed", "Failed")])
    con.commit()
    con.close()
    out = tmp_path / "conservation_status.csv"
    out.write_text("common_name,scientific_name,epbc,region,region_status,source_url\n"
                   "Unmatched,Aus unmatched,,VIC,,u\nFailed,Bus failed,,VIC,Listed,u\n")

    def ala_status(name):
        if name == "Bus failed":
            raise OSError("down")

    monkeypatch.setattr(c, "ala_status", ala_status)
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    monkeypatch.setattr(c.config, "ALA_REGION", "VIC")
    monkeypatch.setattr(c.config, "db_path", lambda profile: db)
    monkeypatch.setattr(c.config, "reports_dir", lambda profile: tmp_path)
    monkeypatch.setattr(c.config, "species_common_path", lambda: tmp_path / "common.csv")
    monkeypatch.setattr(sys, "argv", ["step10_conservation_status.py", "--refresh"])
    c.main()
    assert list(c.read_status_cache(out)) == ["Bus failed"]


def test_a_name_ala_does_not_know_is_looked_up_under_the_species_other_names(
        monkeypatch, tmp_path):
    db = tmp_path / "d.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE detections (scientific_name TEXT, common_name TEXT)")
    con.executemany("INSERT INTO detections VALUES (?, ?)",
                    [("Chalcites basalis", "Aliased"), ("Chrysococcyx basalis", "Synonym")])
    con.commit()
    con.close()
    for name, row in (("aliases", "Chalcites basalis,Chrysococcyx basalis"),
                      ("synonyms", "Chrysococcyx basalis,Chalcites basalis,taxonomy,,")):
        (tmp_path / f"{name}.csv").write_text(f"name,other\n{row}\n")

    def ala_status(name):
        if name == "Chalcites basalis":
            return {"epbc": "", "region_status": "Listed", "common": "", "source_url": "u"}

    monkeypatch.setattr(c, "ala_status", ala_status)
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    monkeypatch.setattr(c.config, "ALA_REGION", "VIC")
    monkeypatch.setattr(c.config, "db_path", lambda profile: db)
    monkeypatch.setattr(c.config, "reports_dir", lambda profile: tmp_path)
    monkeypatch.setattr(c.config, "species_common_path", lambda: tmp_path / "common.csv")
    monkeypatch.setattr(c.config, "name_aliases_path", lambda: tmp_path / "aliases.csv")
    monkeypatch.setattr(c.config, "synonyms_path", lambda: tmp_path / "synonyms.csv")
    monkeypatch.setattr(sys, "argv", ["step10_conservation_status.py"])
    c.main()
    cache = c.read_status_cache(tmp_path / "conservation_status.csv")
    assert {k: r["region_status"] for k, r in cache.items()} == \
        {"Chalcites basalis": "Listed", "Chrysococcyx basalis": "Listed"}
