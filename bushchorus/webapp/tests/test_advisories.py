"""Tests for the per-species advisories and the species-page advisory banner."""
from __future__ import annotations

import pytest

from webapp import db, settings

config = settings.config


@pytest.fixture
def advisories_csv(tmp_path, monkeypatch):
    """A throwaway advisories.csv, and a synonyms.csv that maps a raw label onto one
    of its species."""
    adv = tmp_path / "advisories.csv"
    adv.write_text(
        "scientific_name,advisory\n"
        "# comment line is skipped\n"
        "Felis catus,Acoustic 'cat' here is almost always raven calls (Perch FP).\n"
        "Litoria verreauxii,Either Brown or Whistling Tree Frog — genus-safe only.\n"
    )
    monkeypatch.setattr(config, "advisories_path", lambda: adv)
    syn = tmp_path / "synonyms.csv"
    syn.write_text("scientific_name,canonical_name\n"
                   "Litoria ewingii or verreauxii,Litoria verreauxii\n")
    monkeypatch.setattr(config, "synonyms_path", lambda: syn)
    for fn in (db._advisories, db._synonyms, db._synonyms_reverse):
        fn.cache_clear()
    yield adv
    for fn in (db._advisories, db._synonyms, db._synonyms_reverse):
        fn.cache_clear()


def test_advisory_for_returns_curated_text(advisories_csv):
    assert db.advisory_for("Felis catus") == (
        "Acoustic 'cat' here is almost always raven calls (Perch FP).")


def test_advisory_for_unknown_returns_none(advisories_csv):
    assert db.advisory_for("Gymnorhina tibicen") is None


def test_advisory_for_resolves_via_synonym(advisories_csv):
    assert db.advisory_for("Litoria ewingii or verreauxii") == (
        "Either Brown or Whistling Tree Frog — genus-safe only.")


def test_advisories_file_absent_is_safe(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "advisories_path", lambda: tmp_path / "missing.csv")
    db._advisories.cache_clear()
    try:
        assert db.advisory_for("Felis catus") is None
    finally:
        db._advisories.cache_clear()


# --- Route rendering -----------------------------------------------------------
@pytest.fixture
def client_with_advisory(birds_store, review_dir, tmp_path, monkeypatch):
    """A TestClient over birds_store with an advisory for Gymnorhina tibicen only."""
    adv = tmp_path / "advisories.csv"
    adv.write_text("scientific_name,advisory\n"
                   "Gymnorhina tibicen,HEADS-UP magpie-confusion-note.\n")
    monkeypatch.setattr(config, "advisories_path", lambda: adv)
    db._advisories.cache_clear()
    from fastapi.testclient import TestClient

    from webapp.app import app
    with TestClient(app) as c:
        yield c
    db._advisories.cache_clear()


def test_species_page_shows_advisory_banner(client_with_advisory):
    r = client_with_advisory.get(
        "/species/Australian%20Magpie?cls=bird&scope=all&sort=frequency")
    assert r.status_code == 200
    assert "HEADS-UP magpie-confusion-note." in r.text
    assert 'class="advisory"' in r.text


def test_species_page_no_banner_without_advisory(client_with_advisory):
    r = client_with_advisory.get(
        "/species/Superb%20Fairywren?cls=bird&scope=all&sort=frequency")
    assert r.status_code == 200
    assert 'class="advisory"' not in r.text


BANNER_TIP = "Some species have a banner at the top of their page"


def test_how_to_review_mentions_banners_only_when_there_are_some(
        client_with_advisory, tmp_path, monkeypatch):
    assert BANNER_TIP in client_with_advisory.get("/how-to-review?cls=bird").text
    monkeypatch.setattr(config, "advisories_path", lambda: tmp_path / "missing.csv")
    db._advisories.cache_clear()
    html = client_with_advisory.get("/how-to-review?cls=bird").text
    assert BANNER_TIP not in html
    assert "Only review species when you know their calls" in html
