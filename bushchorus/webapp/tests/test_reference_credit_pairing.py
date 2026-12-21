"""Tests that reference credits pair with their clips by the sidecar's `file` column.

The species page and the popup render credits by position against the served files.
"""
from __future__ import annotations

import references
from webapp import app as A

ND = "https://creativecommons.org/licenses/by-nc-nd/4.0/"
SA = "https://creativecommons.org/licenses/by-nc-sa/4.0/"

SPECIES = "Pachycephala rufiventris"
STEM = "_REFERENCE_Pachycephala_rufiventris_"

# in the sidecar's _N suffix order, which differs from the served (filename) order.
# The licences alternate, so a credit on the wrong clip has the wrong nd flag.
ROWS = [
    (f"{STEM}XC1066809_1.mp3", "Recordist A", "XC1066809", ND),
    (f"{STEM}XC829785_2.mp3", "Recordist B", "XC829785", SA),
    (f"{STEM}XC593350_3.mp3", "Recordist C", "XC593350", ND),
    (f"{STEM}XC605803_4.mp3", "Recordist D", "XC605803", SA),
    (f"{STEM}XC233820_5.mp3", "Recordist E", "XC233820", ND),
    (f"{STEM}XC988030_6.mp3", "Recordist F", "XC988030", SA),
]


def _folder(tmp_path, monkeypatch, rows, files):
    """A species folder holding `files` on disk and `rows` in the credits sidecar."""
    d = tmp_path / "Pachycephala_rufiventris"
    d.mkdir(parents=True)
    for f in files:
        (d / f).write_bytes(b"ID3")
    references.write_clip_credits(d, rows)
    monkeypatch.setattr(A, "_species_clip_dir", lambda profile, sci: d)
    monkeypatch.setattr(A.db, "synonyms_of", lambda s: [s])
    return d


def _row(file, who, xc, lic):
    return {"file": file, "attribution": f"{who} (Xeno-canto {xc}), {lic}",
            "license": lic, "record": f"https://xeno-canto.org/{xc[2:]}",
            "source": "XC"}


def _all(tmp_path, monkeypatch, order=None):
    rows = [_row(*r) for r in (order or ROWS)]
    return _folder(tmp_path, monkeypatch, rows, [r[0] for r in ROWS])


def test_each_position_carries_its_own_recordist_and_licence(tmp_path, monkeypatch):
    """The credit at position i belongs to the file served at position i."""
    _all(tmp_path, monkeypatch)
    files = A._reference_files("birds", SPECIES)
    credits = A._reference_clip_credits("birds", SPECIES)
    assert len(credits) == len(files)
    by_file = {f: (who, xc, lic) for f, who, xc, lic in ROWS}
    for served, credit in zip(files, credits, strict=True):
        who, xc, lic = by_file[served.name]
        assert who in credit["display"], f"{served.name} shows the wrong recordist"
        assert xc in credit["display"], f"{served.name} shows the wrong XC number"
        assert credit["nd"] is (lic == ND), f"{served.name} shows the wrong licence"


def test_positions_1_and_4_keep_their_own_credit(tmp_path, monkeypatch):
    """The clips at served positions 1 and 4 keep their own recordist and nd flag."""
    _all(tmp_path, monkeypatch)
    credits = A._reference_clip_credits("birds", SPECIES)
    assert "Recordist E" in credits[1]["display"] and credits[1]["nd"] is True
    assert "Recordist B" in credits[4]["display"] and credits[4]["nd"] is False


def test_pairing_survives_a_reordered_sidecar(tmp_path, monkeypatch):
    _all(tmp_path, monkeypatch, order=list(reversed(ROWS)))
    files = A._reference_files("birds", SPECIES)
    credits = A._reference_clip_credits("birds", SPECIES)
    assert [c["file"] for c in credits] == [f.name for f in files]
    assert "Recordist E" in credits[1]["display"]


def test_clip_without_a_credit_row_says_so_and_borrows_nothing(tmp_path, monkeypatch):
    rows = [_row(*r) for r in ROWS if r[0] != f"{STEM}XC233820_5.mp3"]
    _folder(tmp_path, monkeypatch, rows, [r[0] for r in ROWS])
    files = A._reference_files("birds", SPECIES)
    credits = A._reference_clip_credits("birds", SPECIES)
    assert len(credits) == len(files)
    assert [c["file"] for c in credits] == [f.name for f in files]
    gap = credits[1]
    assert gap["display"] == "credit unavailable"
    assert gap["licence"] == "" and gap["nd"] is False and gap["record"] == ""
    # and the clips around it keep their own credits
    assert "Recordist A" in credits[0]["display"]
    assert "Recordist C" in credits[2]["display"]


def _orphan_folder(tmp_path, monkeypatch):
    """A reference folder whose sidecar has a row for an absent file.
    write_clip_credits() drops such rows, so the sidecar is written with csv."""
    import csv as _csv
    served = [r[0] for r in ROWS if r[0] != f"{STEM}XC233820_5.mp3"]
    d = tmp_path / "Pachycephala_rufiventris"
    d.mkdir(parents=True)
    for f in served:
        (d / f).write_bytes(b"ID3")
    rows = [_row(*r) for r in ROWS]
    with (d / "_REFERENCE_credits.csv").open("w", newline="") as fh:
        w = _csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    monkeypatch.setattr(A, "_species_clip_dir", lambda profile, sci: d)
    monkeypatch.setattr(A.db, "synonyms_of", lambda s: [s])
    return d, served


def test_credit_row_for_a_missing_file_is_dropped_not_shown(tmp_path, monkeypatch):
    _orphan_folder(tmp_path, monkeypatch)
    files = A._reference_files("birds", SPECIES)
    credits = A._reference_clip_credits("birds", SPECIES)
    assert len(credits) == len(files) == 5
    assert [c["file"] for c in credits] == [f.name for f in files]
    assert not any("Recordist E" in c["display"] for c in credits)
    # the clips after the dropped row keep their own credits
    assert "Recordist C" in credits[1]["display"]
    assert "Recordist B" in credits[3]["display"]


def test_orphan_credit_row_is_logged(tmp_path, monkeypatch, caplog):
    """A credit row for an absent file logs a warning naming the file."""
    _orphan_folder(tmp_path, monkeypatch)
    with caplog.at_level("WARNING", logger=A.log.name):
        A._reference_clip_credits("birds", SPECIES)
    assert any("XC233820_5.mp3" in r.getMessage() for r in caplog.records)


def test_popup_credits_are_paired_by_file_too(client, tmp_path, monkeypatch):
    """/api/reference/info feeds the same positional render in app.js."""
    _all(tmp_path, monkeypatch)
    monkeypatch.setattr(A.db, "scientific_for", lambda p, c: SPECIES)
    j = client.get("/api/reference/info",
                   params={"profile": "birds", "common_name": "Rufous Whistler"}).json()
    assert j["count"] == len(ROWS)
    assert [c["file"] for c in j["credits"]] == sorted(r[0] for r in ROWS)
    assert "Recordist E" in j["credits"][1]["display"]
