"""Tests for the reference-recording verdicts."""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

import reference_audition
import reference_verdicts
import references
import step06_reference_calls as fetch
import xc_api

SA = "https://creativecommons.org/licenses/by-nc-sa/4.0/"


def cand(cid, *, typ="call", rec="Someone", q="A", length_s=10):
    return {"id": str(cid), "source": "XC", "audio_url": f"https://x/{cid}.mp3",
            "license": SA, "q": q, "type": typ, "recordist": rec, "length_s": length_s,
            "also": [], "playback": "no", "in_country": True}


def write_verdicts(path: Path, rows: list[dict]) -> Path:
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=reference_verdicts.REJECT_FIELDS,
                           extrasaction="ignore",
                           restval="")
        w.writeheader()
        w.writerows(rows)
    return path


def verdict(sci, cid, v, **extra):
    row = {"scientific_name": sci, "source": "XC", "id": str(cid), "verdict": v,
           "reviewer": "Reviewer A", "date": "2026-08-17", "reason": "test"}
    row.update(extra)
    return row


def stub_xc(monkeypatch, cands):
    """Stub xeno_canto_v3_reference to return *cands*. The dummy XENO_CANTO_API_KEY puts
    find_references on its v3 path."""
    monkeypatch.setattr(fetch.config, "XENO_CANTO_API_KEY", "k")
    monkeypatch.setattr(xc_api, "xeno_canto_v3_reference", lambda scientific_name, key: list(cands))


# =============================================================== loading the two verdicts

def test_keep_rows_load_as_pins_keyed_by_species(tmp_path):
    """A reject applies to every species. A keep pins its clip for its own species only."""
    p = write_verdicts(tmp_path / "v.csv", [
        verdict("Petroica phoenicea", 366977, "keep"),
        verdict("Petroica phoenicea", 384141, "keep"),
        verdict("Acanthagenys rufogularis", 328678, "keep"),
        verdict("Corvus coronoides", 696210, "reject"),
    ])
    pins = reference_verdicts.pins_from(reference_verdicts.load_verdicts(p))
    assert pins["Petroica phoenicea"] == [("XC", "366977"), ("XC", "384141")]
    assert pins["Acanthagenys rufogularis"] == [("XC", "328678")]
    assert "Corvus coronoides" not in pins, "a reject is not a pin"


def test_load_verdicts_of_a_missing_file_is_empty(tmp_path):
    assert reference_verdicts.load_verdicts(tmp_path / "absent.csv") == []
    assert reference_verdicts.pins_from([]) == {}


def test_a_reject_outranks_a_keep_for_the_same_recording(tmp_path):
    p = write_verdicts(tmp_path / "v.csv", [
        verdict("Petroica phoenicea", 744191, "keep"),
        verdict("Petroica phoenicea", 744191, "reject"),
    ])
    rows = reference_verdicts.load_verdicts(p)
    assert ("XC", "744191") in reference_verdicts.rejects_from(rows)
    assert ("XC", "744191") not in \
        reference_verdicts.pins_from(rows).get("Petroica phoenicea", [])


# ===================================================================== pins in the fetch

def test_a_pinned_clip_is_kept_even_though_the_ranking_would_drop_it(monkeypatch):
    stub_xc(monkeypatch, [cand(1, rec="A"), cand(2, rec="B"), cand(328678, rec="C")])
    out = fetch.find_references("Genus species", top_n=2, pins=[("XC", "328678")])
    assert "328678" in [c["id"] for c in out]


def test_a_pinned_clip_comes_first(monkeypatch):
    stub_xc(monkeypatch, [cand(1, rec="A"), cand(2, rec="B"), cand(3, rec="C")])
    out = fetch.find_references("Genus species", top_n=2, pins=[("XC", "3")])
    assert [c["id"] for c in out][0] == "3"


def test_more_pins_than_slots_keeps_the_first_pins_in_pin_order_and_warns(monkeypatch, capsys):
    stub_xc(monkeypatch, [cand(1), cand(2), cand(3)])
    out = fetch.find_references("Genus species", top_n=2,
                                pins=[("XC", "3"), ("XC", "1"), ("XC", "2")])
    assert [c["id"] for c in out] == ["3", "1"]
    assert "3 pins for 2 slot(s)" in capsys.readouterr().out


def test_remaining_slots_are_filled_by_the_diverse_ranking(monkeypatch):
    """One pin of three slots leaves two to the normal selection."""
    stub_xc(monkeypatch, [cand(1, rec="A"), cand(2, rec="B"), cand(3, rec="C")])
    out = [c["id"] for c in fetch.find_references("Genus species", top_n=3,
                                                  pins=[("XC", "3")])]
    assert out[0] == "3"
    assert set(out) == {"1", "2", "3"}


def test_the_fill_does_not_repeat_a_pinned_recordist(monkeypatch):
    """The fill counts each pin's recordist as already used."""
    stub_xc(monkeypatch, [cand(1, rec="Recordist A", typ="call"),
                          cand(2, rec="Recordist A", typ="call"),
                          cand(3, rec="Recordist B", typ="call")])
    out = [c["id"] for c in fetch.find_references("Genus species", top_n=2,
                                                  pins=[("XC", "1")])]
    assert out == ["1", "3"]


