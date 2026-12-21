"""Tests for the ND and trimmed flags and the separate licence field on reference credits."""
from __future__ import annotations

import references
from webapp import app as A

ND = "https://creativecommons.org/licenses/by-nc-nd/4.0/"
SA = "https://creativecommons.org/licenses/by-nc-sa/4.0/"


def _folder(tmp_path, monkeypatch, rows, files):
    d = tmp_path / "Menura_novaehollandiae"
    d.mkdir(parents=True)
    for f in files:
        (d / f).write_bytes(b"ID3")
    references.write_clip_credits(d, rows)
    monkeypatch.setattr(A, "_species_clip_dir", lambda profile, sci: d)
    monkeypatch.setattr(A.db, "synonyms_of", lambda s: [s])
    return d


def test_no_derivatives_is_flagged_and_others_are_not(tmp_path, monkeypatch):
    files = ["_REFERENCE_a_1.mp3", "_REFERENCE_b_2.mp3"]
    _folder(tmp_path, monkeypatch, [
        {"file": files[0], "attribution": f"Recordist A (Xeno-canto XC1), {ND}",
         "license": ND, "record": "https://xeno-canto.org/1", "source": "XC"},
        {"file": files[1], "attribution": f"Recordist B (Xeno-canto XC2), {SA}",
         "license": SA, "record": "https://xeno-canto.org/2", "source": "XC"},
    ], files)
    got = A._reference_clip_credits("birds", "Menura novaehollandiae")
    assert [c["nd"] for c in got] == [True, False]


def test_licence_is_separated_from_the_attribution_so_it_can_be_styled(tmp_path,
                                                                       monkeypatch):
    """The short licence name is in `licence` and is removed from `display`."""
    files = ["_REFERENCE_a_1.mp3"]
    _folder(tmp_path, monkeypatch, [
        {"file": files[0], "attribution": f"Recordist A (Xeno-canto XC1), {ND}",
         "license": ND, "record": "https://xeno-canto.org/1", "source": "XC"},
    ], files)
    c = A._reference_clip_credits("birds", "Menura novaehollandiae")[0]
    assert c["licence"] == "CC BY-NC-ND 4.0"
    assert "Recordist A" in c["display"]
    assert "CC BY-NC-ND" not in c["display"], "licence must not be duplicated in display"
    assert not c["display"].rstrip().endswith(","), "no dangling separator once split out"


def test_trimmed_flag_comes_from_the_sidecar(tmp_path, monkeypatch):
    """The trim rewrites the file in place, so only the sidecar records it."""
    files = ["_REFERENCE_a_1.mp3", "_REFERENCE_b_2.mp3"]
    _folder(tmp_path, monkeypatch, [
        {"file": files[0], "attribution": "A", "license": SA, "record": "", "source": "XC",
         "trimmed": "yes", "source_length_s": "47.20"},
        {"file": files[1], "attribution": "B", "license": SA, "record": "", "source": "XC"},
    ], files)
    got = A._reference_clip_credits("birds", "Menura novaehollandiae")
    assert [c["trimmed"] for c in got] == [True, False]
    assert got[0]["source_length_s"] == "47.20"


def test_credit_sidecar_round_trips_the_trim_columns(tmp_path):
    (tmp_path / "_REFERENCE_a_1.mp3").write_bytes(b"ID3")
    references.write_clip_credits(tmp_path, [
        {"file": "_REFERENCE_a_1.mp3", "attribution": "A", "license": SA,
         "record": "", "source": "XC", "trimmed": "yes", "trim_start_s": "12.40",
         "source_length_s": "47.20"}])
    import csv
    row = next(csv.DictReader((tmp_path / "_REFERENCE_credits.csv").open()))
    assert row["trimmed"] == "yes"
    assert row["trim_start_s"] == "12.40"
    assert row["source_length_s"] == "47.20"


def test_missing_trim_columns_are_not_an_error(tmp_path, monkeypatch):
    """A sidecar without the trim columns reads as not trimmed."""
    files = ["_REFERENCE_a_1.mp3"]
    d = tmp_path / "Menura_novaehollandiae"
    d.mkdir(parents=True)
    (d / files[0]).write_bytes(b"ID3")
    (d / "_REFERENCE_credits.csv").write_text(
        "file,attribution,license,record,source\n"
        f"{files[0]},A,{SA},,XC\n")
    monkeypatch.setattr(A, "_species_clip_dir", lambda profile, sci: d)
    monkeypatch.setattr(A.db, "synonyms_of", lambda s: [s])
    c = A._reference_clip_credits("birds", "Menura novaehollandiae")[0]
    assert c["trimmed"] is False
    assert c["nd"] is False
