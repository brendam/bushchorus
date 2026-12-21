"""Tests for the reference-clip helpers in references.py."""
from __future__ import annotations

import csv

import references

ND = "https://creativecommons.org/licenses/by-nc-nd/4.0/"
SA = "https://creativecommons.org/licenses/by-nc-sa/4.0/"


def test_reference_audio_is_an_audio_allowlist(tmp_path):
    """A `.part` download and the `_REFERENCE_` sidecars are not reference clips."""
    (tmp_path / "_REFERENCE_a_1.mp3").write_bytes(b"ID3")
    (tmp_path / "_REFERENCE_b_2.mp3.part").write_bytes(b"ID3")
    (tmp_path / "_REFERENCE_source.txt").write_text("x")
    (tmp_path / "_REFERENCE_credits.csv").write_text("x")
    assert [p.name for p in references.reference_audio(tmp_path)] == ["_REFERENCE_a_1.mp3"]


def test_clip_credits_are_written_only_for_clips_that_exist(tmp_path):
    """The credits keep only the rows whose clip reference_audio() finds, in row order."""
    (tmp_path / "_REFERENCE_a_1.mp3").write_bytes(b"ID3")
    (tmp_path / "_REFERENCE_c_3.mp3").write_bytes(b"ID3")
    (tmp_path / "_REFERENCE_b_2.mp3.part").write_bytes(b"ID3")     # never completed
    rows = [{"file": "_REFERENCE_a_1.mp3", "attribution": "A", "license": "",
             "record": "https://xeno-canto.org/1", "source": "XC"},
            {"file": "_REFERENCE_b_2.mp3", "attribution": "B", "license": "",
             "record": "https://xeno-canto.org/2", "source": "XC"},
            {"file": "_REFERENCE_c_3.mp3", "attribution": "C", "license": "",
             "record": "https://xeno-canto.org/3", "source": "XC"}]
    kept = references.write_clip_credits(tmp_path, rows)
    assert kept == 2
    got = list(csv.DictReader((tmp_path / "_REFERENCE_credits.csv").open()))
    assert [r["file"] for r in got] == ["_REFERENCE_a_1.mp3", "_REFERENCE_c_3.mp3"]
    assert [r["attribution"] for r in got] == ["A", "C"]


def test_no_derivatives_licences_are_recognised():
    """is_no_derivatives() takes a CC URL, a licence code or a licence name. The word "and"
    in a licence name is not read as ND."""
    nd = [ND,
          "https://creativecommons.org/licenses/by-nd/3.0/",
          "//creativecommons.org/licenses/by-nc-nd/4.0/",
          "CC BY-NC-ND 4.0",
          "Attribution-NoDerivatives 4.0 International"]
    ok = [SA,
          "https://creativecommons.org/licenses/by-sa/4.0/",
          "https://creativecommons.org/licenses/by/4.0/",
          "https://creativecommons.org/licenses/by-nc/4.0/",
          "https://creativecommons.org/publicdomain/zero/1.0/",
          "Attribution and ShareAlike", ""]
    assert [lic for lic in nd if not references.is_no_derivatives(lic)] == []
    assert [lic for lic in ok if references.is_no_derivatives(lic)] == []