def test_a_pin_the_source_no_longer_offers_warns(monkeypatch, capsys):
    stub_xc(monkeypatch, [cand(1), cand(2)])
    out = fetch.find_references("Genus species", top_n=2, pins=[("XC", "999999")])
    assert len(out) == 2, "the fetch still proceeds"
    assert "999999" in capsys.readouterr().out


def test_a_rejected_clip_is_still_dropped_when_pins_are_in_play(monkeypatch):
    stub_xc(monkeypatch, [cand(1), cand(2), cand(3)])
    out = [c["id"] for c in fetch.find_references(
        "Genus species", top_n=3, rejects={("XC", "2")}, pins=[("XC", "3")])]
    assert "2" not in out


# ------------------------------------------------------------- pins survive the audition

def test_choose_audited_keeps_a_pin_the_detector_did_not_hear():
    cands = [cand("quiet"), cand("loud1"), cand("loud2")]
    scores = {"quiet": 0.01, "loud1": 0.99, "loud2": 0.98}
    picked = reference_audition.choose_audited(cands, scores, want=2,
                                               pins=[("XC", "quiet")])
    assert "quiet" in [c["id"] for c in picked]


def test_choose_audited_without_pins_takes_the_heard_candidate():
    cands = [cand("quiet"), cand("loud1")]
    picked = reference_audition.choose_audited(cands, {"quiet": 0.01, "loud1": 0.99}, want=1)
    assert [c["id"] for c in picked] == ["loud1"]


# ======================================================================= provenance

def _folder(tmp_path, sci, files: dict[str, dict]) -> Path:
    """A species folder with clips on disk and a credit sidecar describing them."""
    folder = tmp_path / references.safe(sci)
    folder.mkdir(parents=True)
    rows = []
    for name, extra in files.items():
        (folder / name).write_bytes(b"\0")
        row = {"file": name, "attribution": "R (Xeno-canto XC1), CC", "license": SA,
               "record": "", "source": "XC"}
        row.update(extra)
        rows.append(row)
    references.write_clip_credits(folder, rows)
    return folder


def test_the_verdict_fields_include_the_provenance_fields():
    """REJECT_FIELDS records the clip each verdict was given on (PROVENANCE_FIELDS)."""
    for col in ("clip_file", "source_length_s"):
        assert col in reference_verdicts.REJECT_FIELDS


def test_the_verdict_table_has_exactly_the_recorded_columns():
    """The site's reference_rejects.csv header is REJECT_FIELDS, in order."""
    import config
    path = config.reference_rejects_path()
    if not path.exists():
        pytest.skip("no reference_rejects.csv")
    with path.open(newline="") as fh:
        header = next(csv.reader(fh))
    assert header == reference_verdicts.REJECT_FIELDS


def test_provenance_is_read_from_the_credit_sidecar(tmp_path):
    """clip_file comes from the credits row's `file` column."""
    _folder(tmp_path, "Acanthagenys rufogularis",
            {"_REFERENCE_Acanthagenys_rufogularis_XC328678_1.mp3":
             {"source_length_s": "85.0"}})
    got = reference_verdicts.provenance_for(tmp_path, "Acanthagenys rufogularis",
                                            "XC", "328678")
    assert got["clip_file"] == "_REFERENCE_Acanthagenys_rufogularis_XC328678_1.mp3"
    assert got["source_length_s"] == "85.0"


def test_provenance_of_an_absent_clip_is_blank(tmp_path):
    got = reference_verdicts.provenance_for(tmp_path, "Genus species", "XC", "1")
    assert got == {"clip_file": "", "source_length_s": ""}


def test_unchanged_audio_checks_ok(tmp_path):
    _folder(tmp_path, "Genus species",
            {"_REFERENCE_Genus_species_XC1_1.mp3": {"source_length_s": "60.0"}})
    rows = [verdict("Genus species", 1, "keep",
                    clip_file="_REFERENCE_Genus_species_XC1_1.mp3",
                    source_length_s="60.0")]
    assert [r["status"] for r in reference_verdicts.check_provenance(rows, tmp_path)] == ["ok"]


def test_a_changed_source_length_is_a_mismatch(tmp_path):
    _folder(tmp_path, "Genus species",
            {"_REFERENCE_Genus_species_XC1_1.mp3": {"source_length_s": "60.0"}})
    rows = [verdict("Genus species", 1, "keep",
                    clip_file="_REFERENCE_Genus_species_XC1_1.mp3",
                    source_length_s="85.0")]
    got = reference_verdicts.check_provenance(rows, tmp_path)
    assert got[0]["status"] == "mismatch"
    assert "source_length_s" in got[0]["message"]


def test_a_recorded_length_against_a_blank_one_is_a_mismatch(tmp_path):
    """A recorded source_length_s against a blank one on the clip is a mismatch."""
    _folder(tmp_path, "Genus species",
            {"_REFERENCE_Genus_species_XC1_1.mp3": {"source_length_s": ""}})
    rows = [verdict("Genus species", 1, "keep",
                    clip_file="_REFERENCE_Genus_species_XC1_1.mp3",
                    source_length_s="85.0")]
    assert reference_verdicts.check_provenance(rows, tmp_path)[0]["status"] == "mismatch"


