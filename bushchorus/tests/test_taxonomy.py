"""Tests for the name-alias and common-name helpers."""
from __future__ import annotations

import taxonomy as t

# ============================ name aliases =====================================

def test_load_aliases_skips_header_and_comments(tmp_path):
    p = tmp_path / "name_aliases.csv"
    p.write_text("perch_name,search_name\n# split genera\n"
                 "Tachyspiza fasciata,Accipiter fasciatus\n"
                 "Cacatua leadbeateri,Lophochroa leadbeateri\n"
                 "Bad row no second col\n")
    got = t.load_aliases(p)
    assert got == {"Tachyspiza fasciata": "Accipiter fasciatus",
                   "Cacatua leadbeateri": "Lophochroa leadbeateri"}


def test_load_aliases_missing_file_is_empty(tmp_path):
    assert t.load_aliases(tmp_path / "nope.csv") == {}


def test_resolve_search_name_uses_alias_else_passthrough():
    aliases = {"Tachyspiza fasciata": "Accipiter fasciatus"}
    assert t.resolve_search_name("Tachyspiza fasciata", aliases) == "Accipiter fasciatus"
    assert t.resolve_search_name("Corvus mellori", aliases) == "Corvus mellori"


# ============================ common-name lookup helpers =======================

def test_needs_common():
    assert t.needs_common("", "Phascolarctos cinereus") is True
    assert t.needs_common(None, "Phascolarctos cinereus") is True
    assert t.needs_common("Phascolarctos cinereus", "Phascolarctos cinereus") is True
    assert t.needs_common("Koala", "Phascolarctos cinereus") is False


def test_display_name_takes_the_override_then_the_store_name_then_the_lookup():
    overrides = {"Colluricincla harmonica": "Grey Shrike-thrush"}
    lookup = {"Vulpes vulpes": "Red Fox", "Corvus mellori": "Looked-up Raven"}
    assert t.display_name("Colluricincla harmonica", "Gray Shrikethrush",
                          overrides, lookup) == "Grey Shrike-thrush"
    assert t.display_name("Corvus mellori", "Little Raven", overrides, lookup) == "Little Raven"
    assert t.display_name("Vulpes vulpes", "Vulpes vulpes", overrides, lookup) == "Red Fox"
    assert t.display_name("Vulpes vulpes", None, overrides, lookup) == "Red Fox"
    assert t.display_name("Litoria peronii", "Litoria peronii",
                          overrides, lookup) == "Litoria peronii"


def test_display_name_agrees_with_the_review_app(monkeypatch):
    from webapp import db
    overrides = {"Colluricincla harmonica": "Grey Shrike-thrush"}
    lookup = {"Vulpes vulpes": "Red Fox", "Corvus mellori": "Looked-up Raven"}
    monkeypatch.setattr(db, "_species_common_overrides", lambda: overrides)
    monkeypatch.setattr(db, "_species_common", lambda: {**lookup, **overrides})
    for sci, common in [("Colluricincla harmonica", "Gray Shrikethrush"),
                        ("Corvus mellori", "Little Raven"), ("Vulpes vulpes", "Vulpes vulpes"),
                        ("Vulpes vulpes", None), ("Vulpes vulpes", ""),
                        ("Litoria peronii", "Litoria peronii")]:
        assert t.display_name(sci, common, overrides, lookup) == \
            db.display_name_for(sci, common)


def test_merge_lookup_updates_win_empties_ignored():
    out = t.merge_common_lookup({"A": "x", "B": "y"}, {"B": "Y2", "C": "z", "D": ""})
    assert out == {"A": "x", "B": "Y2", "C": "z"}


def test_read_write_round_trip_sorted_with_header(tmp_path):
    p = tmp_path / "species_common.csv"
    t.write_common_lookup(p, {"Vulpes vulpes": "Red Fox", "Bos taurus": "Cattle"})
    assert p.read_text().splitlines()[0] == "scientific_name,common_name"
    assert p.read_text().splitlines()[1:] == ["Bos taurus,Cattle", "Vulpes vulpes,Red Fox"]
    assert t.read_common_lookup(p) == {"Vulpes vulpes": "Red Fox", "Bos taurus": "Cattle"}


def test_read_lookup_skips_comments(tmp_path):
    p = tmp_path / "species_common.csv"
    p.write_text("scientific_name,common_name\n# note\nPhascolarctos cinereus,Koala\n")
    assert t.read_common_lookup(p) == {"Phascolarctos cinereus": "Koala"}


def test_read_lookup_missing_file_is_empty(tmp_path):
    assert t.read_common_lookup(tmp_path / "nope.csv") == {}


def test_read_lookup_strips_cells_and_drops_an_empty_common_name(tmp_path):
    """A row with no common name is not a lookup hit, so the species is looked up again."""
    p = tmp_path / "species_common.csv"
    p.write_text("scientific_name,common_name\n Aa bb , Some Bird \nCc dd,\n")
    assert t.read_common_lookup(p) == {"Aa bb": "Some Bird"}