def test_blank_provenance_is_unknown(tmp_path):
    _folder(tmp_path, "Genus species",
            {"_REFERENCE_Genus_species_XC1_1.mp3": {"source_length_s": "60.0"}})
    rows = [verdict("Genus species", 1, "keep")]        # no provenance columns at all
    got = reference_verdicts.check_provenance(rows, tmp_path)
    assert got[0]["status"] == "unknown"


def test_a_clip_no_longer_on_disk_is_missing(tmp_path):
    (tmp_path / "Genus_species").mkdir()
    rows = [verdict("Genus species", 1, "keep",
                    clip_file="_REFERENCE_Genus_species_XC1_1.mp3",
                    source_length_s="60.0")]
    assert reference_verdicts.check_provenance(rows, tmp_path)[0]["status"] == "missing"


def test_lengths_compare_numerically_not_as_strings(tmp_path):
    _folder(tmp_path, "Genus species",
            {"_REFERENCE_Genus_species_XC1_1.mp3": {"source_length_s": "60"}})
    rows = [verdict("Genus species", 1, "keep",
                    clip_file="_REFERENCE_Genus_species_XC1_1.mp3",
                    source_length_s="60.0")]
    assert [r["status"] for r in reference_verdicts.check_provenance(rows, tmp_path)] == ["ok"]


def test_provenance_searches_every_clip_tree_given(tmp_path):
    """A list of clip trees is searched in order until one has the recording's credits row."""
    birds, perch = tmp_path / "birds", tmp_path / "perch"
    (perch / "Genus_species").mkdir(parents=True)          # first tree: species folder, no clip
    _folder(birds, "Genus species",
            {"_REFERENCE_Genus_species_XC1_1.mp3": {"source_length_s": "60.0"}})
    rows = [verdict("Genus species", 1, "keep",
                    clip_file="_REFERENCE_Genus_species_XC1_1.mp3",
                    source_length_s="60.0")]
    assert [r["status"] for r in
            reference_verdicts.check_provenance(rows, [perch, birds])] == ["ok"]
    assert reference_verdicts.provenance_for(
        [perch, birds], "Genus species", "XC", "1")["source_length_s"] == "60.0"
    assert [r["status"] for r in
            reference_verdicts.check_provenance(rows, perch)] == ["missing"]


def test_a_mismatched_keep_does_not_pin_when_checked(tmp_path):
    """pins_from with *checked* drops a keep whose provenance is a mismatch."""
    _folder(tmp_path, "Genus species",
            {"_REFERENCE_Genus_species_XC1_1.mp3": {"source_length_s": ""}})
    rows = [verdict("Genus species", 1, "keep",
                    clip_file="_REFERENCE_Genus_species_XC1_1.mp3",
                    source_length_s="85.0")]
    checked = reference_verdicts.check_provenance(rows, tmp_path)
    assert reference_verdicts.pins_from(rows, checked=checked) == {}, \
        "a mismatched keep must not pin"
    assert reference_verdicts.pins_from(rows) == {"Genus species": [("XC", "1")]}, \
        "unchecked is unchanged"


def test_a_keep_whose_clip_is_missing_does_not_pin_when_checked(tmp_path):
    (tmp_path / "Genus_species").mkdir()
    rows = [verdict("Genus species", 1, "keep",
                    clip_file="_REFERENCE_Genus_species_XC1_1.mp3",
                    source_length_s="60.0")]
    checked = reference_verdicts.check_provenance(rows, tmp_path)
    assert [r["status"] for r in checked] == ["missing"]
    assert reference_verdicts.pins_from(rows, checked=checked) == {}


def test_a_keep_with_unknown_provenance_still_pins_when_checked(tmp_path):
    _folder(tmp_path, "Genus species",
            {"_REFERENCE_Genus_species_XC1_1.mp3": {"source_length_s": "60.0"}})
    rows = [verdict("Genus species", 1, "keep")]
    checked = reference_verdicts.check_provenance(rows, tmp_path)
    assert [r["status"] for r in checked] == ["unknown"]
    assert reference_verdicts.pins_from(rows, checked=checked) == {
        "Genus species": [("XC", "1")]}


def test_a_non_numeric_length_compares_ignoring_case(tmp_path):
    _folder(tmp_path, "Genus species",
            {"_REFERENCE_Genus_species_XC1_1.mp3": {"source_length_s": "N/A"}})
    clip = "_REFERENCE_Genus_species_XC1_1.mp3"
    same = [verdict("Genus species", 1, "keep", clip_file=clip, source_length_s="n/a")]
    other = [verdict("Genus species", 1, "keep", clip_file=clip, source_length_s="60.0")]
    assert [r["status"] for r in reference_verdicts.check_provenance(same, tmp_path)] == ["ok"]
    assert [r["status"] for r in
            reference_verdicts.check_provenance(other, tmp_path)] == ["mismatch"]
